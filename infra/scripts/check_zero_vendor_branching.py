#!/usr/bin/env python3
"""Static AST check enforcing INV-5 (Zero Vendor Branching outside adapters/).

Implements TC-CP1-11: flags vendor-named branching, concrete vendor literals in
conditional tests/patterns, and concrete vendor adapter imports outside adapters/.
"""

from __future__ import annotations

import argparse
import ast
import json
import sys
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

VENDOR_IDENTIFIERS: frozenset[str] = frozenset(
    {
        "vendor",
        "vendor_code",
        "vendor_name",
        "ap_vendor",
        "hardware_vendor",
    }
)

CONCRETE_VENDOR_LITERALS: frozenset[str] = frozenset(
    {
        "hpe_instant_on",
        "aruba_instant_on",
        "cisco_meraki",
        "unifi",
        "mikrotik",
        "ruijie",
    }
)

ALLOWED_ADAPTER_SUBMODULES: frozenset[str] = frozenset({"base", "errors", "registry"})


@dataclass(frozen=True, slots=True)
class Finding:
    rule_id: str
    path: str
    line: int
    col: int
    message: str


def _is_vendor_expr(node: ast.AST) -> bool:
    if isinstance(node, ast.Name):
        return node.id.lower() in VENDOR_IDENTIFIERS
    if isinstance(node, ast.Attribute):
        return node.attr.lower() in VENDOR_IDENTIFIERS
    return False


def _is_string_literal(node: ast.AST) -> bool:
    return isinstance(node, ast.Constant) and isinstance(node.value, str)


def _is_empty_string_literal(node: ast.AST) -> bool:
    return isinstance(node, ast.Constant) and node.value == ""


def _is_string_collection(node: ast.AST) -> bool:
    if isinstance(node, ast.Tuple | ast.List | ast.Set):
        non_empty = [elt for elt in node.elts if not _is_empty_string_literal(elt)]
        return bool(non_empty) and all(_is_string_literal(elt) for elt in node.elts)
    return False


def _is_null_or_empty_compare(node: ast.Compare) -> bool:
    if all(isinstance(op, ast.Is | ast.IsNot) for op in node.ops) and all(
        isinstance(c, ast.Constant) and c.value is None for c in node.comparators
    ):
        return True
    return all(_is_empty_string_literal(c) for c in node.comparators) and all(
        isinstance(op, ast.Eq | ast.NotEq) for op in node.ops
    )


def _pattern_has_vendor_literal(pattern: ast.pattern) -> bool:
    if (
        isinstance(pattern, ast.MatchValue)
        and _is_string_literal(pattern.value)
        and not _is_empty_string_literal(pattern.value)
    ):
        return True
    if isinstance(pattern, ast.MatchOr):
        return any(_pattern_has_vendor_literal(p) for p in pattern.patterns)
    if isinstance(pattern, ast.MatchSequence):
        return any(_pattern_has_vendor_literal(p) for p in pattern.patterns)
    if isinstance(pattern, ast.MatchAs) and pattern.pattern is not None:
        return _pattern_has_vendor_literal(pattern.pattern)
    return False


def _check_concrete_literals_in_expr(
    expr: ast.AST,
    rel_path: str,
    findings: list[Finding],
    seen: set[tuple[str, int, int]],
) -> None:
    for node in ast.walk(expr):
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            lowered = node.value.strip().lower()
            if lowered in CONCRETE_VENDOR_LITERALS:
                key = ("VENDOR_LITERAL_BRANCH", node.lineno, node.col_offset + 1)
                if key not in seen:
                    seen.add(key)
                    findings.append(
                        Finding(
                            rule_id="VENDOR_LITERAL_BRANCH",
                            path=rel_path,
                            line=node.lineno,
                            col=node.col_offset + 1,
                            message=(f"Concrete vendor literal '{lowered}' in conditional logic."),
                        )
                    )


def _resolve_relative_module(path: Path, level: int, module: str | None) -> str:
    if level <= 0:
        return module or ""
    parts = list(path.parts[:-1])
    if level > 1:
        trim_count = level - 1
        parts = parts[:-trim_count] if trim_count <= len(parts) else []
    base = ".".join(parts)
    if module:
        return f"{base}.{module}" if base else module
    return base


def _check_import_module(
    mod_name: str,
    imported_names: Sequence[str],
    rel_path: str,
    line: int,
    col: int,
    findings: list[Finding],
) -> None:
    parts = [p for p in mod_name.split(".") if p]
    if "adapters" not in parts:
        return
    idx = parts.index("adapters")
    after = parts[idx + 1 :]
    if after:
        submod = after[0]
        if submod not in ALLOWED_ADAPTER_SUBMODULES:
            findings.append(
                Finding(
                    rule_id="CONCRETE_ADAPTER_IMPORT",
                    path=rel_path,
                    line=line,
                    col=col,
                    message=f"Direct import of concrete adapter module 'adapters.{submod}'.",
                )
            )
    else:
        for name in imported_names:
            if name not in ALLOWED_ADAPTER_SUBMODULES and name != "*":
                findings.append(
                    Finding(
                        rule_id="CONCRETE_ADAPTER_IMPORT",
                        path=rel_path,
                        line=line,
                        col=col,
                        message=f"Direct import of concrete adapter submodule '{name}'.",
                    )
                )


def scan_file(file_path: Path, display_path: str) -> list[Finding]:
    findings: list[Finding] = []
    seen: set[tuple[str, int, int]] = set()
    try:
        source = file_path.read_text(encoding="utf-8")
    except OSError as exc:
        return [
            Finding(
                rule_id="READ_ERROR",
                path=display_path,
                line=1,
                col=1,
                message=f"Failed to read file: {exc}",
            )
        ]

    try:
        tree = ast.parse(source, filename=display_path)
    except SyntaxError as exc:
        return [
            Finding(
                rule_id="SYNTAX_ERROR",
                path=display_path,
                line=exc.lineno or 1,
                col=exc.offset or 1,
                message=f"SyntaxError while parsing file: {exc.msg}",
            )
        ]

    for node in ast.walk(tree):
        if isinstance(node, ast.Compare):
            if _is_null_or_empty_compare(node):
                continue
            operands = [node.left, *node.comparators]
            has_vendor = any(_is_vendor_expr(op) for op in operands)
            has_str_cmp = any(
                (_is_string_literal(op) and not _is_empty_string_literal(op))
                or _is_string_collection(op)
                for op in operands
            )
            if has_vendor and has_str_cmp:
                key = ("VENDOR_COMPARE", node.lineno, node.col_offset + 1)
                if key not in seen:
                    seen.add(key)
                    findings.append(
                        Finding(
                            rule_id="VENDOR_COMPARE",
                            path=display_path,
                            line=node.lineno,
                            col=node.col_offset + 1,
                            message="Comparison against vendor identifier with string literal(s).",
                        )
                    )

        elif isinstance(node, ast.Match):
            if _is_vendor_expr(node.subject):
                for case in node.cases:
                    if _pattern_has_vendor_literal(case.pattern):
                        findings.append(
                            Finding(
                                rule_id="VENDOR_MATCH",
                                path=display_path,
                                line=case.pattern.lineno,
                                col=case.pattern.col_offset + 1,
                                message="match/case branching on vendor identifier.",
                            )
                        )
            for case in node.cases:
                _check_concrete_literals_in_expr(case.pattern, display_path, findings, seen)
                if case.guard is not None:
                    _check_concrete_literals_in_expr(case.guard, display_path, findings, seen)

        elif isinstance(node, ast.If | ast.IfExp):
            _check_concrete_literals_in_expr(node.test, display_path, findings, seen)

        elif isinstance(node, ast.Import):
            for alias in node.names:
                _check_import_module(
                    alias.name,
                    (),
                    display_path,
                    node.lineno,
                    node.col_offset + 1,
                    findings,
                )

        elif isinstance(node, ast.ImportFrom):
            resolved = _resolve_relative_module(file_path, node.level, node.module)
            imported = [alias.name for alias in node.names]
            _check_import_module(
                resolved,
                imported,
                display_path,
                node.lineno,
                node.col_offset + 1,
                findings,
            )

    return findings


def _iter_python_files(paths: Sequence[Path], excluded_dirs: frozenset[str]) -> list[Path]:
    files: list[Path] = []
    for target in paths:
        if not target.exists():
            raise FileNotFoundError(f"path not found: {target}")
        if target.is_file():
            if target.suffix == ".py":
                files.append(target)
            continue
        for item in sorted(target.rglob("*.py")):
            if any(part in excluded_dirs for part in item.parts):
                continue
            files.append(item)
    return files


def scan_paths(
    paths: Sequence[Path],
    *,
    exclude_dirs: Sequence[str] = ("adapters",),
) -> tuple[int, list[Finding]]:
    excluded = frozenset({"__pycache__", *exclude_dirs})
    py_files = _iter_python_files(paths, excluded)
    all_findings: list[Finding] = []
    for file_path in py_files:
        display = file_path.as_posix()
        all_findings.extend(scan_file(file_path, display))
    return len(py_files), all_findings


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Check zero vendor branching outside adapters/ (INV-5 / TC-CP1-11)."
    )
    parser.add_argument(
        "paths",
        nargs="*",
        type=Path,
        default=[Path("backend/src/swm")],
        help="File or directory paths to scan (default: backend/src/swm)",
    )
    parser.add_argument(
        "--exclude-dir",
        action="append",
        dest="exclude_dirs",
        default=None,
        help="Directory name to exclude (repeatable; default: adapters)",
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
    exclude_dirs = tuple(args.exclude_dirs) if args.exclude_dirs else ("adapters",)
    try:
        scanned_count, findings = scan_paths(args.paths, exclude_dirs=exclude_dirs)
    except OSError as exc:
        if args.output_format == "json":
            print(json.dumps({"status": "FAIL", "error": str(exc), "findings": []}))
        else:
            print(f"ERROR: {exc}", file=sys.stderr)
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
                    "path": f.path,
                    "line": f.line,
                    "col": f.col,
                    "message": f.message,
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
            print(f"  - [{f.rule_id}] {f.path}:{f.line}:{f.col}: {f.message}")

    return 0 if not findings else 1


if __name__ == "__main__":
    raise SystemExit(main())
