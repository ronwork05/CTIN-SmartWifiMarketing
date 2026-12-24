#!/usr/bin/env python3
"""Reconcile SWM logs against FreeRADIUS / HPE Cloud Portal logs within UTC ±5s.

Implements Planning/06 §5.1, TC-CP1-12a, INV-1 (Control/Data Plane separation),
and INV-4 (never print raw MACs or PII in output).
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
from collections import defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

KEY_FIELDS: tuple[str, ...] = (
    "correlation_key",
    "correlation_id",
    "attempt_id",
    "acct_session_id",
    "Acct-Session-Id",
    "external_session_id",
    "client_mac_hash",
    "ap_mac_hash",
)

PRIMARY_KEY_NAMES: frozenset[str] = frozenset(
    {
        "correlation_key",
        "correlation_id",
        "attempt_id",
        "acct_session_id",
        "external_session_id",
    }
)

TS_FIELDS: tuple[str, ...] = (
    "started_at",
    "timestamp_utc",
    "occurred_at",
    "timestamp",
    "event_time",
    "ts",
)

EVENT_TYPE_FIELDS: tuple[str, ...] = (
    "event_type",
    "acct_status_type",
    "Acct-Status-Type",
    "type",
    "action",
)


@dataclass(frozen=True, slots=True)
class LogRecord:
    source: str
    index: int
    timestamp_utc: datetime
    keys: dict[str, str]
    lifecycle_state: str | None
    event_type: str | None
    is_session_record: bool


@dataclass(frozen=True, slots=True)
class Violation:
    code: str
    message: str
    record_ref: str


@dataclass(frozen=True, slots=True)
class ReconciliationResult:
    matched_count: int
    max_drift_seconds: float
    tolerance_seconds: float
    violations: list[Violation]

    @property
    def passed(self) -> bool:
        return self.matched_count >= 1 and not self.violations


def _canonical_key_name(raw_key: str) -> str:
    lowered = raw_key.strip().lower().replace("-", "_")
    if lowered == "acct_session_id" or lowered == "external_session_id":
        return "acct_session_id"
    if lowered == "correlation_key" or lowered == "correlation_id":
        return "correlation_key"
    return lowered


def _parse_iso_utc(raw: Any) -> datetime:
    if not isinstance(raw, str):
        raise ValueError("timestamp must be an ISO-8601 string")
    value = raw.strip()
    if not value:
        raise ValueError("timestamp is empty")
    if value.endswith(("Z", "z")):
        value = f"{value[:-1]}+00:00"
    parsed = datetime.fromisoformat(value)
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError(
            "timestamp must include timezone offset or 'Z' (naive timestamps rejected)"
        )
    return parsed.astimezone(UTC)


def _extract_str(row: Mapping[str, Any], field_names: Sequence[str]) -> str | None:
    lower_map = {str(k).strip().lower(): v for k, v in row.items()}
    for name in field_names:
        val = lower_map.get(name.lower())
        if val is None:
            continue
        text = str(val).strip()
        if text:
            return text
    return None


def _extract_keys(row: Mapping[str, Any]) -> dict[str, str]:
    keys: dict[str, str] = {}
    for raw_k, raw_v in row.items():
        k_str = str(raw_k).strip()
        if k_str not in KEY_FIELDS and k_str.lower() not in {f.lower() for f in KEY_FIELDS}:
            continue
        if raw_v is None:
            continue
        val = str(raw_v).strip()
        if not val:
            continue
        canon = _canonical_key_name(k_str)
        keys.setdefault(canon, val)
    return keys


def _load_raw_rows(path: Path) -> list[dict[str, Any]]:
    if not path.is_file():
        raise ValueError(f"input file not found: {path}")
    text = path.read_text(encoding="utf-8").strip()
    if not text:
        raise ValueError(f"input file is empty: {path}")

    suffix = path.suffix.lower()
    if suffix == ".csv":
        with path.open("r", encoding="utf-8", newline="") as handle:
            reader = csv.DictReader(handle)
            rows = [dict(r) for r in reader]
        if not rows:
            raise ValueError(f"CSV file contains no data rows: {path}")
        return rows

    if suffix == ".json":
        data = json.loads(text)
        if not isinstance(data, list) or not all(isinstance(item, dict) for item in data):
            raise ValueError(f"JSON file must contain an array of objects: {path}")
        if not data:
            raise ValueError(f"JSON file contains no records: {path}")
        return [dict(item) for item in data]

    if suffix in {".jsonl", ".ndjson"}:
        rows_jsonl: list[dict[str, Any]] = []
        for line_no, line in enumerate(text.splitlines(), start=1):
            stripped = line.strip()
            if not stripped:
                continue
            item = json.loads(stripped)
            if not isinstance(item, dict):
                raise ValueError(f"JSONL line {line_no} in {path} is not a JSON object")
            rows_jsonl.append(dict(item))
        if not rows_jsonl:
            raise ValueError(f"JSONL file contains no records: {path}")
        return rows_jsonl

    # Fallback: auto-detect JSON array vs JSONL
    if text.startswith("["):
        data_auto = json.loads(text)
        if not isinstance(data_auto, list) or not all(isinstance(i, dict) for i in data_auto):
            raise ValueError(f"unsupported JSON structure in {path}")
        if not data_auto:
            raise ValueError(f"JSON file contains no records: {path}")
        return [dict(i) for i in data_auto]

    auto_rows: list[dict[str, Any]] = []
    for line_no, line in enumerate(text.splitlines(), start=1):
        stripped = line.strip()
        if not stripped:
            continue
        item = json.loads(stripped)
        if not isinstance(item, dict):
            raise ValueError(f"line {line_no} in {path} is not a JSON object")
        auto_rows.append(dict(item))
    if not auto_rows:
        raise ValueError(f"input file contains no records: {path}")
    return auto_rows


def _parse_records(path: Path, source: str) -> tuple[list[LogRecord], list[Violation]]:
    rows = _load_raw_rows(path)
    records: list[LogRecord] = []
    violations: list[Violation] = []

    for idx, row in enumerate(rows, start=1):
        ref = f"{source}[{idx}]"
        raw_ts = _extract_str(row, TS_FIELDS)
        if raw_ts is None:
            violations.append(
                Violation(
                    code="MISSING_TIMESTAMP",
                    message="record has no timestamp field",
                    record_ref=ref,
                )
            )
            continue
        try:
            ts_utc = _parse_iso_utc(raw_ts)
        except ValueError as exc:
            violations.append(Violation(code="INVALID_TIMESTAMP", message=str(exc), record_ref=ref))
            continue

        keys = _extract_keys(row)
        if not keys:
            violations.append(
                Violation(
                    code="MISSING_KEYS", message="record has no reconciliation keys", record_ref=ref
                )
            )
            continue

        lifecycle = _extract_str(row, ("lifecycle_state",))
        lifecycle_upper = lifecycle.upper() if lifecycle is not None else None
        event_type = _extract_str(row, EVENT_TYPE_FIELDS)
        event_upper = event_type.upper() if event_type is not None else None
        table_name = (_extract_str(row, ("table", "record_type")) or "").lower()
        is_session = lifecycle_upper is not None or table_name == "network_sessions"

        records.append(
            LogRecord(
                source=source,
                index=idx,
                timestamp_utc=ts_utc,
                keys=keys,
                lifecycle_state=lifecycle_upper,
                event_type=event_upper,
                is_session_record=is_session,
            )
        )
    return records, violations


PRE_AAA_EVENT_TYPES: frozenset[str] = frozenset(
    {
        "IMPRESSION",
        "PORTAL_STARTED",
        "CLICK",
        "CONSENT_ACCEPTED",
        "CONSENT_DECLINED",
        "GRANT_INITIATED",
        "EXPIRED",
        "ERROR",
    }
)

EVENT_PHASE_MAP: dict[str, str] = {
    "START": "START",
    "ACCOUNTING_START": "START",
    "SESSION_ACTIVE": "START",
    "INTERIM": "INTERIM",
    "INTERIM-UPDATE": "INTERIM",
    "INTERIM_UPDATE": "INTERIM",
    "ALIVE": "INTERIM",
    "STOP": "STOP",
    "ACCOUNTING_STOP": "STOP",
    "SESSION_ENDED": "STOP",
}


def _normalize_phase(record: LogRecord) -> str | None:
    if record.event_type is not None:
        return EVENT_PHASE_MAP.get(record.event_type)
    return None


def _is_pre_aaa_control_event(record: LogRecord) -> bool:
    if record.is_session_record:
        return False
    return record.event_type in PRE_AAA_EVENT_TYPES


def _is_start_event(record: LogRecord) -> bool:
    return _normalize_phase(record) == "START"


def _candidate_external_indices(
    swm_rec: LogRecord,
    key_index: dict[tuple[str, str], list[int]],
) -> list[int]:
    primary_matches: set[int] = set()
    hash_matches: set[int] = set()
    for k_name, k_val in swm_rec.keys.items():
        hits = key_index.get((k_name, k_val), [])
        if k_name in PRIMARY_KEY_NAMES:
            primary_matches.update(hits)
        else:
            hash_matches.update(hits)
    if primary_matches:
        return sorted(primary_matches)
    return sorted(hash_matches)


def reconcile(
    swm_path: Path,
    external_path: Path,
    *,
    tolerance_seconds: float = 5.0,
) -> ReconciliationResult:
    if tolerance_seconds < 0:
        raise ValueError("tolerance-seconds must be >= 0")

    swm_records, violations = _parse_records(swm_path, "swm")
    ext_records, ext_violations = _parse_records(external_path, "external")
    violations.extend(ext_violations)

    key_index: dict[tuple[str, str], list[int]] = defaultdict(list)
    for ext_idx, ext_rec in enumerate(ext_records):
        for k_name, k_val in ext_rec.keys.items():
            key_index[(k_name, k_val)].append(ext_idx)

    matched_ext_indices: set[int] = set()
    matched_count = 0
    max_drift = 0.0

    for swm_rec in swm_records:
        if _is_pre_aaa_control_event(swm_rec):
            continue
        ref = f"swm[{swm_rec.index}]"
        candidates = _candidate_external_indices(swm_rec, key_index)
        if not candidates:
            violations.append(
                Violation(
                    code="UNMATCHED_SWM",
                    message="SWM record has no matching external record by reconciliation keys",
                    record_ref=ref,
                )
            )
            if swm_rec.is_session_record and swm_rec.lifecycle_state == "ACTIVE":
                violations.append(
                    Violation(
                        code="INV1_ACTIVE_WITHOUT_START",
                        message="ACTIVE network session lacks matched accounting START event",
                        record_ref=ref,
                    )
                )
            continue

        # Prefer closest timestamp match; for ACTIVE sessions require a START event.
        if swm_rec.is_session_record and swm_rec.lifecycle_state == "ACTIVE":
            start_candidates = [i for i in candidates if _is_start_event(ext_records[i])]
            if not start_candidates:
                violations.append(
                    Violation(
                        code="INV1_ACTIVE_WITHOUT_START",
                        message="ACTIVE network session has no matched external START event",
                        record_ref=ref,
                    )
                )
                continue
            pool = start_candidates
        else:
            swm_phase = _normalize_phase(swm_rec)
            if swm_phase is not None:
                phase_matches = [
                    i for i in candidates if _normalize_phase(ext_records[i]) == swm_phase
                ]
                untyped_matches = [
                    i for i in candidates if _normalize_phase(ext_records[i]) is None
                ]
                pool = phase_matches or untyped_matches or candidates
            else:
                pool = candidates

        best_idx = min(
            pool,
            key=lambda i: abs(
                (swm_rec.timestamp_utc - ext_records[i].timestamp_utc).total_seconds()
            ),
        )
        drift = abs((swm_rec.timestamp_utc - ext_records[best_idx].timestamp_utc).total_seconds())
        max_drift = max(max_drift, drift)
        matched_ext_indices.add(best_idx)
        matched_count += 1

        if drift > tolerance_seconds:
            violations.append(
                Violation(
                    code="CLOCK_DRIFT_EXCEEDED",
                    message=(
                        f"UTC drift {drift:.3f}s exceeds tolerance {tolerance_seconds:.3f}s "
                        f"against external[{ext_records[best_idx].index}]"
                    ),
                    record_ref=ref,
                )
            )

    for ext_idx, ext_rec in enumerate(ext_records):
        if ext_idx not in matched_ext_indices:
            violations.append(
                Violation(
                    code="UNMATCHED_EXTERNAL",
                    message="external record has no matching SWM record by reconciliation keys",
                    record_ref=f"external[{ext_rec.index}]",
                )
            )

    if matched_count == 0 and not violations:
        violations.append(
            Violation(
                code="NO_MATCHES",
                message="no records were matched between SWM and external logs",
                record_ref="summary",
            )
        )

    return ReconciliationResult(
        matched_count=matched_count,
        max_drift_seconds=round(max_drift, 3),
        tolerance_seconds=tolerance_seconds,
        violations=violations,
    )


def _format_text(result: ReconciliationResult) -> str:
    status = "PASS" if result.passed else "FAIL"
    lines = [
        f"STATUS: {status}",
        f"MATCHED: {result.matched_count}",
        f"MAX_DRIFT_SECONDS: {result.max_drift_seconds:.3f}",
        f"TOLERANCE_SECONDS: {result.tolerance_seconds:.3f}",
        f"VIOLATIONS: {len(result.violations)}",
    ]
    for item in result.violations:
        lines.append(f"  - [{item.code}] {item.record_ref}: {item.message}")
    return "\n".join(lines)


def _format_json(result: ReconciliationResult) -> str:
    payload: dict[str, Any] = {
        "status": "PASS" if result.passed else "FAIL",
        "matched_count": result.matched_count,
        "max_drift_seconds": result.max_drift_seconds,
        "tolerance_seconds": result.tolerance_seconds,
        "violation_count": len(result.violations),
        "violations": [
            {"code": v.code, "record_ref": v.record_ref, "message": v.message}
            for v in result.violations
        ],
    }
    return json.dumps(payload, indent=2)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Reconcile SWM logs against FreeRADIUS/Cloud Portal logs within UTC ±5s."
    )
    parser.add_argument(
        "--swm-log", required=True, type=Path, help="SWM log export (JSON/JSONL/CSV)"
    )
    parser.add_argument(
        "--external-log",
        required=True,
        type=Path,
        help="External RADIUS/Cloud Portal log export (JSON/JSONL/CSV)",
    )
    parser.add_argument(
        "--tolerance-seconds",
        type=float,
        default=5.0,
        help="Maximum allowed UTC clock drift in seconds (default: 5.0)",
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
        result = reconcile(
            args.swm_log,
            args.external_log,
            tolerance_seconds=args.tolerance_seconds,
        )
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        err_msg = f"ERROR: {exc}"
        if args.output_format == "json":
            print(json.dumps({"status": "FAIL", "error": err_msg, "violations": []}))
        else:
            print(err_msg, file=sys.stderr)
        return 1

    output = _format_json(result) if args.output_format == "json" else _format_text(result)
    print(output)
    return 0 if result.passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
