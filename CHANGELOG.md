# Nhật ký Thay đổi (Changelog)

Tài liệu này ghi nhận mọi thay đổi đáng chú ý của **CTIN Smart WiFi Marketing (SWM)** theo chuẩn [Keep a Changelog](https://keepachangelog.com/en/1.1.0/) và [Semantic Versioning](https://semver.org/).

## [Unreleased]

### Đã thêm

- Lớp vận hành AI (`_ai/live/rules.md`, `_ai/live/handoff.md`, `_ai/live/active-task.md`, `_ai/archive/.gitkeep`, `_ai/sandbox/.gitkeep`) chuẩn hóa theo `Repo-Template` nhánh `stack/lab-infra`.
- `.github/copilot-instructions.md` và `.github/PULL_REQUEST_TEMPLATE.md` tích hợp bất biến `INV-1..5`, Redaction 7/7 và cổng duyệt PO.
- Hai Core Persona Skills còn thiếu từ `Repo-Template` (`agency-software-architect`, `agency-reality-checker`) vào `.agents/agency-agents/skills/` (tổng `16` skill active: `8 Core + 8 Extended`).
- `Planning/00-workflow-guide.md` và thư mục `Planning/checkpoints/` lưu trữ hồ sơ theo từng Checkpoint.
- Bộ cấu hình hygiene & linter lai (Tier 1 + Tier 2): `.editorconfig`, `.yamllint.yml`, `.markdownlint.json`, `.markdownlint-cli2.jsonc`, `Makefile` ở gốc repo (gọi thẳng `infra/docker-compose.yml` và `backend/pyproject.toml`).

### Đã thay đổi

- Chuyển đổi `Planning/README.md` thành `Planning/00-index.md` và di chuyển `checkpoint-1-execution-plan.md`, `cp1-acceptance-packet.md` vào `Planning/checkpoints/`; cập nhật toàn bộ liên kết tương đối liên quan.
- Bổ sung khối Session Bootstrap (Tiered Reading) và cập nhật vai trò mới trong `AGENTS.md`, `README.md` và `.agents/agency-agents/MANIFEST.json`.
- Hợp nhất `.pre-commit-config.yaml` (thêm `gitleaks`, `markdownlint-cli2`, `yamllint`, `shellcheck`, `hadolint-docker`, `forbid-ai-sandbox`) và `.github/workflows/ci.yml` (thêm `yamllint`, `hadolint` cho 2 Dockerfile, `markdownlint-cli2`, chặn `_ai/sandbox/`).
- Mở rộng `.gitattributes` (khóa `LF` đa nền tảng) và `.gitignore` (`_ai/sandbox/*`, `references/`, `*.pcap*`, `lab-artifacts/`).

### Giữ nguyên bất biến

- Không chỉnh sửa bất kỳ mã nguồn chính hay cấu hình runtime nào trong `backend/`, `tests/` và `infra/`.

## [0.1.0-cp1] - 2026-12-30

### Hoàn tất Checkpoint 1 (Hardware-First & Multi-Vendor Foundation)

- Hoàn tất `27/27` task CP1 và `12/12` test case phần cứng thật trên `HPE Instant On AP22` (`3/3` OS: `iOS`, `Android`, `Windows`), **PO ký duyệt ngày `2026-12-24`**.
- Hoàn tất gói CI và post-CP1 hygiene (`dd6a210`, PR #18), đồng bộ tiền tố SSID lab (`4b33efb`), chuẩn hóa cấu trúc kho mã nguồn (PR #19, `3336d07`) và cập nhật tag phát hành `v0.1.0-cp1` trỏ tới `3336d07` (`2026-12-30`).
