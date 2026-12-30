# CTIN Smart WiFi Marketing (SWM)

Nền tảng **CTIN Smart WiFi Marketing (SWM)** — khởi tạo lại từ đầu (**Clean-Slate Rebuild / First-Principles Reset**, `Active Baseline v2.0`, ngày `2026-12-16`). **Checkpoint 1 (CP1 — Hardware-First & Multi-Vendor Foundation) đã hoàn tất (`27/27` task `Done`, `12/12` TC PASS trên AP22 thật), được PO ký duyệt ngày `2026-12-24`**, đã merge vào `main` và gắn tag `v0.1.0-cp1` (`2026-12-30`, tại `3336d07` sau gói post-CP1 hygiene & chuẩn hóa cấu trúc PR #19). **Checkpoint 2 (CP2 — `ADR-013 Accepted`) đang triển khai**: Pre-CP2 Golden Snapshot `S1..S4` ngoài repo đã được PO xác nhận hoàn tất & kiểm chứng restore (`2026-12-30`), và **Batch 1–3 (`CP2-01..09`: hoàn tất chặng `CP2-0` NMS gồm Auth/RBAC, `admin-ui`, cô lập Edge, Inventory/Capability Matrix/RADIUS Observation, Remote Redirect bất biến, Dual `https://` Allowlist, Audit Logs & kiểm chứng live `TC-CP2-11..13` trên AP22 thật)** đã hoàn tất (`9/18` task `Done`, `reconcile_logs.py` `3/3`, `max_drift 0.000s`).

---

## 1. Nguồn chuẩn duy nhất (`Planning/`)

Mọi quyết định sản phẩm, kiến trúc, mô hình dữ liệu và tiêu chí nghiệm thu đều lấy từ bộ tài liệu tại [Planning/00-index.md](./Planning/00-index.md):

| Tài liệu | Nội dung trọng tâm |
| :--- | :--- |
| [Planning/00-index.md](./Planning/00-index.md) | Mục lục tổng (SSOT) `v2.0`, Tiered Reading, thuật ngữ, vệ sinh bảo mật & cổng dừng PO |
| [00-workflow-guide.md](./Planning/00-workflow-guide.md) | Quy trình vận hành song song (Local → Drive → NotebookLM → Gemini) & kỷ luật nhánh Git |
| [00-brainstorm.md](./Planning/00-brainstorm.md) | Kết quả phiên phản biện `/grill-me`: 10 quyết định kiến trúc (`A1..A6`, `B1..B4`) |
| [01-enterprise-architecture-and-roadmap.md](./Planning/01-enterprise-architecture-and-roadmap.md) | Bối cảnh kinh doanh, Business Capability Map, lộ trình `CP1 → CP2 → CP3 → CP-ADV`, RACI |
| [02-system-architecture.md](./Planning/02-system-architecture.md) | Kiến trúc 3 tầng, 5 bất biến (`INV-1..5`), 7 module phần mềm, Topology & Threat Model |
| [03-system-design-document.md](./Planning/03-system-design-document.md) | Tech Stack (`Stack Option 1`), cấu trúc Modular Monolith, State Machine, API & bảo mật |
| [04-hardware-abstraction-and-adapter-spec.md](./Planning/04-hardware-abstraction-and-adapter-spec.md) | Hợp đồng `VendorAdapter` Tier 1/2, Capability Matrix, hồ sơ AP22, Mock & Gateway Proxy |
| [05-data-and-analytics-model.md](./Planning/05-data-and-analytics-model.md) | Canonical Domain Model (18 bảng / 6 nhóm miền), định danh 2 tầng, PII/Consent & KPI |
| [06-lab-test-matrix-and-acceptance.md](./Planning/06-lab-test-matrix-and-acceptance.md) | Inventory Lab, Test Suite `TC-CP1/2/3`, đối soát log `UTC ±5s`, Redaction & Sign-off |
| [07-snapshot-rollback-and-recovery-strategy.md](./Planning/07-snapshot-rollback-and-recovery-strategy.md) | Chiến lược Snapshot `S1..S4`, Rollback `< 15 phút`, xử lý sự cố Fail-Closed |
| [08-architecture-decision-records.md](./Planning/08-architecture-decision-records.md) | Nhật ký quyết định kiến trúc `ADR-001..ADR-013` |
| [09-risks-assumptions-and-open-items.md](./Planning/09-risks-assumptions-and-open-items.md) | Sổ rủi ro `R-01..10`, giả định Lab `A-LAB-01..06`, `TBD-01..07`, checklist sang Small Size |
| [checkpoints/checkpoint-1-execution-plan.md](./Planning/checkpoints/checkpoint-1-execution-plan.md) | Kế hoạch triển khai thực thi Checkpoint 1 theo 9 nhóm (27 task) — **Completed & PO Signed-off (`2026-12-24`)** |
| [checkpoints/cp1-acceptance-packet.md](./Planning/checkpoints/cp1-acceptance-packet.md) | Hồ sơ nghiệm thu CP1 (`12/12` TC PASS, `INV-1..5`, Redaction 7/7, Golden `S1..S4`) — **PO Signed-off (`2026-12-24`)** |
| [checkpoints/cp2-execution-plan.md](./Planning/checkpoints/cp2-execution-plan.md) | Kế hoạch triển khai thực thi Checkpoint 2 (18 task, `CP2-0` NMS → `CP2-a` → `CP2-b`) — **Approved; In Progress (`9/18` — hoàn tất chặng `CP2-0` Batch 1–3, chờ PO mở Batch 4 `CP2-10..12`)** |

> **Lưu ý:** Kho [Planning/docs/](./Planning/docs/) chỉ lưu tài liệu tham khảo lịch sử ở trạng thái *chỉ đọc*, **không** phải baseline thiết kế.

---

## 2. Cấu trúc kho mã nguồn & Lớp quản trị AI

```text
.
├── backend/                   # FastAPI Modular Monolith, Alembic, Portal SSR (Jinja2 + HTMX)
├── admin-ui/                  # Next.js App Router standalone, CP2-0 NMS Console (chỉ gắn swm_internal)
├── infra/                     # Docker Compose, Nginx, FreeRADIUS 3.x, scripts INV-4/5 & runbooks
├── tests/                     # Unit, Contract & Integration tests (fail-closed, capability truth)
├── Planning/                  # [SSOT | Sync Drive #1] 00-index.md, 00-workflow-guide.md, 00..09, checkpoints/, docs/
├── _ai/
│   ├── live/                  # [Sync Drive #2] rules.md, handoff.md (<60 dòng), active-task.md
│   ├── archive/               # Lưu trữ task cũ (AI cấm tự đọc)
│   └── sandbox/               # Nháp cục bộ (.gitignore, chỉ giữ .gitkeep)
├── .agents/agency-agents/     # 16 Persona Skills đã duyệt (8 Core + 8 Extended) + MANIFEST.json
├── .github/                   # CI lai (Python + Lab Infra + Hygiene), Copilot instructions, PR template
├── AGENTS.md                  # Hiến pháp dự án (INV-1..5, phân quyền đa agent, PO Sign-off Gate)
├── Makefile                   # Lối tắt lệnh dev/lint/test/invariants/compose
├── CHANGELOG.md               # Nhật ký thay đổi theo Keep a Changelog & SemVer
└── .pre-commit-config.yaml    # Hook lai Tầng 1 + Tầng 2 (Ruff, Gitleaks, Markdownlint, Yamllint, ShellCheck, Hadolint, INV-4/5)
```

### Lệnh kiểm tra nhanh

```bash
# Kiểm tra cấu hình Docker Compose Lab (không cần khởi chạy daemon)
docker compose -f infra/docker-compose.yml config -q

# Chạy các cổng kiểm tra chất lượng & bất biến (hoặc dùng `make` khi có GNU Make)
python infra/scripts/check_zero_vendor_branching.py backend/src/swm --format text
python infra/scripts/check_redaction.py . --exclude "tests/*" --exclude "Planning/docs/*" --exclude "admin-ui/package-lock.json" --format text
ruff check --config backend/pyproject.toml backend/src backend/alembic infra/scripts tests
mypy --config-file backend/pyproject.toml backend/src/swm backend/alembic infra/scripts tests
pytest -c backend/pyproject.toml tests/unit tests/contract tests/integration/test_portal_flow_fail_closed.py tests/integration/test_capability_truth_and_static_checks.py
yamllint -c .yamllint.yml .
```

> Trên Windows khi Docker Desktop chưa chạy, dùng `SKIP=hadolint-docker pre-commit run --all-files` (CI `infra-hygiene` chạy Hadolint đầy đủ trên Linux cho `backend/Dockerfile` và `infra/freeradius/Dockerfile`).

---

## 3. Kiến trúc mục tiêu & Lộ trình

- **Kiến trúc phần mềm (`ADR-011`, `ADR-012`, SDD §1.1–1.2):** **Modular Monolith** gồm `backend/` (`Python 3.12+`, `FastAPI`, `Pydantic v2`, `SQLAlchemy 2.0 async`, `Alembic`, Portal SSR `Jinja2 + HTMX`), `admin-ui/` (`TypeScript`, `Next.js`, `Tailwind CSS` — *khởi tạo từ CP2/CP3*), `infra/` (`Docker Compose`, `Nginx`, `FreeRADIUS 3.x`, scripts), `tests/` và `Planning/`.
- **Mô hình dữ liệu & Phạm vi (`ADR-006`, `ADR-010`):** Thống nhất **18 bảng Canonical Domain Model** (kích hoạt dần qua Alembic `m001..m003`); tập trung **WiFi Marketing Core** (Captive Portal Fail-Closed, Ad Delivery, Lead & Consent Capture, Analytics & KPI, e-Voucher cơ bản) kết hợp **Integration Hooks** (`source_channel`, Webhook, Export).
- **Lộ trình triển khai:**
  1. **CP1 (Hardware-First) — `Done & PO Signed-off (2026-12-24)`:** `VendorAdapter` Tier 1 + Capability Matrix, E2E thật trên `HPE Instant On AP22` (`3/3` OS `iOS`/`Android`/`Windows`), RADIUS Auth/Accounting (`UDP 1812/1813`), Fail-Closed, cô lập Guest, đối soát `UTC ±5s` & Golden Snapshot `S1..S4` (`pg_restore=Y`, `Golden = Y`).
  2. **CP2 (NMS `CP2-0` + Dual-Track) — `In Progress (9/18)`:** `CP2-0` NMS (`CP2-01..09`, `TC-CP2-11..13` PASS trên AP22 thật, `reconcile_logs.py` `3/3`, `max_drift 0.000s`) đã `Done`; chờ PO xác nhận mở nhịp `CP2-a` (Batch 4 `CP2-10..12`: `m003_cp2_lead_consent`, Fast-Spike HTML `SWM-DemoBasic`/`SWM-DemoAdvanced` & Lead/Consent Privacy), sau đó sang nhịp `2b` Config-Driven JSON Schema Engine (`portal_flow_config`), tách biệt `ACCESS_TERMS` và `MARKETING` Consent, mã hóa PII at-rest.
  3. **CP3 Lab (Connect Marketing):** 5 module live (`Ads`, `Traffic`, `New vs Returning` 2 tầng, `Lead CRM`, `Campaign & KPI`) + 3 module schema/API-ready (`Geo`, `Source Campaign`, `e-Voucher/Outbox`).
  4. **CP-ADV:** AI Smart Targeting, No-Code Page Builder, Multi-Vendor NMS Tier 2, HA/DR.

---

## 4. Vệ sinh bảo mật & Cổng dừng (PO Gate)

- **Vệ sinh bảo mật:** Tuyệt đối **không** commit `.env`, mật khẩu, API key, shared secret RADIUS, token, khóa mã hóa, dữ liệu PII hoặc IP/MAC/VLAN/hostname/Serial nội bộ thật. Mọi bằng chứng và thay đổi liên quan phải qua checklist Redaction tại [06-lab-test-matrix-and-acceptance.md](./Planning/06-lab-test-matrix-and-acceptance.md) (§5.2).
- **Cổng dừng (PO Gate):** **PO / Researcher** là reviewer duy nhất tại mọi cổng nghiệm thu Checkpoint, thay đổi ADR/phạm vi, `merge` vào `main`, gắn `tag` phát hành và `push`.
