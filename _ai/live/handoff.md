# Session Handoff

> Evergreen file — **overwrite in place** at the end of every session (strictly `<60` lines). Do not duplicate architecture or ADR text here; link to `Planning/`.

- **Last Updated:** `2026-12-30`
- **Branch:** `feat/cp2-nms-and-portal` *(from `main` `3336d07`, tag `v0.1.0-cp1`; Batch 1–3 `CP2-01..09` Done — `CP2-0` NMS Complete `9/18`, no merge/tag)*
- **Active Task:** [active-task.md](./active-task.md) (`CP2-BATCH3-001` — Done)
- **SSOT Index:** [00-index.md](../../Planning/00-index.md)

## Completed

- **`CP2-07` (`b0123bd`, Backend + `QA-06`):** Immutable `campaign_revision` publish API, dual `https://` allowlist mutual exclusion (`allowed_redirect_hosts` vs `allowed_grant_hosts_json`), masked read-only `GET /api/v1/admin/audit-logs`, `Cache-Control: no-store` on `/api/v1`.
- **`CP2-08` (`f45a8db`, `admin-ui/` + `QA-03..05`, `QA-07`):** `/redirects`, `/audit-logs`, `SnapshotConfirmModal` (`S1`/`S4` + `snapshot_ref`), `409` header reload sync, clean sign-out `/login` (no `?next=`), Overview badge/cards, duplicate SSID guard.
- **CI & Flake Fixes (`3e4e188`, `432fa85`):** Wired `test_admin_campaigns_and_audit.py` into PG16 `db-integration` (`10/10 @live_pg`); fixed `test_auth_rbac.py:243` base64 padding-bit flake.
- **`CP2-09` Live Gate & P1 Fix (`b90fa27`):** Fixed `PortalService.decide()` + `HpeInstantOnAdapter.build_grant_action()` to propagate `redirect_after_connect` into AP22 `HTML_FORM_POST` `url` field. Verified **`TC-CP2-11..13` `3/3 PASS`** on `VM_Lab` + real AP22 (`iOS`/`Android`, `ACTIVE/STALE > 960s`, Guest isolation `404`/`BLOCKED`, redirect `v2` verified & restored to `v3`, `/audit-logs` `Total: 2`).
- **`UTC ±5s` Reconciliation:** `reconcile_logs.py` (`network_sessions` vs FreeRADIUS `radacct`): **`STATUS: PASS`, `MATCHED: 3`, `MAX_DRIFT_SECONDS: 0.000`, `VIOLATIONS: 0`**, NTP `Etc/UTC` synced.
- Archived `CP2-BATCH2-001` and synced `Planning/00-index.md`, `Planning/checkpoints/cp2-execution-plan.md` (`QA-08`), `README.md`, `_ai/live/{active-task,handoff}.md`.

## Modified Files

- **Backend/Tests:** `adapters/{base,hpe_instant_on,mock}.py`, `delivery/service.py`, `api/middleware.py`, `api/v1/{admin_audit,admin_campaigns,admin_nms}.py`, `main.py`, `modules/analytics/repository.py`, `modules/cms/{__init__,admin_models,admin_repository,admin_service}.py`, `modules/nms/inventory_service.py`, `tests/unit/{test_admin_campaigns_and_audit,test_auth_rbac}.py`.
- **Frontend:** `admin-ui/src/app/(protected)/{page,redirects/page,audit-logs/page}.tsx`, `admin-ui/src/components/{audit,common,redirects}/**`, `auth/{AuthGuard,AuthProvider}.tsx`, `nms/{AccessPointDetailView,AccessPointFormModal,AccessPointsManager}.tsx`, `shell/AdminShell.tsx`, `lib/api-client.ts`.
- **CI/Docs:** `.github/workflows/ci.yml`, `Planning/00-index.md`, `Planning/checkpoints/cp2-execution-plan.md`, `README.md`, `_ai/archive/2026-12-30-cp2-batch2-001.md`, `_ai/live/{active-task,handoff}.md`.

## Lint & Test Results

- `ruff check`, `ruff format --check` (`102` files), `mypy --strict` (`102` files): `PASS`.
- `pytest -c backend/pyproject.toml -q`: `424 passed, 10 skipped (@live_pg), 0 failed`.
- `SWM CI` on `b90fa27` (`push` `52735465792` & `PR` `52735471265`): **`8/8` jobs `success`** (incl. `10/10 @live_pg`).
- `INV-5` (`68` backend + `36` `admin-ui` files), `check_redaction.py` (repo + `4` external `evidence/cp2/redacted/` files): `0` findings.

## Open Blockers

- None for closing `CP2-0`.
- Pending minor `P3` backlog noted for before Small Size: `QA-09` (`admin.conf.template` `location /` CSP tightening for Next.js hydration).

## Suggested Next Step

1. Wait for explicit PO confirmation before opening **Batch 4 (`CP2-10..12`, chặng `CP2-a`)**: `m003_cp2_lead_consent`, Fast-Spike HTML (`SWM-DemoBasic`, `SWM-DemoAdvanced`), and Lead/Consent Privacy tests.
