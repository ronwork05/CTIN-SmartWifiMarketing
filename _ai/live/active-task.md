# Active Task

> Evergreen file — **overwrite in place** when switching tasks. Before overwriting, archive the completed task summary to `_ai/archive/<YYYY-MM-DD>-<task-slug>.md`. Do not duplicate architecture or ADR text here; link to `Planning/`.

## Metadata

- **Task ID:** `CP2-GATE-001`
- **Title:** Pre-Batch Gate & SSOT Sync CP2 (Khóa giao tiếp Batch 1 & Checklist Snapshot S1..S4)
- **Status:** `done` (`idle` | `in_progress` | `blocked` | `done`)
- **Branch:** `feat/cp2-nms-and-portal` *(tách từ `main` `3336d07`, tag `v0.1.0-cp1` — dừng cổng chờ PO mở Batch 1)*
- **Owner:** Principal Solutions Architect & Release Gate Lead
- **Updated:** `2026-12-30`

## Objective

- Ghi nhận PO phê duyệt `SWM-PLN-CP2-EXEC` (`Approved`) và `ADR-013` (`Accepted`), khóa 3 thông số giao tiếp cho Batch 1 (`CP2-01..03`), chuẩn bị checklist/lệnh Pre-CP2 Golden Snapshot `S1..S4` trước `m002_cp2_auth_rbac`, và bàn giao tại cổng dừng trước khi viết code.

## Scope & Non-Goals

- **In scope:** Tài liệu `.md` trong `Planning/`, `_ai/live/`, và `_ai/archive/2026-12-30-cp2-plan-001.md`.
- **Out of scope:** `backend/**`, `frontend/**`, `admin-ui/**`, `infra/**`, `migrations/**`, `tests/**`, `git commit`/`push`/`merge`/`tag`.

## Checklist

- [x] Lưu trữ task hoàn tất `CP2-PLAN-001` vào `_ai/archive/2026-12-30-cp2-plan-001.md`.
- [x] Nâng `ADR-013` sang `Accepted` và đồng bộ `SWM-PLN-CP2-EXEC = Approved` tại `Planning/00-index.md`, `01`, `03`, `05`, `08`, và `cp2-execution-plan.md`.
- [x] Khóa 3 thông số giao tiếp Batch 1 (`auth` API, cookie/CSRF double-submit, `admin-ui` port/network) tại [cp2-execution-plan.md](../../Planning/checkpoints/cp2-execution-plan.md) §2.0 và đồng bộ [03-system-design-document.md](../../Planning/03-system-design-document.md).
- [x] Bổ sung checklist & lệnh Pre-CP2 Golden Snapshot `S1..S4` (placeholder-safe) trước `m002_cp2_auth_rbac` tại [cp2-execution-plan.md](../../Planning/checkpoints/cp2-execution-plan.md) §5.1.
- [x] Cập nhật `_ai/live/active-task.md` và `_ai/live/handoff.md` (`<60` dòng), gỡ blocker PO Sign-off kế hoạch & ADR-013.
- [ ] PO xác nhận mở Batch 1 (`CP2-01..03`) và thực thi Pre-CP2 Golden Snapshot `S1..S4` ngoài repo trước khi chạy `m002_cp2_auth_rbac`.

## Verification Commands

```bash
markdownlint-cli2 "**/*.md"
python infra/scripts/check_redaction.py . --exclude "tests/*" --exclude "Planning/docs/*" --format text
git status --short
```

## References

- SSOT Index: [Planning/00-index.md](../../Planning/00-index.md)
- CP2 Plan (Approved): [cp2-execution-plan.md](../../Planning/checkpoints/cp2-execution-plan.md)
- ADR-013 (Accepted): [08-architecture-decision-records.md](../../Planning/08-architecture-decision-records.md)
- SDD (Batch 1 Auth/CSRF/Edge): [03-system-design-document.md](../../Planning/03-system-design-document.md)
- Snapshot Strategy (`S1..S4`): [07-snapshot-rollback-and-recovery-strategy.md](../../Planning/07-snapshot-rollback-and-recovery-strategy.md)
