"""Isolated unit and CLI tests for CP1-14 automated verification scripts."""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
SCRIPTS_DIR = REPO_ROOT / "infra" / "scripts"
RECONCILE_SCRIPT = SCRIPTS_DIR / "reconcile_logs.py"
VENDOR_SCRIPT = SCRIPTS_DIR / "check_zero_vendor_branching.py"
REDACTION_SCRIPT = SCRIPTS_DIR / "check_redaction.py"
PORTAL_SCRIPT = SCRIPTS_DIR / "verify_portal_url.sh"


def _run_py(script: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(  # noqa: S603
        [sys.executable, str(script), *args],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        check=False,
    )


def _find_usable_bash() -> str | None:
    candidates = [shutil.which("bash"), r"C:\Program Files\Git\bin\bash.exe"]
    for candidate in candidates:
        if not candidate or not Path(candidate).is_file():
            continue
        probe = subprocess.run(  # noqa: S603
            [candidate, "-c", "echo ok"],
            capture_output=True,
            text=True,
            check=False,
        )
        if probe.returncode == 0 and probe.stdout.strip() == "ok":
            return candidate
    return None


def _write_http_fixtures(
    fixture_dir: Path,
    *,
    portal_status: int = 200,
    readyz_status: int | None = None,
    csp: str | None = None,
) -> None:
    default_csp = (
        "default-src 'self'; script-src 'self'; style-src 'self'; "
        "form-action 'self' https://captive-2022.aio.cloudauth.net; "
        "frame-ancestors 'none'; object-src 'none'"
    )
    chosen_csp = default_csp if csp is None else csp
    chosen_readyz = (
        (503 if portal_status == 503 else 200) if readyz_status is None else readyz_status
    )
    (fixture_dir / "healthz.http").write_text(
        "HTTP/1.1 200 OK\r\nContent-Type: application/json\r\n\r\n", encoding="utf-8"
    )
    (fixture_dir / "readyz.http").write_text(
        f"HTTP/1.1 {chosen_readyz} Status\r\nContent-Type: application/json\r\n\r\n",
        encoding="utf-8",
    )
    headers = [
        f"HTTP/1.1 {portal_status} Status",
        "X-Content-Type-Options: nosniff",
        "X-Frame-Options: DENY",
        "Referrer-Policy: no-referrer",
        "X-Request-ID: req-test-001",
    ]
    if chosen_csp:
        headers.append(f"Content-Security-Policy: {chosen_csp}")
    (fixture_dir / "portal.http").write_text("\r\n".join(headers) + "\r\n\r\n", encoding="utf-8")
    (fixture_dir / "internal.http").write_text("HTTP/1.1 403 Forbidden\r\n\r\n", encoding="utf-8")


# ---------------------------------------------------------------------------
# check_zero_vendor_branching.py (INV-5 / TC-CP1-11)
# ---------------------------------------------------------------------------


def test_zero_vendor_branching_passes_on_backend_core() -> None:
    res = _run_py(VENDOR_SCRIPT, "backend/src/swm")
    assert res.returncode == 0, res.stdout + res.stderr
    assert "STATUS: PASS" in res.stdout


def test_zero_vendor_branching_allows_null_and_empty_checks(tmp_path: Path) -> None:
    sample = tmp_path / "service.py"
    sample.write_text(
        "def f(vendor_code: str | None) -> bool:\n"
        "    if vendor_code is None or vendor_code == '':\n"
        "        return False\n"
        "    return True\n",
        encoding="utf-8",
    )
    res = _run_py(VENDOR_SCRIPT, str(sample))
    assert res.returncode == 0, res.stdout + res.stderr


@pytest.mark.parametrize(
    "snippet",
    [
        "def f(v: str) -> int:\n    return 1 if v == 'hpe_instant_on' else 0\n",
        "def f(ap) -> int:\n    match ap.vendor_code:\n        case 'hpe_instant_on': return 1\n",
        "from swm.adapters.hpe_instant_on import HpeInstantOnAdapter\n",
    ],
)
def test_zero_vendor_branching_flags_violations(tmp_path: Path, snippet: str) -> None:
    sample = tmp_path / "bad_core.py"
    sample.write_text(snippet, encoding="utf-8")
    res = _run_py(VENDOR_SCRIPT, str(sample), "--format", "json")
    assert res.returncode == 1
    payload = json.loads(res.stdout)
    assert payload["status"] == "FAIL"
    assert payload["finding_count"] >= 1


def test_zero_vendor_branching_fails_closed_on_syntax_error(tmp_path: Path) -> None:
    sample = tmp_path / "broken.py"
    sample.write_text("def broken(:\n", encoding="utf-8")
    res = _run_py(VENDOR_SCRIPT, str(sample))
    assert res.returncode == 1
    assert "SYNTAX_ERROR" in res.stdout


# ---------------------------------------------------------------------------
# reconcile_logs.py (UTC ±5s / INV-1 / TC-CP1-12a)
# ---------------------------------------------------------------------------


def test_reconcile_logs_passes_within_5s_and_valid_start(tmp_path: Path) -> None:
    swm_log = tmp_path / "swm.json"
    ext_log = tmp_path / "ext.jsonl"
    swm_log.write_text(
        json.dumps(
            [
                {
                    "table": "network_sessions",
                    "correlation_key": "corr-001",
                    "acct_session_id": "acct-001",
                    "lifecycle_state": "ACTIVE",
                    "started_at": "2026-12-21T02:00:03Z",
                }
            ]
        ),
        encoding="utf-8",
    )
    ext_log.write_text(
        json.dumps(
            {
                "correlation_key": "corr-001",
                "Acct-Session-Id": "acct-001",
                "Acct-Status-Type": "Start",
                "timestamp_utc": "2026-12-21T02:00:00Z",
            }
        )
        + "\n",
        encoding="utf-8",
    )
    res = _run_py(
        RECONCILE_SCRIPT,
        "--swm-log",
        str(swm_log),
        "--external-log",
        str(ext_log),
        "--format",
        "json",
    )
    assert res.returncode == 0, res.stdout + res.stderr
    payload = json.loads(res.stdout)
    assert payload["status"] == "PASS"
    assert payload["matched_count"] == 1
    assert payload["max_drift_seconds"] == pytest.approx(3.0)


def test_reconcile_logs_fails_on_drift_over_5s(tmp_path: Path) -> None:
    swm_log = tmp_path / "swm.json"
    ext_log = tmp_path / "ext.json"
    swm_log.write_text(
        json.dumps(
            [
                {
                    "correlation_id": "corr-drift",
                    "lifecycle_state": "ACTIVE",
                    "started_at": "2026-12-21T02:00:06Z",
                }
            ]
        ),
        encoding="utf-8",
    )
    ext_log.write_text(
        json.dumps(
            [
                {
                    "correlation_id": "corr-drift",
                    "type": "START",
                    "timestamp_utc": "2026-12-21T02:00:00Z",
                }
            ]
        ),
        encoding="utf-8",
    )
    res = _run_py(RECONCILE_SCRIPT, "--swm-log", str(swm_log), "--external-log", str(ext_log))
    assert res.returncode == 1
    assert "CLOCK_DRIFT_EXCEEDED" in res.stdout


def test_reconcile_logs_fails_on_active_without_start_inv1(tmp_path: Path) -> None:
    swm_log = tmp_path / "swm.json"
    ext_log = tmp_path / "ext.json"
    swm_log.write_text(
        json.dumps(
            [
                {
                    "correlation_id": "corr-inv1",
                    "lifecycle_state": "ACTIVE",
                    "started_at": "2026-12-21T02:00:01Z",
                }
            ]
        ),
        encoding="utf-8",
    )
    ext_log.write_text(
        json.dumps(
            [
                {
                    "correlation_id": "corr-inv1",
                    "type": "INTERIM",
                    "timestamp_utc": "2026-12-21T02:00:00Z",
                }
            ]
        ),
        encoding="utf-8",
    )
    res = _run_py(RECONCILE_SCRIPT, "--swm-log", str(swm_log), "--external-log", str(ext_log))
    assert res.returncode == 1
    assert "INV1_ACTIVE_WITHOUT_START" in res.stdout


def test_reconcile_logs_fails_on_mismatch_naive_ts_and_empty(tmp_path: Path) -> None:
    # Mismatched keys
    swm_mismatch = tmp_path / "swm_m.json"
    ext_mismatch = tmp_path / "ext_m.json"
    swm_mismatch.write_text(
        json.dumps([{"correlation_id": "a", "timestamp_utc": "2026-12-21T02:00:00Z"}]),
        encoding="utf-8",
    )
    ext_mismatch.write_text(
        json.dumps([{"correlation_id": "b", "timestamp_utc": "2026-12-21T02:00:00Z"}]),
        encoding="utf-8",
    )
    assert (
        _run_py(
            RECONCILE_SCRIPT, "--swm-log", str(swm_mismatch), "--external-log", str(ext_mismatch)
        ).returncode
        == 1
    )

    # Naive timestamp
    swm_naive = tmp_path / "swm_n.json"
    swm_naive.write_text(
        json.dumps([{"correlation_id": "a", "timestamp_utc": "2026-12-21T02:00:00"}]),
        encoding="utf-8",
    )
    res_naive = _run_py(
        RECONCILE_SCRIPT, "--swm-log", str(swm_naive), "--external-log", str(ext_mismatch)
    )
    assert res_naive.returncode == 1
    assert "INVALID_TIMESTAMP" in res_naive.stdout

    # Empty input
    empty_file = tmp_path / "empty.json"
    empty_file.write_text("", encoding="utf-8")
    assert (
        _run_py(
            RECONCILE_SCRIPT, "--swm-log", str(empty_file), "--external-log", str(ext_mismatch)
        ).returncode
        == 1
    )


# ---------------------------------------------------------------------------
# check_redaction.py (06 §5.2 / INV-4)
# ---------------------------------------------------------------------------


def test_redaction_passes_on_clean_placeholders_and_safe_hashes(tmp_path: Path) -> None:
    clean = tmp_path / "clean.md"
    clean.write_text(
        "\n".join(
            [
                "Lab VM: <lab-ip>",
                "AP22 Mgmt: <ap22-mgmt-ip>",
                "Portal: https://<portal-domain>",
                "Masked MAC: A8:BA:25:XX:XX:XX",
                "Masked Phone: 09***123",
                "SECRET=<redacted>",
                "RADIUS_SECRET=${RADIUS_SECRET}",
                "client_mac_hash=deadbeefcafebabe0123456789abcdef0123456789abcdef0123456789abcdef",
                "uuid=550e8400-e29b-41d4-a716-446655440000",
                "doc_ip=192.0.2.10",
            ]
        ),
        encoding="utf-8",
    )
    res = _run_py(REDACTION_SCRIPT, str(clean))
    assert res.returncode == 0, res.stdout + res.stderr


def test_redaction_detects_violations_and_never_echoes_secrets(tmp_path: Path) -> None:
    raw_mac = ":".join(["aa", "bb", "cc", "dd", "ee", "ff"])
    cisco_mac = ".".join(["aabb", "ccdd", "eeff"])
    priv_a = ".".join(["10", "0", "0", "5"])
    priv_b = ".".join(["172", "16", "0", "10"])
    priv_c = ".".join(["192", "168", "1", "10"])
    raw_phone = "".join(["09", "1234", "5678"])
    raw_email = "@".join(["guest.user", "corp-real.invalid"])
    fake_jwt = ".".join(["eyJhbGciOiJIUzI1NiJ9", "eyJzdWIiOiJ0ZXN0In0", "signature_payload_123"])
    fake_radius = "Fake" + "Radius" + "Key9876"
    fake_db_pass = "Fake" + "Db" + "Pass54321"
    pem_header = "-----BEGIN " + "PRIVATE KEY-----"

    leaky = tmp_path / "leaky.conf"
    leaky.write_text(
        "\n".join(
            [
                f"mac={raw_mac}",
                f"cisco={cisco_mac}",
                f"ip1={priv_a}",
                f"ip2={priv_b}",
                f"ip3={priv_c}",
                f"phone={raw_phone}",
                f"email={raw_email}",
                f"dsn=postgres://swm:{fake_db_pass}@db.local/swm",
                f"token={fake_jwt}",
                f"secret = {fake_radius}",
                f"Authorization: Bearer {fake_radius}",
                pem_header,
            ]
        ),
        encoding="utf-8",
    )
    res = _run_py(REDACTION_SCRIPT, str(leaky), "--format", "json")
    assert res.returncode == 1
    payload = json.loads(res.stdout)
    rule_ids = {f["rule_id"] for f in payload["findings"]}
    assert "RAW_MAC_COLON" in rule_ids
    assert "RAW_MAC_CISCO" in rule_ids
    assert "INTERNAL_IPV4" in rule_ids
    assert "RAW_PHONE_VN" in rule_ids
    assert "RAW_EMAIL" in rule_ids
    assert "URL_EMBEDDED_CREDENTIAL" in rule_ids
    assert "JWT_TOKEN" in rule_ids
    assert "AUTH_HEADER_SECRET" in rule_ids
    assert "PEM_PRIVATE_KEY" in rule_ids
    assert "KV_SECRET" in rule_ids

    # Critical guardrail: output must never leak raw secrets/PII
    for sensitive in (
        raw_mac,
        cisco_mac,
        priv_a,
        priv_b,
        priv_c,
        raw_phone,
        raw_email,
        fake_jwt,
        fake_radius,
        fake_db_pass,
    ):
        assert sensitive not in res.stdout
        assert sensitive not in res.stderr


def test_reconcile_logs_ignores_pre_aaa_events_and_matches_phases(tmp_path: Path) -> None:
    swm_log = tmp_path / "swm_mixed.json"
    ext_log = tmp_path / "ext_mixed.jsonl"
    swm_log.write_text(
        json.dumps(
            [
                {
                    "correlation_key": "corr-mix",
                    "event_type": "PORTAL_STARTED",
                    "occurred_at": "2026-12-21T01:58:00Z",
                },
                {
                    "table": "network_sessions",
                    "correlation_key": "corr-mix",
                    "acct_session_id": "acct-mix",
                    "lifecycle_state": "ACTIVE",
                    "started_at": "2026-12-21T02:00:02Z",
                },
                {
                    "correlation_key": "corr-mix",
                    "acct_session_id": "acct-mix",
                    "event_type": "SESSION_ENDED",
                    "occurred_at": "2026-12-21T02:10:03Z",
                },
            ]
        ),
        encoding="utf-8",
    )
    ext_log.write_text(
        "\n".join(
            [
                json.dumps(
                    {
                        "correlation_key": "corr-mix",
                        "Acct-Session-Id": "acct-mix",
                        "Acct-Status-Type": "Start",
                        "timestamp_utc": "2026-12-21T02:00:00Z",
                    }
                ),
                json.dumps(
                    {
                        "correlation_key": "corr-mix",
                        "Acct-Session-Id": "acct-mix",
                        "Acct-Status-Type": "Stop",
                        "timestamp_utc": "2026-12-21T02:10:00Z",
                    }
                ),
            ]
        )
        + "\n",
        encoding="utf-8",
    )
    res = _run_py(
        RECONCILE_SCRIPT,
        "--swm-log",
        str(swm_log),
        "--external-log",
        str(ext_log),
        "--format",
        "json",
    )
    assert res.returncode == 0, res.stdout + res.stderr
    payload = json.loads(res.stdout)
    assert payload["status"] == "PASS"
    assert payload["matched_count"] == 2
    assert payload["max_drift_seconds"] == pytest.approx(3.0)


def test_redaction_avoids_config_and_source_false_positives(tmp_path: Path) -> None:
    env_sample = tmp_path / ".env.example"
    env_sample.write_text(
        "SWM_ATTEMPT_TOKEN_TTL_SECONDS=300\nRADIUS_DB_PASSWORD=<replace-with-strong-pass>\n",
        encoding="utf-8",
    )
    assert _run_py(REDACTION_SCRIPT, str(env_sample)).returncode == 0

    sh_sample = tmp_path / "helper.sh"
    sh_sample.write_text('local token="$2"\n# secret = comment-ignored\n', encoding="utf-8")
    assert _run_py(REDACTION_SCRIPT, str(sh_sample)).returncode == 0

    py_sample = tmp_path / "helper.py"
    py_sample.write_text(
        "\n".join(
            [
                "attempt_token = request.headers",
                "TOKEN_EXPIRED = 'TOKEN_EXPIRED'",
                "def check(raw_token: str) -> None:",
                '    val = raw_data.get("attempt_token", "")',
                "    password_part = ref.split(':', 1)[0]",
                '    _DEV_APP_SECRET_KEY = "dev-only-app-secret-key-not-for-production-32bytes"',
                '    _DEV_DB_URL = "postgresql+asyncpg://swm:dev-only-postgres-pass@localhost:5432/swm_dev"',
                '    _DOC_MAC = "AA:BB:CC:DD:EE:FF"',
                '    _REDACTED_MAC = "02:00:00:00:00:00"',
                "    csrf_secret_key = (",
                "        None",
                "    )",
                "",
            ]
        ),
        encoding="utf-8",
    )
    assert _run_py(REDACTION_SCRIPT, str(py_sample)).returncode == 0

    sh_fp = tmp_path / "shell_fp.sh"
    sh_fp.write_text(
        "\n".join(
            [
                'RADIUS_PASS="${RADIUS_DB_PASSWORD:-}"',
                'DB_PASSWORD="${DB_PASSWORD:-<pg-pass>}"',
                'secret="$(tr -d \'\\r\\n\' < "$SECRET_FILE")"',
                'status_secret="$(generate_status_secret)"',
                'local check_secret="buildcheckstatussecret"',
                'local status_secret="${13}"',
                "",
            ]
        ),
        encoding="utf-8",
    )
    assert _run_py(REDACTION_SCRIPT, str(sh_fp)).returncode == 0

    md_fp = tmp_path / "runbook_fp.md"
    md_fp.write_text("Fields: (`password=<attempt_id>`)\n", encoding="utf-8")
    assert _run_py(REDACTION_SCRIPT, str(md_fp)).returncode == 0

    # Ensure trailing punctuation does NOT bypass real secret detection
    real_paren = tmp_path / "real_paren.md"
    real_paren.write_text("password=SuperRealSecret99)\n", encoding="utf-8")
    assert _run_py(REDACTION_SCRIPT, str(real_paren)).returncode == 1

    # Ensure non-Python files still flag placeholder-looking MACs when raw
    non_py_mac = tmp_path / "raw_mac.conf"
    non_py_mac.write_text("client_mac=AA:BB:CC:DD:EE:FF\n", encoding="utf-8")
    assert _run_py(REDACTION_SCRIPT, str(non_py_mac)).returncode == 1


@pytest.mark.parametrize(
    ("filename", "line", "expected_rule"),
    [
        # Finding 1: shell ${NAME:-default} with literal secret
        ("f1_quoted.sh", 'DB_PASSWORD="${DB_PASSWORD:-hunter2}"\n', "KV_SECRET"),
        ("f1_unquoted.sh", "DB_PASSWORD=${DB_PASSWORD:-hunter2}\n", "KV_SECRET"),
        # Finding 2: shell $(...) command substitution containing literal secret
        ("f2_unquoted.sh", "password=$(printf hunter2)\n", "KV_SECRET"),
        ("f2_quoted.sh", 'password="$(printf hunter2)"\n', "KV_SECRET"),
        ("f2_echo.sh", 'password="$(echo hunter2)"\n', "KV_SECRET"),
        # Finding 3: shell build-check / buildcheck prefix tokens
        ("f3_hyphen.sh", "TOKEN=build-check-9f8e7d6c5b4a\n", "KV_SECRET"),
        ("f3_plain.sh", "TOKEN=buildcheck-prod-secret\n", "KV_SECRET"),
        # Finding 6: angle-bracketed secrets followed by punctuation
        ("f6_upper.conf", "password=<ActualSecret>)\n", "KV_SECRET"),
        ("f6_lower.md", "password=<actualsecret>)\n", "KV_SECRET"),
        # Finding 7: Python dev-only-* credentials and non-local URL passwords
        ("f7_token.py", 'api_token = "dev-only-live-token-9f8e7d"\n', "KV_SECRET"),
        ("f7_dev_var.py", '_DEV_API_TOKEN = "dev-only-other-secret"\n', "KV_SECRET"),
        (
            "f7_url.py",
            'url = "postgresql://u:dev-only-real-pass@prod.db:5432/app"\n',
            "URL_EMBEDDED_CREDENTIAL",
        ),
    ],
)
def test_redaction_regression_review_findings(
    tmp_path: Path, filename: str, line: str, expected_rule: str
) -> None:
    target = tmp_path / filename
    target.write_text(line, encoding="utf-8")
    res = _run_py(REDACTION_SCRIPT, str(target), "--format", "json")
    assert res.returncode == 1, res.stdout + res.stderr
    payload = json.loads(res.stdout)
    assert any(f["rule_id"] == expected_rule for f in payload["findings"]), payload


def test_ci_workflow_has_pull_requests_read_permission() -> None:
    ci_path = REPO_ROOT / ".github" / "workflows" / "ci.yml"
    lines = ci_path.read_text(encoding="utf-8").splitlines()
    perms: dict[str, str] = {}
    in_perms = False
    for line in lines:
        if line == "permissions:":
            in_perms = True
            continue
        if in_perms:
            if line and not line.startswith(" "):
                break
            stripped = line.strip()
            if stripped and ":" in stripped and not stripped.startswith("#"):
                k, v = stripped.split(":", 1)
                perms[k.strip()] = v.strip()
    assert perms.get("contents") == "read"
    assert perms.get("pull-requests") == "read"


def test_mypy_path_entries_resolve_relative_to_backend_pyproject() -> None:
    import tomllib

    backend_dir = REPO_ROOT / "backend"
    data = tomllib.loads((backend_dir / "pyproject.toml").read_text(encoding="utf-8"))
    mypy_paths = data["tool"]["mypy"]["mypy_path"]
    assert isinstance(mypy_paths, list) and mypy_paths
    for raw_entry in mypy_paths:
        resolved = Path(raw_entry.replace("$MYPY_CONFIG_FILE_DIR", str(backend_dir))).resolve()
        assert resolved.is_dir(), f"mypy_path entry does not exist: {raw_entry} -> {resolved}"


def test_redaction_flags_real_env_file(tmp_path: Path) -> None:
    real_env = tmp_path / ".env"
    real_env.write_text("KEY=<redacted>\n", encoding="utf-8")
    res = _run_py(REDACTION_SCRIPT, str(real_env), "--format", "json")
    assert res.returncode == 1
    payload = json.loads(res.stdout)
    assert any(f["rule_id"] == "REAL_ENV_FILE" for f in payload["findings"])


# ---------------------------------------------------------------------------
# verify_portal_url.sh (LF + dry-run + offline fixture replay)
# ---------------------------------------------------------------------------


def test_verify_portal_url_script_lf_and_markers() -> None:
    raw = PORTAL_SCRIPT.read_bytes()
    assert b"\r\n" not in raw, "verify_portal_url.sh must use LF line endings only"
    text = raw.decode("utf-8")
    for marker in (
        "--dry-run",
        "--fixture-dir",
        "--portal-query",
        "--expect-fail-closed",
        "--allowed-hosts",
        "Content-Security-Policy",
        "'unsafe-inline'",
    ):
        assert marker in text


def test_verify_portal_url_bash_dry_run_and_fixtures(tmp_path: Path) -> None:
    bash = _find_usable_bash()
    if bash is None:
        pytest.skip("bash is unavailable or cannot initialize in this sandbox")

    script_arg = PORTAL_SCRIPT.as_posix()

    # --dry-run pass on placeholder HTTPS URL
    ok_dry = subprocess.run(  # noqa: S603
        [
            bash,
            script_arg,
            "--dry-run",
            "--url",
            "https://<portal-domain>",
            "--allowed-hosts",
            "<portal-domain>",
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert ok_dry.returncode == 0, ok_dry.stdout + ok_dry.stderr

    # Fail-Closed on HTTP scheme
    bad_scheme = subprocess.run(  # noqa: S603
        [bash, script_arg, "--dry-run", "--url", "http://portal.lab.example"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert bad_scheme.returncode == 1

    # Fail-Closed on host outside allowlist
    bad_host = subprocess.run(  # noqa: S603
        [
            bash,
            script_arg,
            "--dry-run",
            "--url",
            "https://evil.lab.example",
            "--allowed-hosts",
            "portal.lab.example",
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert bad_host.returncode == 1

    # Fixture pass
    good_dir = tmp_path / "good_fixtures"
    good_dir.mkdir()
    _write_http_fixtures(good_dir, portal_status=200)
    ok_fix = subprocess.run(  # noqa: S603
        [
            bash,
            script_arg,
            "--fixture-dir",
            good_dir.as_posix(),
            "--url",
            "https://<portal-domain>",
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert ok_fix.returncode == 0, ok_fix.stdout + ok_fix.stderr

    # Fixture pass: bare /portal returns Fail-Closed 400 with valid headers
    fc400_dir = tmp_path / "fc400_fixtures"
    fc400_dir.mkdir()
    _write_http_fixtures(fc400_dir, portal_status=400)
    ok_400 = subprocess.run(  # noqa: S603
        [
            bash,
            script_arg,
            "--fixture-dir",
            fc400_dir.as_posix(),
            "--url",
            "https://<portal-domain>",
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert ok_400.returncode == 0, ok_400.stdout + ok_400.stderr

    # Fixture fail: unsafe-inline in CSP
    unsafe_dir = tmp_path / "unsafe_fixtures"
    unsafe_dir.mkdir()
    bad_csp_header = (
        "default-src 'self'; script-src 'self' 'unsafe-inline'; "
        "frame-ancestors 'none'; object-src 'none'"
    )
    _write_http_fixtures(unsafe_dir, portal_status=200, csp=bad_csp_header)
    bad_csp = subprocess.run(  # noqa: S603
        [
            bash,
            script_arg,
            "--fixture-dir",
            unsafe_dir.as_posix(),
            "--url",
            "https://<portal-domain>",
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert bad_csp.returncode == 1

    # Fixture fail: --expect-fail-closed expects 503, got 200
    bad_fc = subprocess.run(  # noqa: S603
        [
            bash,
            script_arg,
            "--fixture-dir",
            good_dir.as_posix(),
            "--url",
            "https://<portal-domain>",
            "--expect-fail-closed",
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert bad_fc.returncode == 1

    # Fixture pass: --expect-fail-closed with 503
    fc_dir = tmp_path / "fc_fixtures"
    fc_dir.mkdir()
    _write_http_fixtures(fc_dir, portal_status=503)
    ok_fc = subprocess.run(  # noqa: S603
        [
            bash,
            script_arg,
            "--fixture-dir",
            fc_dir.as_posix(),
            "--url",
            "https://<portal-domain>",
            "--expect-fail-closed",
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert ok_fc.returncode == 0, ok_fc.stdout + ok_fc.stderr


def test_reconcile_logs_prefers_correlation_key_and_allows_cp2_events(tmp_path: Path) -> None:
    swm_file = tmp_path / "swm.jsonl"
    ext_file = tmp_path / "ext.json"
    swm_file.write_text(
        "\n".join(
            [
                json.dumps(
                    {
                        "event_type": "FORM_SUBMITTED",
                        "occurred_at": "2026-12-24T08:00:00Z",
                        "correlation_id": "http-uuid-ignored",
                        "correlation_key": "hpe_instant_on:ck-cp2-1",
                    }
                ),
                json.dumps(
                    {
                        "event_type": "LEAD_CAPTURED",
                        "occurred_at": "2026-12-24T08:00:01Z",
                        "correlation_id": "http-uuid-ignored",
                        "correlation_key": "hpe_instant_on:ck-cp2-1",
                    }
                ),
                json.dumps(
                    {
                        "table": "network_sessions",
                        "lifecycle_state": "ACTIVE",
                        "started_at": "2026-12-24T08:00:02Z",
                        "correlation_id": "http-uuid-shadow",
                        "correlation_key": "hpe_instant_on:ck-auth-1",
                    }
                ),
            ]
        )
        + "\n",
        encoding="utf-8",
    )
    ext_file.write_text(
        json.dumps(
            [
                {
                    "event_type": "START",
                    "occurred_at": "2026-12-24T08:00:03Z",
                    "correlation_key": "hpe_instant_on:ck-auth-1",
                }
            ]
        ),
        encoding="utf-8",
    )
    res = _run_py(
        RECONCILE_SCRIPT, "--swm", str(swm_file), "--external", str(ext_file), "--format", "json"
    )
    assert res.returncode == 0, res.stdout + res.stderr
    payload = json.loads(res.stdout)
    assert payload["status"] == "PASS"
    assert payload["matched_count"] == 1
    assert payload["max_drift_seconds"] == 1.0
