# Active Task

> Evergreen file — **overwrite in place** when switching tasks. Before overwriting, archive the completed task summary to `_ai/archive/<YYYY-MM-DD>-<task-slug>.md`. Do not duplicate architecture or ADR text here; link to `Planning/`.

## Metadata

- **Task ID:** `CP2-BATCH2-001`
- **Title:** Batch 2 (`CP2-04..06`) — NMS Inventory, Capability Matrix, RADIUS Observation & Integration Tests
- **Status:** `done` (`idle` | `in_progress` | `blocked` | `done`)
- **Branch:** `feat/cp2-nms-and-portal` *(branched from `main` `3336d07`, tag `v0.1.0-cp1`)*
- **Owner:** Batch 2 Execution Team (`CP2-04` Backend, `CP2-05` Frontend, `CP2-06` QA)
- **Updated:** `2026-12-30`

## Objective

- Triển khai và kiểm chứng toàn diện **Batch 2 (`CP2-04..06`)** của `CP2-0` (NMS Soft CRUD cho `locations` & `access_points`, Capability Matrix trung thực, tách bạch `health_state`/`last_observed_at` vs `lifecycle_state`/`observation_state`, UI `admin-ui/` kèm drawer Runbook `Planning/07 §3.1`, và suite tích hợp `TC-CP2-11/12` + `INV-5`), đồng bộ tài liệu `.md`, commit nguyên tử và push lên `origin/feat/cp2-nms-and-portal`.

## Scope & Non-Goals

- **In scope:** `CP2-04` (NMS API/service/repo/config), `CP2-05` (`admin-ui/` Locations, Access Points, Capability Matrix, Runbook Drawer, Sessions table), `CP2-06` (`tests/integration/test_nms_inventory_api.py` + CI-parity checks), đồng bộ `.md`, commit & push lên `feat/cp2-nms-and-portal`.
- **Out of scope:** `git merge` vào `main`, `git tag`, `infra/`, `.github/workflows/ci.yml`, `CP2-07..09` (Batch 3), biểu đồ/KPI CP3, triển khai live `VM_Lab`.

## Checklist

- [x] `CP2-04`: `NmsConfig` (`SWM_SESSION_STALE_SECONDS=960`), DTO/repository/service soft CRUD `locations` & `access_points` (`row_version` → `409 CONFLICT`, Archive/Retire, cấm xóa cứng), Capability Matrix từ `AdapterRegistry`, `GET /api/v1/admin/access-points/{ap_id}/sessions` tách `lifecycle_state` vs `observation_state`, unit tests `tests/unit/test_admin_nms.py`.
- [x] `CP2-05`: `admin-ui/` màn hình `/locations`, `/access-points`, `/access-points/[apId]`, `CapabilityMatrixPanel` (khóa Tier 2 theo `tier2_actions_enabled`, `0` vendor branching), `RunbookDrawer` (`Planning/07 §3.1`), `ApSessionsTable`, xử lý `409 CONFLICT` kèm reload, build standalone pass.
- [x] `CP2-06`: `tests/integration/test_nms_inventory_api.py` (`TC-CP2-11`, `TC-CP2-12`, dual-stack `INV-5`, 1 `@live_pg`), chuẩn hóa format `test_admin_nms.py` theo `backend/pyproject.toml`, full CI-parity verification (`ruff`, `mypy`, `pytest`, `eslint`, `tsc`, `next build`, `INV-5`, `check_redaction.py`, LF).
- [x] Lưu trữ `CP2-BATCH1-001` tại `_ai/archive/2026-12-30-cp2-batch1-001.md`; cập nhật `Planning/00-index.md`, `Planning/checkpoints/cp2-execution-plan.md`, `README.md`, `_ai/live/active-task.md`, `_ai/live/handoff.md`.
- [x] Commit nguyên tử (`CP2-04`, `CP2-05`, `CP2-06`, `docs`) và push lên `origin/feat/cp2-nms-and-portal` (theo chỉ thị PO).
- [ ] PO xác nhận mở Batch 3 (`CP2-07..09`; lưu ý bật `VM_Lab` + AP22 thật cho `CP2-09`).

## Verification Commands

```bash
python -m ruff check --config backend/pyproject.toml backend/src backend/alembic infra/scripts tests
python -m ruff format --check --config backend/pyproject.toml backend/src backend/alembic infra/scripts tests
python -m mypy --config-file backend/pyproject.toml backend/src/swm backend/alembic infra/scripts tests
python -m pytest -c backend/pyproject.toml
python infra/scripts/check_zero_vendor_branching.py backend/src/swm --format text
node admin-ui/scripts/check-zero-vendor-branching.mjs admin-ui/src --format text
python infra/scripts/check_redaction.py . --exclude "tests/*" --exclude "Planning/docs/*" --exclude "admin-ui/package-lock.json" --format text
```

## References

- SSOT Index: [Planning/00-index.md](../../Planning/00-index.md)
- CP2 Plan (`In Progress 6/18`): [cp2-execution-plan.md](../../Planning/checkpoints/cp2-execution-plan.md)
- SDD (Batch 2 NMS/Observation): [03-system-design-document.md](../../Planning/03-system-design-document.md)
- Rollback Runbook §3.1: [07-snapshot-rollback-and-recovery-strategy.md](../../Planning/07-snapshot-rollback-and-recovery-strategy.md)
