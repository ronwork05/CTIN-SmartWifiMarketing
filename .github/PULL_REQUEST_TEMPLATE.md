# Mô tả Pull Request

## 1. Mục tiêu & Ngữ cảnh

- Mô tả ngắn gọn vấn đề cần giải quyết hoặc tính năng được bổ sung:
- Tài liệu liên quan (`Planning/`, Checkpoint, ADR hoặc Issue):

## 2. Tóm tắt thay đổi

- Liệt kê các thay đổi chính theo nhóm file hoặc module:
- Có thay đổi phá vỡ tương thích ngược (breaking change) không? (`Có` / `Không`)

## 3. Kết quả kiểm chứng

| Kiểm tra | Lệnh / Workflow | Trạng thái (`PASS` / `SKIPPED` / `N/A`) |
| :--- | :--- | :--- |
| Security & Invariants (`INV-4` / `INV-5`) | `check_zero_vendor_branching.py` / `check_redaction.py` / `gitleaks` | |
| Python Quality (Lint / Format / Typecheck) | `ruff check`, `ruff format --check`, `mypy --strict` | |
| Unit / Contract / Fail-Closed Tests | `pytest` | |
| DB Migration (PostgreSQL 16) | `alembic upgrade -> downgrade -> upgrade` | |
| Infra Hygiene | `yamllint`, `shellcheck`, `hadolint`, `docker compose config -q`, `nginx -t` | |
| Markdown Hygiene | `markdownlint-cli2` | |

## 4. Checklist trước khi merge (PO Sign-off Gate)

- [ ] Chỉ thay đổi đúng phạm vi PR; không trộn refactor ngoài lề.
- [ ] Tuân thủ 5 bất biến kiến trúc (`INV-1..5`) và biên giới Modular Monolith (`ADR-011`).
- [ ] Tuân thủ SSOT: kiến trúc, ADR và trạng thái checkpoint được cập nhật trong `Planning/` (không lặp lại trong `_ai/`).
- [ ] Đã cập nhật `_ai/live/handoff.md` (`<60` lines) và archive task cũ nếu hoàn tất task.
- [ ] Không chứa `.env`, secret, shared secret RADIUS, khóa riêng, PII, raw MAC/IP/VLAN/hostname thật hoặc file nháp trong `_ai/sandbox/`.
- [ ] Đã kiểm tra diff, encoding UTF-8 và line ending `LF` (trừ `*.bat`/`*.cmd`).
- [ ] Với thay đổi ADR/phạm vi, nghiệm thu Checkpoint, `merge` vào `main` hoặc gắn `tag`: đã có **PO Sign-off**.
