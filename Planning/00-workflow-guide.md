# Hướng dẫn Quy trình Vận hành Song song — CTIN SWM

Tài liệu này mô tả quy trình cộng tác giữa **môi trường phát triển cục bộ (Antigravity)**, **Google Drive for Desktop**, **NotebookLM** và **Gemini**, đồng thời khóa chặt ranh giới dữ liệu ngoài repo (`swm-lab-private/`) và **cổng dừng PO (PO Sign-off Gate)** của dự án **CTIN Smart WiFi Marketing (SWM)**.

## 1. Sơ đồ luồng vận hành song song

```mermaid
flowchart LR
  GH["GitHub Repository (origin)"] -->|"git clone / pull"| LOCAL["Local Repo (Antigravity IDE/Agent)"]
  LOCAL -->|"git commit / push (PO Gate)"| GH
  LOCAL -->|"Sync #1 (chủ động)"| GD1["Google Drive: Planning/"]
  LOCAL -->|"Sync #2 (chủ động)"| GD2["Google Drive: _ai/live/"]
  GD1 --> NLM["NotebookLM (7 nguồn cố định + toggle)"]
  GD2 --> NLM
  NLM --> GEM["Gemini (Hỏi đáp / Phân tích / Soạn prompt)"]
  GEM -->|"Prompt chuẩn hóa"| LOCAL
```

> **Lưu ý ranh giới:** Quy trình chuẩn hóa repo cục bộ **không** tự động ghi lên Google Drive. Dữ liệu nhạy cảm Lab (`swm-lab-private/`, ảnh gốc, snapshot `S1..S4`, `.env` thật, cert/key) tuyệt đối nằm ngoài Git và không đồng bộ vào NotebookLM.

## 2. Danh sách nguồn NotebookLM (7 nguồn cố định + nguồn bật/tắt)

| Nhóm | Nguồn | Vai trò | Ghi chú |
| :--- | :--- | :--- | :--- |
| **Cố định (1/7)** | `Planning/00-index.md` | Mục lục tổng (SSOT) & trạng thái dự án | Luôn bật |
| **Cố định (2/7)** | `Planning/02-system-architecture.md` | Kiến trúc 3 tầng, `INV-1..5`, 7 module, Threat Model | Luôn bật |
| **Cố định (3/7)** | `Planning/03-system-design-document.md` | Tech Stack, Modular Monolith, State Machine, API | Luôn bật |
| **Cố định (4/7)** | `Planning/06-lab-test-matrix-and-acceptance.md` | `TC-CP1/2/3`, đối soát `UTC ±5s`, Redaction, PO Sign-off | Luôn bật |
| **Cố định (5/7)** | `_ai/live/rules.md` | Luật vận hành AI & chỉ mục 16 persona skills | Luôn bật |
| **Cố định (6/7)** | `_ai/live/handoff.md` | Trạng thái phiên mới nhất (`<60` dòng) | Evergreen |
| **Cố định (7/7)** | `_ai/live/active-task.md` | Spec & checklist task đang chạy | Evergreen |
| **Bật/tắt** | `Planning/00`, `01`, `04`, `05`, `07`, `08`, `09` | Brainstorm, Roadmap, Adapter, Data Model, Rollback, ADR, Risks | Bật theo chủ đề |
| **Bật/tắt** | `Planning/checkpoints/*.md` | Kế hoạch & gói nghiệm thu checkpoint | Chỉ bật CP đang chạy |
| **Cấm nạp** | `.agents/agency-agents/`, `.agents/skills/` | File skill dài; Gemini tra qua bảng Index trong `_ai/live/rules.md` | Không đồng bộ |
| **Cấm nạp** | `_ai/archive/`, `_ai/sandbox/` | Task cũ và file nháp cục bộ | Gây nhiễu ngữ cảnh |
| **Cấm nạp** | `Planning/docs/` | Tài liệu lịch sử chỉ đọc, không phải baseline | Dễ lệch chuẩn v2.0 |
| **Cấm nạp** | `backend/`, `tests/`, `infra/`, `CHANGELOG.md` | Mã nguồn và cấu hình chi tiết | Tốn token |
| **Cấm nạp** | `swm-lab-private/`, `.env*` thật, key/cert | Bí mật & bằng chứng chưa redaction | Vi phạm `INV-4` |

> `Planning/00-workflow-guide.md` dành cho con người vận hành; chỉ nạp vào NotebookLM khi muốn tinh chỉnh quy trình.

## 3. Cơ chế Evergreen Overwrite & Đồng bộ tức thì

- **`_ai/live/handoff.md`:** Luôn bị **ghi đè tại chỗ** cuối mỗi phiên (`<60` dòng: `Completed`, `Modified Files`, `Lint & Test Results`, `Open Blockers`, `Suggested Next Step`).
- **`_ai/live/active-task.md`:** Luôn bị **ghi đè tại chỗ** khi đổi task; trước khi ghi đè, lưu bản tóm tắt task cũ vào `_ai/archive/<YYYY-MM-DD>-<task-slug>.md`.

### Thao tác đồng bộ trước khi hỏi Gemini

1. Đảm bảo bản cập nhật mới của `Planning/` và `_ai/live/` đã được đồng bộ sang Google Drive (xác nhận không chứa dữ liệu vi phạm `INV-4`).
2. Trong NotebookLM, mở `handoff.md` (và `active-task.md` nếu đổi task) rồi bấm **Sync with Google Drive**.

## 4. Vòng lặp hằng ngày & Kỷ luật nhánh Git

### Vòng lặp làm việc hằng ngày

1. **Mở phiên Antigravity:** Đọc Hiến pháp `AGENTS.md` (tự động nạp) + 3 file bootstrap (`Planning/00-index.md`, `_ai/live/handoff.md`, `_ai/live/active-task.md`).
2. **Nạp persona theo nhu cầu (On-Demand):** Chỉ mở `.agents/agency-agents/skills/<slug>/SKILL.md` khi tác vụ khớp trigger trong `_ai/live/rules.md`.
3. **Thực thi & Kiểm chứng fail-fast:** `lint/format` → `typecheck` → `test` → `build` → `check_zero_vendor_branching.py` / `check_redaction.py`.
4. **Đóng phiên:** Cập nhật `Planning/` nếu đổi kiến trúc/ADR/checkpoint; ghi đè `_ai/live/handoff.md` (`<60` dòng); dừng chờ PO khi chạm cổng duyệt.

### Kỷ luật nhánh Git & Cổng dừng PO

- Nhánh `main` là baseline ổn định đã qua PO Sign-off (ví dụ tag `v0.1.0-cp1` tại `dd6a210`).
- Mọi thay đổi mã nguồn, cấu hình hoặc tài liệu phải thực hiện trên nhánh riêng (`feat/*`, `fix/*`, `chore/*`, `ci/*`) tách từ `main`.
- **CI không thay thế Hardware Gate:** Kết quả xanh trên GitHub Actions không bao giờ thay thế AP22 `3/3` OS (`iOS`, `Android`, `Windows`), đối soát `UTC ±5s`, rollback drill (`< 15 phút` RTO), hoặc chữ ký PO tại [06-lab-test-matrix-and-acceptance.md](./06-lab-test-matrix-and-acceptance.md) §6.
- Mọi thao tác `git merge` vào `main`, `git tag`, `git push`, thay đổi ADR hoặc phạm vi đều **phải có xác nhận tường minh từ PO**.
