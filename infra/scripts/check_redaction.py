#!/usr/bin/env python3
"""Scan files for unredacted PII, raw MACs, internal IPs, secrets, and real .env files.

Implements Planning/06 §5.2 (Redaction Checklist) and INV-4 (Privacy-by-Design).
Security guardrail: NEVER echoes raw matched secrets, PII, or source lines in output.
"""

from __future__ import annotations

import argparse
import fnmatch
import ipaddress
import json
import re
import sys
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

SKIP_DIR_NAMES: frozenset[str] = frozenset(
    {
        ".git",
        ".venv",
        "__pycache__",
        ".pytest_cache",
        ".mypy_cache",
        ".ruff_cache",
        "node_modules",
        ".next",
        "out",
    }
)

ALLOWED_ENV_NAMES: frozenset[str] = frozenset({".env.example", ".env.template"})

SAFE_HASH_KEYS: frozenset[str] = frozenset(
    {
        "client_mac_hash",
        "ap_mac_hash",
        "token_hash",
        "identifier_hash",
        "code_hash",
        "document_hash",
        "mac_hash_key_ref",
    }
)

EXAMPLE_EMAIL_DOMAINS: frozenset[str] = frozenset(
    {"example.com", "example.org", "example.net", "lab.example"}
)

RFC5737_NETS: tuple[ipaddress.IPv4Network, ...] = (
    ipaddress.IPv4Network("192.0.2.0/24"),
    ipaddress.IPv4Network("198.51.100.0/24"),
    ipaddress.IPv4Network("203.0.113.0/24"),
)

PRIVATE_IPV4_NETS: tuple[ipaddress.IPv4Network, ...] = (
    ipaddress.IPv4Network("10.0.0.0/8"),
    ipaddress.IPv4Network("172.16.0.0/12"),
    ipaddress.IPv4Network("192.168.0.0/16"),
)

CANONICAL_RFC1918_CIDRS: frozenset[str] = frozenset(str(n) for n in PRIVATE_IPV4_NETS)

UUID_RE = re.compile(
    r"\b[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}\b"
)
LONG_HEX_RE = re.compile(r"(?<![0-9a-fA-F])[0-9a-fA-F]{24,}(?![0-9a-fA-F])")

MAC_COLON_RE = re.compile(r"\b[0-9A-Fa-f]{2}(?:[:-][0-9A-Fa-f]{2}){5}\b")
MAC_CISCO_RE = re.compile(r"\b[0-9A-Fa-f]{4}\.[0-9A-Fa-f]{4}\.[0-9A-Fa-f]{4}\b")
MAC_HEX12_RE = re.compile(r"(?<![0-9A-Fa-f_-])[0-9A-Fa-f]{12}(?![0-9A-Fa-f_-])")

IPV4_RE = re.compile(r"(?<![\d.])(?:\d{1,3}\.){3}\d{1,3}(?![\d.])")
EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+-]+@([A-Za-z0-9.-]+\.[A-Za-z]{2,})\b")
VN_PHONE_RE = re.compile(r"(?<!\w)(?:\+?84|0)(?:[\s.-]?[35789])(?:[\s.-]?\d){7,9}(?!\w)")
E164_PHONE_RE = re.compile(r"(?<!\w)\+[1-9]\d(?:[\s.-]?\d){7,13}(?!\w)")

PEM_PRIVATE_KEY_RE = re.compile(
    r"-----BEGIN (?:RSA |EC |DSA |ENCRYPTED |OPENSSH )?PRIVATE KEY-----"
)
JWT_RE = re.compile(r"\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\b")
KNOWN_TOKEN_RE = re.compile(
    r"\b(?:sk-[A-Za-z0-9]{16,}|ghp_[A-Za-z0-9]{20,}|gho_[A-Za-z0-9]{20,}|AKIA[0-9A-Z]{16})\b"
)
AUTH_HEADER_RE = re.compile(r"(?i)\b(authorization)\s*:\s*(?:bearer|basic)\s+([^\s\"',;]+)")
COOKIE_HEADER_RE = re.compile(r"(?i)\b(set-cookie|cookie)\s*:\s*([^;\r\n]+)")
URL_CRED_RE = re.compile(r"(?i)\b[a-z][a-z0-9+.-]*://[^\s:/@]+:([^\s/@]+)@[^\s/]+")
KV_SECRET_RE = re.compile(
    r"""(?ix)
    \b([A-Za-z0-9_.-]*(?:password|passwd|shared_secret|radius_secret|secret|api_key|apikey|token|cookie|encryption_key|private_key)[A-Za-z0-9_.-]*)
    \s*[=:]\s*
    (?:"([^"]*)"|'([^']*)'|([^\s,;'"#]+))
    """
)
SAFE_KEY_SUFFIXES: tuple[str, ...] = (
    "_hash",
    "_hash_key_ref",
    "_ttl_seconds",
    "_seconds",
    "_len",
    "_length",
    "_bytes",
    "_file",
    "_path",
    "_dir",
    "_count",
    "_version",
    "_ver",
    "_mode",
    "_markers",
    "_re",
    "_regex",
    "_header",
    "_prefix",
    "_provider",
    "_key_ref",
    "_keys",
    "_names",
)

SHELL_SUBSTITUTION_RE = re.compile(
    r"^\$(?:\{(?:[A-Za-z_][A-Za-z0-9_]*|[0-9]+)\}|[A-Za-z_][A-Za-z0-9_]*|[0-9]+)$"
)
SHELL_PARAM_EXP_RE = re.compile(r"^\$\{([A-Za-z_][A-Za-z0-9_]*|[0-9]+)(?::-([^}]*))?\}$")
SHELL_SAFE_READ_CMDS: frozenset[str] = frozenset(
    {"tr", "cat", "head", "tail", "sed", "awk", "cut", "base64"}
)
SHELL_BUILD_CHECK_PLACEHOLDERS: frozenset[str] = frozenset({"buildcheckstatussecret"})
PY_KNOWN_DEV_URL_PASSWORDS: frozenset[str] = frozenset({"dev-only-postgres-pass"})
PY_KNOWN_DEV_SECRET_CONSTANTS: frozenset[str] = frozenset(
    {
        "dev-only-app-secret-key-not-for-production-32bytes",
        "dev-only-internal-aaa-token-not-for-production",
    }
)
MARKDOWN_ANGLE_PLACEHOLDER_RE = re.compile(r"^<[a-z][a-z0-9_-]*>`[),;.]*$")
PY_IDENT_EXPR_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_.\[\]]*$")
PY_ENUM_UPPER_RE = re.compile(r"^[A-Z][A-Z0-9_]*$")
PY_PLACEHOLDER_MACS: frozenset[str] = frozenset(
    {
        "AA:BB:CC:DD:EE:FF",
        "02:00:00:00:00:00",
        "00:00:00:00:00:00",
        "FF:FF:FF:FF:FF:FF",
    }
)
PY_TYPE_TOKENS: frozenset[str] = frozenset(
    {
        "re",
        "dict",
        "list",
        "str",
        "bytes",
        "int",
        "float",
        "bool",
        "None",
        "SecretStr",
        "Any",
        "tuple",
        "set",
    }
)
PLACEHOLDER_RE = re.compile(
    r"^(?:<[^>]+>|\$\{(?:[A-Za-z_][A-Za-z0-9_]*|[0-9]+)\}|\{\{[^}]+\}\}|\$[A-Za-z_][A-Za-z0-9_]*|"
    r"\[REDACTED[^\]]*\]|CHANGE_ME[A-Za-z0-9_-]*|\*{2,}|redacted|none|null|true|false)$",
    re.IGNORECASE,
)


@dataclass(frozen=True, slots=True)
class Finding:
    rule_id: str
    category: str
    path: str
    line: int
    col: int
    redacted: str = "[REDACTED]"


def _is_env_file(name: str) -> bool:
    lowered = name.lower()
    if lowered in ALLOWED_ENV_NAMES:
        return False
    return lowered == ".env" or lowered.startswith(".env.") or lowered.endswith(".env")


def _is_binary(data: bytes) -> bool:
    return b"\x00" in data[:8192]


def _is_placeholder(value: str) -> bool:
    stripped = value.strip()
    if not stripped:
        return True
    if PLACEHOLDER_RE.fullmatch(stripped):
        return True
    if stripped.startswith("<") and stripped.endswith(">"):
        return True
    if MARKDOWN_ANGLE_PLACEHOLDER_RE.fullmatch(stripped):
        return True
    param_match = SHELL_PARAM_EXP_RE.fullmatch(stripped)
    if param_match is not None:
        default_val = param_match.group(2)
        return default_val is None or _is_placeholder(default_val)
    if stripped.startswith("{{") and stripped.endswith("}}"):
        return True
    if stripped.upper().startswith("[REDACTED"):
        return True
    if stripped.upper().startswith("CHANGE_ME"):
        return True
    return "***" in stripped


def _is_safe_key(key: str) -> bool:
    lowered = key.strip().lower()
    if lowered in SAFE_HASH_KEYS:
        return True
    return lowered.endswith(SAFE_KEY_SUFFIXES)


def _is_safe_shell_param_default(line_text: str, match_start: int, raw_val: str) -> bool:
    if line_text[max(0, match_start - 2) : match_start] != "${":
        return False
    stripped = raw_val.strip()
    if not (stripped.startswith("-") and stripped.endswith("}")):
        return False
    default_val = stripped[1:-1].strip()
    return default_val == "" or _is_placeholder(default_val)


def _is_safe_shell_command_sub(line_text: str, match_start: int, match_end: int) -> bool:
    segment = line_text[match_start:match_end]
    sep_idx = segment.find("=")
    if sep_idx == -1:
        sep_idx = segment.find(":")
    if sep_idx == -1:
        return False

    pos = match_start + sep_idx + 1
    while pos < len(line_text) and line_text[pos].isspace():
        pos += 1

    quoted = False
    if pos < len(line_text) and line_text[pos] == '"':
        quoted = True
        pos += 1

    if not line_text.startswith("$(", pos):
        return False

    inner_start = pos + 2
    idx = inner_start
    depth = 1
    quote_char: str | None = None
    while idx < len(line_text) and depth > 0:
        ch = line_text[idx]
        if quote_char is not None:
            if ch == "\\" and quote_char == '"':
                idx += 2
                continue
            if ch == quote_char:
                quote_char = None
        elif ch in {"'", '"'}:
            quote_char = ch
        elif ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
            if depth == 0:
                break
        idx += 1

    if depth != 0 or quote_char is not None:
        return False

    inner = line_text[inner_start:idx].strip()
    after_pos = idx + 1
    if quoted:
        if after_pos >= len(line_text) or line_text[after_pos] != '"':
            return False
        after_pos += 1

    trailing = line_text[after_pos:].lstrip()
    if trailing and not trailing.startswith("#"):
        return False

    if not inner or re.search(r"(?:^|[|;&])\s*(?:echo|printf)\b", inner):
        return False

    if re.fullmatch(r"[A-Za-z_][A-Za-z0-9_-]*", inner):
        return True

    first_token = inner.split(None, 1)[0]
    return first_token in SHELL_SAFE_READ_CMDS and bool(
        re.search(r'<\s*"?\$[A-Za-z_][A-Za-z0-9_]*"?', inner)
    )


def _overlaps_any(start: int, end: int, spans: Sequence[tuple[int, int]]) -> bool:
    return any(not (end <= s or start >= e) for s, e in spans)


def _scan_line(
    line_text: str,
    display_path: str,
    line_no: int,
    *,
    strict_ips: bool,
    allow_example_domains: bool,
) -> list[Finding]:
    findings: list[Finding] = []
    excluded_hex_spans = [
        *[m.span() for m in UUID_RE.finditer(line_text)],
        *[m.span() for m in LONG_HEX_RE.finditer(line_text)],
    ]

    # 1. PEM Private Keys
    for m in PEM_PRIVATE_KEY_RE.finditer(line_text):
        findings.append(Finding("PEM_PRIVATE_KEY", "secret", display_path, line_no, m.start() + 1))

    # 2. JWTs
    for m in JWT_RE.finditer(line_text):
        findings.append(Finding("JWT_TOKEN", "secret", display_path, line_no, m.start() + 1))

    # 3. Known API token prefixes
    for m in KNOWN_TOKEN_RE.finditer(line_text):
        findings.append(
            Finding("KNOWN_TOKEN_PREFIX", "secret", display_path, line_no, m.start() + 1)
        )

    # 4. Authorization Bearer/Basic header
    for m in AUTH_HEADER_RE.finditer(line_text):
        token = m.group(2)
        if not _is_placeholder(token):
            findings.append(
                Finding("AUTH_HEADER_SECRET", "secret", display_path, line_no, m.start() + 1)
            )

    # 5. Cookie / Set-Cookie header
    for m in COOKIE_HEADER_RE.finditer(line_text):
        cookie_val = m.group(2).strip()
        if "=" in cookie_val:
            _, rhs = cookie_val.split("=", 1)
            if not _is_placeholder(rhs):
                findings.append(
                    Finding("COOKIE_HEADER_SECRET", "secret", display_path, line_no, m.start() + 1)
                )
        elif not _is_placeholder(cookie_val):
            findings.append(
                Finding("COOKIE_HEADER_SECRET", "secret", display_path, line_no, m.start() + 1)
            )

    # 6. URL-embedded credentials
    for m in URL_CRED_RE.finditer(line_text):
        password = m.group(1)
        if _is_placeholder(password):
            continue
        if (
            display_path.endswith(".py")
            and password in PY_KNOWN_DEV_URL_PASSWORDS
            and ("@localhost:" in m.group(0) or "@127.0.0.1:" in m.group(0))
        ):
            continue
        findings.append(
            Finding("URL_EMBEDDED_CREDENTIAL", "secret", display_path, line_no, m.start() + 1)
        )

    # 7. Sensitive key-value assignments (including RADIUS `secret = ...`)
    stripped_line = line_text.lstrip()
    is_source_file = display_path.endswith((".py", ".sh"))
    is_comment_line = is_source_file and stripped_line.startswith("#")
    if not is_comment_line:
        for m in KV_SECRET_RE.finditer(line_text):
            key = m.group(1)
            if _is_safe_key(key):
                continue
            raw_val = (
                m.group(2)
                if m.group(2) is not None
                else (m.group(3) if m.group(3) is not None else (m.group(4) or ""))
            )
            if _is_placeholder(raw_val):
                continue
            if raw_val.isdigit():
                continue
            if display_path.endswith(".sh") and (
                SHELL_SUBSTITUTION_RE.fullmatch(raw_val.strip())
                or _is_safe_shell_command_sub(line_text, m.start(), m.end())
                or raw_val.strip() in SHELL_BUILD_CHECK_PLACEHOLDERS
                or _is_safe_shell_param_default(line_text, m.start(), raw_val)
            ):
                continue
            if raw_val.startswith(
                ("os.environ", "settings.", "getenv(", "re.compile(", "m.group(", "str(")
            ):
                continue
            # Skip Python code expressions/identifiers/annotations in source code
            if display_path.endswith(".py") and (
                raw_val == "("
                or raw_val.startswith(('f"', "f'", 'r"', "r'", 'b"'))
                or re.fullmatch(r"[A-Za-z_][A-Za-z0-9_.]*\s*\(.*", raw_val)
                or raw_val.rstrip(")") in PY_TYPE_TOKENS
                or PY_IDENT_EXPR_RE.fullmatch(raw_val)
                or (PY_ENUM_UPPER_RE.fullmatch(raw_val) and raw_val == key)
                or (key.startswith("_DEV_") and raw_val in PY_KNOWN_DEV_SECRET_CONSTANTS)
            ):
                continue
            findings.append(Finding("KV_SECRET", "secret", display_path, line_no, m.start() + 1))

    # 8. Raw MAC addresses (colon/hyphen, Cisco dot, 12-hex outside UUID/hashes)
    for rule_id, regex in (
        ("RAW_MAC_COLON", MAC_COLON_RE),
        ("RAW_MAC_CISCO", MAC_CISCO_RE),
        ("RAW_MAC_HEX12", MAC_HEX12_RE),
    ):
        for m in regex.finditer(line_text):
            if _overlaps_any(m.start(), m.end(), excluded_hex_spans):
                continue
            token = m.group(0)
            if rule_id == "RAW_MAC_HEX12" and token.isdigit():
                continue
            if (
                rule_id == "RAW_MAC_COLON"
                and display_path.endswith(".py")
                and token.replace("-", ":").upper() in PY_PLACEHOLDER_MACS
            ):
                continue
            findings.append(Finding(rule_id, "mac", display_path, line_no, m.start() + 1))

    # 9. Internal / private IPv4 (and optionally loopback/RFC 5737)
    for m in IPV4_RE.finditer(line_text):
        tail = line_text[m.end() : m.end() + 4]
        matched_cidr = m.group(0) + (tail[:2] if tail.startswith(("/8",)) else tail[:3])
        if matched_cidr in CANONICAL_RFC1918_CIDRS:
            continue
        try:
            addr = ipaddress.IPv4Address(m.group(0))
        except ipaddress.AddressValueError:
            continue
        is_doc = any(addr in net for net in RFC5737_NETS)
        is_loop = addr.is_loopback or addr.is_unspecified
        is_priv = any(addr in net for net in PRIVATE_IPV4_NETS)
        if is_priv:
            findings.append(Finding("INTERNAL_IPV4", "ip", display_path, line_no, m.start() + 1))
        elif strict_ips and (is_doc or is_loop):
            findings.append(Finding("STRICT_IPV4", "ip", display_path, line_no, m.start() + 1))

    # 10. Phone numbers (VN + E.164)
    phone_spans: list[tuple[int, int]] = []
    for m in VN_PHONE_RE.finditer(line_text):
        matched = m.group(0)
        if "***" in matched:
            continue
        digits = re.sub(r"\D", "", matched)
        if 9 <= len(digits) <= 12:
            phone_spans.append(m.span())
            findings.append(Finding("RAW_PHONE_VN", "pii", display_path, line_no, m.start() + 1))

    for m in E164_PHONE_RE.finditer(line_text):
        if _overlaps_any(m.start(), m.end(), phone_spans):
            continue
        matched = m.group(0)
        if "***" in matched:
            continue
        digits = re.sub(r"\D", "", matched)
        if 9 <= len(digits) <= 15:
            findings.append(Finding("RAW_PHONE_E164", "pii", display_path, line_no, m.start() + 1))

    # 11. Email addresses
    for m in EMAIL_RE.finditer(line_text):
        domain = m.group(1).lower()
        if allow_example_domains and domain in EXAMPLE_EMAIL_DOMAINS:
            continue
        findings.append(Finding("RAW_EMAIL", "pii", display_path, line_no, m.start() + 1))

    return findings


def _is_excluded(path: Path, patterns: Sequence[str]) -> bool:
    posix = path.as_posix()
    name = path.name
    return any(fnmatch.fnmatch(posix, pat) or fnmatch.fnmatch(name, pat) for pat in patterns)


def scan_paths(
    paths: Sequence[Path],
    *,
    exclude_globs: Sequence[str] = (),
    strict_ips: bool = False,
    allow_example_domains: bool = False,
) -> tuple[int, list[Finding]]:
    findings: list[Finding] = []
    files_scanned = 0

    for root in paths:
        if not root.exists():
            raise FileNotFoundError(f"path not found: {root}")
        candidates = [root] if root.is_file() else sorted(p for p in root.rglob("*") if p.is_file())

        for file_path in candidates:
            if any(part in SKIP_DIR_NAMES for part in file_path.parts):
                continue
            if _is_excluded(file_path, exclude_globs):
                continue
            display = file_path.as_posix()
            if _is_env_file(file_path.name):
                files_scanned += 1
                findings.append(Finding("REAL_ENV_FILE", "env", display, 1, 1))
                continue
            try:
                raw = file_path.read_bytes()
            except OSError:
                files_scanned += 1
                findings.append(Finding("UNREADABLE_FILE", "io", display, 1, 1))
                continue
            if _is_binary(raw):
                continue
            text = raw.decode("utf-8", errors="ignore")
            files_scanned += 1
            for line_no, line in enumerate(text.splitlines(), start=1):
                findings.extend(
                    _scan_line(
                        line,
                        display,
                        line_no,
                        strict_ips=strict_ips,
                        allow_example_domains=allow_example_domains,
                    )
                )

    return files_scanned, findings


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Scan files for unredacted PII, MACs, internal IPs, secrets, and .env files."
    )
    parser.add_argument(
        "paths",
        nargs="*",
        type=Path,
        default=[Path(".")],
        help="Files or directories to scan (default: .)",
    )
    parser.add_argument(
        "--exclude",
        action="append",
        dest="excludes",
        default=[],
        help="Glob pattern to exclude (repeatable)",
    )
    parser.add_argument(
        "--strict-ips",
        action="store_true",
        help="Also flag loopback and RFC 5737 documentation IPv4 addresses",
    )
    parser.add_argument(
        "--allow-example-domains",
        action="store_true",
        help="Allow emails on example.com/example.org/example.net/lab.example",
    )
    parser.add_argument(
        "--format",
        dest="output_format",
        choices=("text", "json"),
        default="text",
        help="Output format (default: text)",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        scanned_count, findings = scan_paths(
            args.paths,
            exclude_globs=args.excludes,
            strict_ips=args.strict_ips,
            allow_example_domains=args.allow_example_domains,
        )
    except OSError:
        if args.output_format == "json":
            print(json.dumps({"status": "FAIL", "error": "scan_path_error", "findings": []}))
        else:
            print("ERROR: failed to access requested scan path", file=sys.stderr)
        return 1

    status = "PASS" if not findings else "FAIL"
    if args.output_format == "json":
        payload: dict[str, Any] = {
            "status": status,
            "files_scanned": scanned_count,
            "finding_count": len(findings),
            "findings": [
                {
                    "rule_id": f.rule_id,
                    "category": f.category,
                    "path": f.path,
                    "line": f.line,
                    "col": f.col,
                    "redacted": f.redacted,
                }
                for f in findings
            ],
        }
        print(json.dumps(payload, indent=2))
    else:
        print(f"STATUS: {status}")
        print(f"FILES_SCANNED: {scanned_count}")
        print(f"FINDINGS: {len(findings)}")
        for f in findings:
            print(f"  - [{f.rule_id}] ({f.category}) {f.path}:{f.line}:{f.col} {f.redacted}")

    return 0 if not findings else 1


if __name__ == "__main__":
    raise SystemExit(main())
