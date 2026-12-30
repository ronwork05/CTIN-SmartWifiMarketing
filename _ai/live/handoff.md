# Session Handoff

> Evergreen file — **overwrite in place** at the end of every session (strictly `<60` lines). Do not duplicate architecture or ADR text here; link to `Planning/`.

- **Last Updated:** `2026-12-30`
- **Branch:** `feat/cp2-nms-and-portal` *(branched from `main` `3336d07`, tag `v0.1.0-cp1`; Batch 1–2 `CP2-01..06` committed & pushed to `origin/feat/cp2-nms-and-portal`, no merge/tag)*
- **Active Task:** [active-task.md](./active-task.md) (`CP2-BATCH2-001` — Done)
- **SSOT Index:** [00-index.md](../../Planning/00-index.md)

## Completed

- **`CP2-04` (Backend NMS):** Soft CRUD `locations` & `access_points` (`row_version` → `409 CONFLICT`, Archive/Retire, no `DELETE`), `SWM_SESSION_STALE_SECONDS=960`, Capability Matrix via `AdapterRegistry`, separated `ap.health_state`/`last_observed_at` vs `network_sessions` (`lifecycle_state`/`observation_state`), `/api/v1/admin/*` router & unit tests.
- **`CP2-05` (`admin-ui` NMS):** `/locations`, `/access-points`, `/access-points/[apId]`, `CapabilityMatrixPanel` (Tier 2 locked via `tier2_actions_enabled`, `0` vendor branching), `RunbookDrawer` (`Planning/07 §3.1`), `ApSessionsTable`, `409 CONFLICT` reload UX, standalone build verified.
- **`CP2-06` (QA/Integration):** Added `tests/integration/test_nms_inventory_api.py` (`TC-CP2-11/12`, AAA→RADIUS `START/INTERIM/STOP`, `STALE > 960s`, dual-stack `INV-5`, `@live_pg`), formatted `test_admin_nms.py` to CI ruff config.
- Archived `CP2-BATCH1-001` and synced `Planning/00-index.md`, `Planning/checkpoints/cp2-execution-plan.md`, `README.md`, `_ai/live/{active-task,handoff}.md`.

## Modified Files

- **Backend (`CP2-04`):** `backend/src/swm/modules/nms/{__init__,config,inventory_models,inventory_repository,inventory_service}.py`, `backend/src/swm/api/v1/admin_nms.py`, `backend/src/swm/main.py`, `tests/unit/test_admin_nms.py`.
- **Frontend (`CP2-05`):** `admin-ui/src/app/(protected)/locations/page.tsx`, `admin-ui/src/app/(protected)/access-points/{page.tsx,[apId]/page.tsx}`, `admin-ui/src/components/nms/**`.
- **Tests (`CP2-06`):** `tests/integration/test_nms_inventory_api.py`.
- **Docs:** `Planning/00-index.md`, `Planning/checkpoints/cp2-execution-plan.md`, `README.md`, `_ai/archive/2026-12-30-cp2-batch1-001.md`, `_ai/live/{active-task,handoff}.md`.

## Lint & Test Results

- `ruff check` & `ruff format --check` (`--config backend/pyproject.toml`, `96` files): `PASS`.
- `mypy --strict` (`backend/pyproject.toml`, `96` files): `PASS` (`0` issues).
- `pytest`: `416 passed, 10 skipped` (live PG16), `exit 0`; `test_nms_inventory_api.py`: `5 passed, 1 skipped`.
- `eslint . --max-warnings=0`, `tsc --noEmit`, `check:inv5` (AST, `29` files), `next build` (`TZ=Etc/UTC`, `9/9` pages, `.next/standalone/server.js`): `PASS`.
- Backend `INV-5` (`63` files), `check_redaction.py` (`223` files, CI flags), LF check (`CRLF_FILES: []`): `PASS` (`0` findings).

## Open Blockers

- None for starting `CP2-07` & `CP2-08` (Batch 3).
- Live PostgreSQL 16 tests (`10` `@live_pg` cases) were skipped locally (unset `SWM_TEST_DATABASE_URL`); verify on CI `db-integration` or `VM_Lab`.
- Power on `VM_Lab` + real AP22 before closing Batch 3 (`CP2-09`: live `TC-CP2-11..13` & Guest SSID probe).

## Suggested Next Step

1. On PO confirmation, start **Batch 3 (`CP2-07..09`)**: Remote `redirect_after_connect` immutable revision, Dual `https://` Allowlist, `audit_logs` UI + Snapshot Modal (`S1`/`S4`).
2. Monitor CI on `feat/cp2-nms-and-portal` (including `db-integration` PG16 & `admin-ui-quality`).
