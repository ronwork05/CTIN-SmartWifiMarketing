# Active Task

> Evergreen file — **overwrite in place** when switching tasks. Before overwriting, archive the completed task summary to `_ai/archive/<YYYY-MM-DD>-<task-slug>.md`. Do not duplicate architecture or ADR text here; link to `Planning/`.

## Metadata

- **Task ID:** `CP2-BATCH3-001`
- **Title:** Batch 3 (`CP2-07..09`) — Remote Redirect, Dual Allowlist, Audit Logs & Live AP22 Gate (`CP2-0` Complete)
- **Status:** `done` (`idle` | `in_progress` | `blocked` | `done`)
- **Branch:** `feat/cp2-nms-and-portal` *(branched from `main` `3336d07`, tag `v0.1.0-cp1`)*
- **Owner:** Batch 3 Execution Team (`CP2-07` Backend, `CP2-08` Frontend, `CP2-09` Live QA / Evidence)
- **Updated:** `2026-12-30`

## Objective

- Triển khai, kiểm chứng live trên `VM_Lab` + AP22 thật và đóng **Batch 3 (`CP2-07..09`)** — hoàn tất toàn bộ chặng **`CP2-0` NMS (`9/18` task Done)** (`TC-CP2-11..13` PASS, `reconcile_logs.py` `UTC ±5s` `3/3` `0.000s`, Redaction 7/7 `0` findings), đồng bộ tài liệu `.md` và dừng tại cổng PO trước khi mở Batch 4 (`CP2-a`).

## Scope & Non-Goals

- **In scope:** `CP2-07` (immutable redirect revision API, dual `https://` allowlists, masked `audit-logs` API, `QA-06`), `CP2-08` (`/redirects`, `/audit-logs`, `SnapshotConfirmModal`, `QA-03..05`, `QA-07`), `CP2-09` (live `TC-CP2-11..13` on `VM_Lab` + real AP22, P1 fix `b90fa27` propagating `redirect_after_connect` into AP22 `HTML_FORM_POST` `url` field, `reconcile_logs.py` `UTC ±5s`), `test_auth_rbac.py:243` flake fix (`432fa85`), CI `10/10 @live_pg` (`3e4e188`), docs sync (`QA-08`).
- **Out of scope:** `git merge` vào `main`, `git tag`, `Planning/06` §6.2 sign-off checkboxes, Batch 4 (`CP2-10..12` / `CP2-a`), biểu đồ/KPI CP3.

## Checklist

- [x] `CP2-07` (`b0123bd`): `admin_campaigns.py`, `admin_audit.py`, `modules/cms/admin_*`, `analytics/repository.py` `list_entries`, `QA-06` `Cache-Control: no-store` trên `/api/v1`, mutual exclusion dual allowlist, tests `tests/unit/test_admin_campaigns_and_audit.py`.
- [x] `CP2-08` (`f45a8db`): `/redirects`, `/audit-logs`, `SnapshotConfirmModal` (`S1`/`S4` + `snapshot_ref`), `QA-03` reload sync, `QA-04` clean sign-out `/login`, `QA-05` Overview badge/cards, `QA-07` duplicate SSID guard.
- [x] CI & test hardening: `3e4e188` (`10/10 @live_pg` in `db-integration`), `432fa85` (fix `test_auth_rbac.py:243` base64 padding-bit flake).
- [x] `CP2-09` live gate (`b90fa27`): P1 fix propagating `redirect_after_connect` into AP22 `HTML_FORM_POST` hidden `url` field; `TC-CP2-11..13` **3/3 PASS** on `VM_Lab` + real AP22 (`iOS` & `Android`), `ACTIVE/STALE > 960s` verified live, redirect restored to `v3` (`https://example.com/demo-landing`), `reconcile_logs.py` `3/3` (`max_drift=0.000s`, `0` violations), redacted packet outside repo (`check_redaction.py`: `4` files, `0` findings).
- [x] Lưu trữ `CP2-BATCH2-001` tại `_ai/archive/2026-12-30-cp2-batch2-001.md`; đồng bộ `Planning/00-index.md`, `Planning/checkpoints/cp2-execution-plan.md` (dọn `QA-08`), `README.md`, `_ai/live/active-task.md`, `_ai/live/handoff.md`.
- [ ] PO xác nhận mở Batch 4 (`CP2-10..12` — chặng `CP2-a`: `m003_cp2_lead_consent`, Fast-Spike HTML & Lead/Consent Privacy).

## Verification Commands

```bash
python -m ruff check --config backend/pyproject.toml backend/src backend/alembic infra/scripts tests
python -m ruff format --check --config backend/pyproject.toml backend/src backend/alembic infra/scripts tests
python -m mypy --config-file backend/pyproject.toml backend/src/swm backend/alembic infra/scripts tests
python -m pytest -c backend/pyproject.toml -q
python infra/scripts/check_zero_vendor_branching.py backend/src/swm --format text
node admin-ui/scripts/check-zero-vendor-branching.mjs admin-ui/src --format text
python infra/scripts/check_redaction.py . --exclude "tests/*" --exclude "Planning/docs/*" --exclude "admin-ui/package-lock.json" --format text
npx --yes markdownlint-cli2@0.17.2 "**/*.md"
```

## References

- SSOT Index: [Planning/00-index.md](../../Planning/00-index.md)
- CP2 Plan (`In Progress 9/18` — `CP2-0` Complete): [cp2-execution-plan.md](../../Planning/checkpoints/cp2-execution-plan.md)
- Acceptance Matrix (`TC-CP2-11..13`): [06-lab-test-matrix-and-acceptance.md](../../Planning/06-lab-test-matrix-and-acceptance.md)
- Rollback Runbook §3.1: [07-snapshot-rollback-and-recovery-strategy.md](../../Planning/07-snapshot-rollback-and-recovery-strategy.md)
