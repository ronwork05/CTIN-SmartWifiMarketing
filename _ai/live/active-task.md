# Active Task

> Evergreen file — **overwrite in place** when switching tasks. Before overwriting, archive the completed task summary to `_ai/archive/<YYYY-MM-DD>-<task-slug>.md`. Do not duplicate architecture or ADR text here; link to `Planning/`.

## Metadata

- **Task ID:** `CP2-PLAN-001`
- **Title:** Chốt thiết kế kéo Dashboard AP (NMS) lên đầu CP2 & đồng bộ tài liệu SSOT
- **Status:** `in_progress` (`idle` | `in_progress` | `blocked` | `done`)
- **Branch:** `feat/cp2-nms-and-portal` *(đang dừng tại cổng PO Sign-off Gate trước khi triển khai Batch 1)*
- **Owner:** Principal Solutions Architect / PO Review
- **Updated:** `2026-12-30`

## Objective

- Đưa hạng mục **Dashboard quản trị AP (NMS + khung `admin-ui/`)** từ CP3 lên đầu CP2 (`CP2-0 → CP2-a → CP2-b`), đồng bộ nhất quán vào `Planning/` và `_ai/live/` theo 8 quyết định PO (`Q1-A`, `Q2..Q8-Default`), bảo toàn 5 bất biến (`INV-1..5`).

## Scope & Non-Goals

- **In scope:** Tài liệu `.md` trong `Planning/` (bao gồm `Planning/checkpoints/cp2-execution-plan.md`), `_ai/live/`, và `_ai/archive/2026-12-30-repo-std-001.md`.
- **Out of scope:** `backend/**`, `frontend/**`, `admin-ui/**`, `infra/**`, `tests/**`, `migrations/**`, `git commit`/`push`/`merge`/`tag`/tạo nhánh.

## Checklist

- [x] Lưu trữ task hoàn tất `REPO-STD-001` vào `_ai/archive/2026-12-30-repo-std-001.md`.
- [x] Pha 1 — Phỏng vấn `Grill-Me` (`Q1..Q8`) và nhận xác nhận từ PO (`Q1-A`, `Q2..Q8-Default`).
- [x] Pha 2 — Tạo [cp2-execution-plan.md](../../Planning/checkpoints/cp2-execution-plan.md) và đồng bộ `Planning/00-index.md`, `01`, `02`, `03`, `05`, `06`, `07`, `08` (`ADR-013` *Proposed*), `09`.
- [x] Cập nhật `_ai/live/active-task.md` và `_ai/live/handoff.md` (`<60` dòng).
- [ ] PO rà soát & ký duyệt `cp2-execution-plan.md` + `ADR-013` trước khi mở nhánh triển khai `CP2-0`.

## Verification Commands

```bash
markdownlint-cli2 "**/*.md"
python infra/scripts/check_redaction.py . --exclude "tests/*" --exclude "Planning/docs/*" --format text
git status --short
```

## References

- SSOT Index: [Planning/00-index.md](../../Planning/00-index.md)
- CP2 Plan (Draft): [cp2-execution-plan.md](../../Planning/checkpoints/cp2-execution-plan.md)
- ADR-013 (Proposed): [08-architecture-decision-records.md](../../Planning/08-architecture-decision-records.md)
