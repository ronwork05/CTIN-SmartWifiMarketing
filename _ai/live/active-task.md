# Active Task

> Evergreen file — **overwrite in place** when switching tasks. Before overwriting, archive the completed task summary to `_ai/archive/<YYYY-MM-DD>-<task-slug>.md`. Do not duplicate architecture or ADR text here; link to `Planning/`.

## Metadata

- **Task ID:** `CP2-BATCH1-001`
- **Title:** Batch 1 (`CP2-01..03`) — Auth/RBAC, `admin-ui` Scaffold, Edge Isolation & Commit Gate
- **Status:** `done` (`idle` | `in_progress` | `blocked` | `done`)
- **Branch:** `feat/cp2-nms-and-portal` *(branched from `main` `3336d07`, tag `v0.1.0-cp1`)*
- **Owner:** Principal Release Auditor & Batch 1 Execution Team
- **Updated:** `2026-12-30`

## Objective

- Thực thi, kiểm toán và sửa sạch mọi finding (`B-01..B-04`, `M-01..M-04`) của Batch 1 (`CP2-01..03`), ghi nhận PO xác nhận Pre-CP2 Golden Snapshot `S1..S4` đã hoàn tất & kiểm chứng restore ngoài repo, đồng bộ tài liệu `.md` và thực hiện các commit nguyên tử cục bộ (không `push`/`merge`/`tag`).

## Scope & Non-Goals

- **In scope:** `CP2-01` (Auth/RBAC + `m002_cp2_auth_rbac`), `CP2-02` (`admin-ui/` standalone + CI), `CP2-03` (Nginx Admin Edge + Compose + UFW/`DOCKER-USER`), `check_redaction.py` (`.next`/`out`), `.gitignore`, đồng bộ `.md`, commit cục bộ.
- **Out of scope:** `portal.conf.template`, `git push`/`merge`/`tag`, triển khai live trên `VM_Lab`, Batch 2 (`CP2-04..06`).

## Checklist

- [x] `CP2-01`: Migration `m002_cp2_auth_rbac` (`users`, `roles`, `memberships`, triggers, `downgrade()`), env-driven seed, Argon2id, `swm_admin_session` + `swm_admin_csrf` + `X-CSRF-Token`, `auth_version`, login rate limit, MFA flag, RBAC API `/api/v1/auth/{login,logout,me}`.
- [x] `CP2-02`: `admin-ui/` (`Next.js` App Router, `output: 'standalone'`, `PORT=3000`, `TZ=Etc/UTC`, non-root, `0` biểu đồ CP3) & CI `admin-ui-quality`.
- [x] `CP2-03`: `admin.conf.template` (`8443`, `deny <ap22-mgmt-ip>` trước `allow <admin-lan-cidr>`), `docker-compose.yml` (`512m` RAM, `swm_internal` only), `.env.example`, UFW & `DOCKER-USER` templates; `portal.conf.template` giữ nguyên.
- [x] Khắc phục toàn bộ finding kiểm toán `B-01..B-04` (`location_scope` contract, `ruff format`, `*.tsbuildinfo`, LF) và `M-01..M-04` (CI `nginx -t` cả 2 template, `test_m002` trong `db-integration`, `SWM_ADMIN_*` env docs/compose, skip `.next`/`out` trong `check_redaction.py`).
- [x] PO xác nhận đã hoàn tất và kiểm chứng restore bộ **Pre-CP2 Golden Snapshot `S1..S4`** ngoài repo (`2026-12-30`).
- [x] Lưu trữ `CP2-GATE-001`, cập nhật `Planning/00-index.md`, `Planning/checkpoints/cp2-execution-plan.md`, `README.md`, `_ai/live/active-task.md`, `_ai/live/handoff.md`.
- [x] Commit nguyên tử cục bộ trên `feat/cp2-nms-and-portal` (`CP2-01`, `CP2-02`, `CP2-03`, `docs`).
- [ ] PO xác nhận mở Batch 2 (`CP2-04..06`).

## Verification Commands

```bash
python infra/scripts/check_redaction.py . --exclude "tests/*" --exclude "Planning/docs/*" --exclude "admin-ui/package-lock.json" --format text
python infra/scripts/check_zero_vendor_branching.py backend/src/swm --format text
node admin-ui/scripts/check-zero-vendor-branching.mjs admin-ui/src --format text
docker compose -f infra/docker-compose.yml config -q
git status --short -uall
```

## References

- SSOT Index: [Planning/00-index.md](../../Planning/00-index.md)
- CP2 Plan (In Progress `3/18`): [cp2-execution-plan.md](../../Planning/checkpoints/cp2-execution-plan.md)
- SDD (Batch 1 Auth/CSRF/Edge): [03-system-design-document.md](../../Planning/03-system-design-document.md)
- Snapshot Strategy (`S1..S4`): [07-snapshot-rollback-and-recovery-strategy.md](../../Planning/07-snapshot-rollback-and-recovery-strategy.md)
