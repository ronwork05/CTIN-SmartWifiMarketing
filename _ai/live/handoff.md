# Session Handoff

> Evergreen file — **overwrite in place** at the end of every session (strictly `<60` lines). Do not duplicate architecture or ADR text here; link to `Planning/`.

- **Last Updated:** `2026-12-30`
- **Branch:** `feat/cp2-nms-and-portal` *(branched from `main` `3336d07`, tag `v0.1.0-cp1`; Batch 1 `CP2-01..03` committed locally, no push/merge/tag)*
- **Active Task:** [active-task.md](./active-task.md) (`CP2-BATCH1-001` — Done)
- **SSOT Index:** [00-index.md](../../Planning/00-index.md)

## Completed

- Audited Batch 1 (`CP2-01..03`) against locked §2.0 contracts and `INV-1..5`; fixed all blockers `B-01..B-04` (`location_scope` type sync, `ruff format`, remove/ignore `*.tsbuildinfo`, CRLF->LF) and medium items `M-01..M-04` (CI `nginx -t` for both templates, `test_m002` in `db-integration`, `SWM_ADMIN_*` in `.env.example`/`docker-compose.yml`, skip `.next`/`out` in `check_redaction.py`).
- Recorded PO confirmation (`2026-12-30`) that off-repo Pre-CP2 Golden Snapshot `S1..S4` is completed and restore-verified.
- Archived `CP2-GATE-001` to `_ai/archive/2026-12-30-cp2-gate-001.md` and synced `Planning/00-index.md`, `Planning/checkpoints/cp2-execution-plan.md`, `README.md`, `_ai/live/active-task.md`, `_ai/live/handoff.md`.
- Executed 4 atomic local commits on `feat/cp2-nms-and-portal`: `CP2-01` auth/rbac, `CP2-02` admin-ui & CI, `CP2-03` infra edge isolation, and `docs` sync.

## Modified Files

- **Backend (`CP2-01`):** `backend/alembic/versions/m002_cp2_auth_rbac.py`, `backend/src/swm/db/{enums,models,seed_cp2}.py`, `backend/src/swm/core/auth*.py`, `backend/src/swm/api/v1/{__init__,auth}.py`, `backend/src/swm/main.py`, `tests/unit/{test_auth_rbac,test_m002_auth_migration}.py`, `tests/integration/test_m001_migration.py`.
- **Frontend & CI (`CP2-02`):** `admin-ui/**`, `.github/workflows/ci.yml`, `.gitignore`, `.pre-commit-config.yaml`.
- **Infra (`CP2-03`):** `infra/nginx/templates/admin.conf.template`, `infra/docker-compose.yml`, `infra/.env.example`, `infra/host-network/{ufw-lab-rules.sh.template,ufw-after-rules-docker-user.template}`, `infra/scripts/check_redaction.py`.
- **Docs:** `Planning/00-index.md`, `Planning/checkpoints/cp2-execution-plan.md`, `README.md`, `_ai/archive/2026-12-30-cp2-gate-001.md`, `_ai/live/{active-task,handoff}.md`.

## Lint & Test Results

- `eslint . --max-warnings=0`, `tsc --noEmit`, `check:inv5` (AST, `18` files): `PASS` (`0` issues).
- `next build` (`TZ=Etc/UTC`): `PASS` (`9/9` pages, `.next/standalone/server.js` verified).
- `ruff check`, `ruff format --check` (`89` files), `mypy --strict` (`89` files): `PASS`.
- `pytest` (unit/contract/`m001`/`portal_flow`/`capability_truth`): `404 passed, 9 skipped` (live PG16).
- Offline Alembic SQL (`upgrade head`, `downgrade head:base`, `m002:m001`): `PASS`.
- `check_redaction.py` (`206` files, CI flags) & backend `INV-5` (`58` files): `PASS` (`0` findings).
- `docker compose config -q`, `yaml.safe_load`, `nginx -t` (`admin.conf` + `portal.conf`), LF check: `PASS`.

## Open Blockers

- None for opening Batch 2 (`CP2-04..06`).
- Live `VM_Lab` rollout, `m002_cp2_auth_rbac` online upgrade, and `git push`/`merge`/`tag` remain separate operational / PO-gated steps.

## Suggested Next Step

1. On PO confirmation, start Batch 2 (`CP2-04..06`: NMS Inventory, Capability Matrix & RADIUS Observation) on `feat/cp2-nms-and-portal`.
2. Deploy Batch 1 to `VM_Lab` (with `SWM_SEED_ADMIN_*` via env/file) and run live `pytest` against PostgreSQL 16 when ready.
