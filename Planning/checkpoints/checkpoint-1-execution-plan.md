# Kế hoạch Triển khai Thực hiện Dự án — Checkpoint 1 (CP1)

| Thuộc tính | Giá trị |
| :--- | :--- |
| **Mã tài liệu** | `SWM-PLN-CP1-EXEC` |
| **Phiên bản** | `v1.0 — Completed & PO Signed-off (2026-12-24)` |
| **Ngày lập** | `2026-12-17` |
| **Nguồn baseline chuẩn** | [Planning/00-index.md](../00-index.md) và [00](../00-brainstorm.md) → [09](../09-risks-assumptions-and-open-items.md) (`Active Baseline v2.0`) |
| **Mốc đích** | **Checkpoint 1 (CP1)** — *Hardware-First & Multi-Vendor Foundation* (`B1` / `ADR-007`) |
| **Cổng dừng & Phê duyệt** | **PO / Researcher** — Reviewer duy nhất ([Planning/00-index.md](../00-index.md) §4.3, [06](../06-lab-test-matrix-and-acceptance.md) §6.1) |

> **Progress Summary:** `Tổng số task: 27` | `Done: 27` | `In Progress: 0` | `Todo: 0` | `Trạng thái: HOÀN TẤT CP1 — PO ĐÃ KÝ DUYỆT (2026-12-24, Golden = Y, đã mở khóa CP2; đã gắn tag v0.1.0-cp1 tại 3336d07 ngày 2026-12-30)`

> **Nguyên tắc vệ sinh bảo mật:** Tài liệu này chỉ sử dụng placeholder chuẩn (`<lab-ip>`, `<guest-vlan-id>`, `<portal-domain>`, `<ap22-mgmt-ip>`, `<core-uplink>`, `A8:BA:25:XX:XX:XX`, `09***123`). Tuyệt đối **không** ghi `.env`, mật khẩu, API key, shared secret RADIUS, token, khóa mã hóa, PII hay IP/MAC/VLAN/hostname/Serial nội bộ thật vào file này ([Planning/00-index.md](../00-index.md) §4.2, [06](../06-lab-test-matrix-and-acceptance.md) §5.2).

---

## 1. Tổng quan Phạm vi Checkpoint 1 (CP1)

Theo [00-brainstorm.md](../00-brainstorm.md) §6.1, [01-enterprise-architecture-and-roadmap.md](../01-enterprise-architecture-and-roadmap.md) §4.2 và [08-architecture-decision-records.md](../08-architecture-decision-records.md) (`ADR-007`), **Checkpoint 1** chứng minh nền tảng kết nối thật với phần cứng **HPE Networking Instant On AP22** (Firmware `3.4.2.0`), cô lập mạng an toàn và định hình khung trừu tượng đa hãng từ nền tảng sạch sau khi đã dọn sạch mã PoC v1.0.

### 1.1. Bốn tiêu chí `Definition of Done (DoD — CP1)`
1. **Kiến trúc Adapter sạch (`INV-3`, `INV-5`):** Lớp lõi có `0` câu lệnh rẽ nhánh `if vendor == ...`; mọi thao tác qua `VendorAdapter` Tier 1 + Capability Matrix; `hpe_instant_on` khai báo trung thực `Tier 2 = UNSUPPORTED`.
2. **Kiểm thử phần cứng thật `3/3` OS:** Trên **AP22 thật**, cả 3 thiết bị `iOS`, `Android` và `Windows` tự bật Captive Portal (`CNA`), đồng ý điều khoản và ra được Internet (`TC-CP1-01..03`).
3. **Fail-Closed & Cô lập Guest VLAN (`INV-1`, `INV-2`):** Từ chối, hết hạn token, replay token, tắt Portal/DB/FreeRADIUS đều giữ chặn Internet; Guest VLAN bị chặn hoàn toàn tới LAN nội bộ, IP quản trị AP22, SSH `22`, PostgreSQL `5432`, RADIUS `1812/1813` (`TC-CP1-04..09`).
4. **Đối soát Log `UTC ±5s` & Snapshot Rollback:** Đối chiếu khớp bản ghi phiên giữa `analytics_events` / `network_sessions` / `accounting_events` và log RADIUS / Cloud Portal trong sai số `UTC ±5s`; diễn tập khôi phục Snapshot Rollback `< 15 phút` và kiểm chứng lại Fail-Closed thành công (`TC-CP1-12`).

### 1.2. Năm Bất biến Kiến trúc (`INV-1..5`, [02](../02-system-architecture.md) §2)
- **INV-1 (Control/Data Plane Separation):** `GRANT_INITIATED` / `network_sessions = PENDING` chưa có Internet; chỉ chuyển `ACTIVE` khi có `RADIUS Accounting Start` hoặc xác nhận từ Data Plane.
- **INV-2 (Zero-Trust & Fail-Closed):** Không tin `tenant_id`, `location_id`, `grant_url` từ client; host cấp quyền phải thuộc `https` + `allowed_grant_hosts_json`; mọi lỗi đều chặn Internet.
- **INV-3 (Capability Truth):** Mọi thao tác thiết bị đi qua `SUPPORTED / UNSUPPORTED / UNKNOWN`; cấm giả lập thành công khi `UNSUPPORTED`/`UNKNOWN`.
- **INV-4 (Privacy-by-Design):** Không ghi PII thô hoặc MAC thô vào log hệ thống và `analytics_events`.
- **INV-5 (Vendor-Agnostic Core):** Lõi nghiệp vụ chứa `0` nhánh theo tên hãng.

---

## 2. Hạng mục mở Hạ tầng Lab (`A-LAB-01..06`) & Điểm cần PO Xác nhận

> Không tự suy đoán các giá trị hạ tầng hay chi tiết phần cứng chưa quan sát. Các mục dưới đây phải được PO (và Cố vấn Network khi liên quan đặc thù hạ tầng) chốt hoặc xác minh thực nghiệm đúng lúc.

### 2.1. Bảng hạng mục hạ tầng còn mở (`A-LAB-01..06`, [09](../09-risks-assumptions-and-open-items.md) §2)

| ID | Hạng mục | Nội dung cần chốt / làm rõ | Người chốt | Điểm chặn trong kế hoạch |
| :--- | :--- | :--- | :---: | :--- |
| **A-LAB-01** | `<guest-vlan-id>` | VLAN Guest tagged cho 2 SSID Lab — **PO duyệt `2026-12-23`: bỏ qua Tagged VLAN cho CP1 Lab, dùng AP-NAT + `Restricted` + UFW; dời Tagged VLAN sang trước `Test Small Size`** | PO | Đã `Deferred` cho CP1 Lab (`2026-12-23`); kiểm chứng cô lập tại `TC-CP1-08` |
| **A-LAB-02** | `<lab-ip>` | IP tĩnh của Lab VM (Bridged Adapter, tách Guest VLAN) | PO | `CP1-01` (chốt), `CP1-15` (cấu hình) |
| **A-LAB-03** | `<portal-domain>` | Domain DNS nội bộ Lab (`A` → `<lab-ip>`) cho Portal; ảnh hưởng CNA và chứng chỉ TLS | PO | `CP1-01` (chốt), `CP1-15` (cấu hình) |
| **A-LAB-04** | TLS | Chọn **Local Lab Root CA** (cài trên 3 OS test) hay Let's Encrypt DNS-01; kiểm tra tác động lên CNA trên iOS/Android/Windows | PO | `CP1-01` (chốt), `CP1-15` (cài cert) |
| **A-LAB-05** | Firewall ACL 2 lớp + `UDP 1812/1813` | Chỉ mở `TCP 443` từ Guest VLAN tới `<lab-ip>`; chặn LAN/SSH `22`/PG `5432`/IP quản trị; chỉ mở `1812/1813` giữa `<ap22-mgmt-ip>` ↔ `<lab-ip>` | PO + Cố vấn Network | `CP1-01` (chốt), `CP1-15` (áp ACL) |
| **A-LAB-06** | Hành vi & Log Cloud Portal | Định dạng + múi giờ log HPE Cloud Portal; hành vi Private Network Mode; xác nhận CoA/Disconnect (`UNKNOWN` tại [04](../04-hardware-abstraction-and-adapter-spec.md) §3.3) | PO + Cố vấn Network | `CP1-01` (thu thập đầu vào), `CP1-17`/`CP1-24` (xác minh thực nghiệm) |

### 2.2. Quy ước Đã chốt & Điểm cần Xác minh Thực nghiệm
1. **Quy ước đường dẫn thư mục gốc (Đã chốt theo ủy quyền của PO ngày `2026-12-17`):** Sử dụng cấu trúc đặt trực tiếp **`backend/`, `infra/`, `tests/`, `Planning/` ngang hàng tại root repo** (khớp với `Planning/` hiện tại, `.gitignore` sẵn có `infra/nginx/certs/...` và giữ package Python `backend/src/swm/` theo SDD [03](../03-system-design-document.md) §1.1, tránh dư một cấp thư mục `swm/` bên ngoài).
2. **Tham số chính xác của bước `HTML_FORM_POST` trên AP22 (`03` §2.3, `04` §3.3):** Tên trường form và định dạng credential một lần gửi tới `https://captive-2022.aio.cloudauth.net/cgi-bin/login` được giữ trung thực là **cần xác minh thực nghiệm** ở `CP1-17` trên AP22 Firmware `3.4.2.0` trước khi chạy loạt Gate `3/3` OS ở Nhóm 7. Nếu kết quả quan sát khác giả định ban đầu, cập nhật ngay `hpe_instant_on.py` và chạy lại `CP1-16` trước khi vào Nhóm 7.

---

## 3. Phân loại Hạng mục & Thứ tự Ưu tiên

Các task từ khởi tạo đến hết CP1 được chia làm **5 nhóm năng lực** và sắp xếp theo thứ tự ưu tiên từ nền tảng chặn luồng (`P0`) đến công cụ/tài liệu hỗ trợ (`P1`):

| Thứ tự | Mã nhóm | Tên nhóm năng lực | Vai trò & Lý do ưu tiên | Số task |
| :-: | :--- | :--- | :--- | :---: |
| 1 | **`INFRA`** | Hạ tầng Lab, Mạng, Edge & Snapshot | Chặn luồng đầu vào (`A-LAB-*`), Edge TLS `443`, Docker/ACL/VLAN, triển khai Lab VM & Snapshot `S1..S4` | 5 |
| 2 | **`CORE-DB`** | Khung Backend, Bảo mật lõi & Schema Canonical | Bộ khung Modular Monolith (`FastAPI`), cấu hình/redaction/crypto lõi & Alembic `m001_cp1_foundation` (10 bảng CP1) | 2 |
| 3 | **`ADAPTER`** | Trừu tượng Phần cứng & Capability Matrix | Hợp đồng `VendorAdapter` Tier 1/2, `AdapterRegistry`, `hpe_instant_on`, `mock`, Contract Tests & đồng bộ hồ sơ thực nghiệm | 3 |
| 4 | **`PORTAL-AAA`** | Portal Runtime, Modules lõi, FreeRADIUS & SSR UI | `nms`, `cms`, `analytics`, `delivery` state machine nguyên tử, `aaa` reconcile, `FreeRADIUS rlm_sql`, Portal SSR `≤ 150 KB` & FastAPI endpoints | 8 |
| 5 | **`QA-OPS`** | Kiểm thử, Đối soát `UTC ±5s`, Rollback Drill & Sign-off | Script tự động, Integration Tests, E2E AP22 `3/3` OS, Fail-Closed/VLAN probe, Drill `< 15 phút`, Redaction `06` §5.2 & Hồ sơ Gate PO | 9 |

---

## 4. Kế hoạch Thực thi theo 9 Nhóm Độc lập (9 Batch × 3 Task = 27 Task)

> **Quy tắc Batching cứng:** Trong mỗi nhóm gồm 3 task, các task sở hữu **phạm vi file, module và tài nguyên vật lý tách biệt 100%**, không phụ thuộc thứ tự thực thi nội bộ và có thể chạy song song cùng lúc. Chỉ chuyển sang **Nhóm `k+1`** khi các task chặn luồng của **Nhóm `k`** đã đạt `Done`.

---

### Nhóm 1 — Nền tảng Chặn luồng: Chốt Hạ tầng Lab, Khung Backend Core & Edge TLS/Snapshot
- **Đầu vào:** Repo sạch sau reset (`commit 823553b`), đã chốt cấu trúc root (`backend/`, `infra/`, `tests/`, `Planning/`).
- **Chứng minh độc lập:**
  - `CP1-01` chỉ chạm `infra/.env.example`, `infra/lab-profile.template.md`, [09](../09-risks-assumptions-and-open-items.md) và làm việc chốt `A-LAB-*` ngoài repo.
  - `CP1-02` chỉ tạo mới cây `backend/` (core/config) và `tests/unit/test_core_security_and_logging.py`.
  - `CP1-03` chỉ tạo mới `infra/nginx/`, `infra/scripts/gen_lab_ca.sh`, `infra/runbooks/snapshot-s1-s4-templates.md`.

| ID | Hạng mục | Ưu tiên | Nội dung & Đầu ra cụ thể | Phạm vi sở hữu (Độc lập) | Tiêu chí `Done` & Ánh xạ |
| :--- | :--- | :---: | :--- | :--- | :--- |
| **CP1-01** | `INFRA` | **P0** | Làm việc với PO (+ Cố vấn Network cho `A-LAB-01/05/06`) chốt 6 hạng mục `A-LAB-01..06` lưu giá trị thật **ngoài repo**; tạo `infra/.env.example` chỉ chứa tên biến & placeholder; cập nhật trạng thái `A-LAB-*` tại `09`. | `infra/.env.example`, `infra/lab-profile.template.md`, `Planning/09-risks-assumptions-and-open-items.md`, hồ sơ cấu hình Lab ngoài repo | Đủ 6/6 quyết định `A-LAB-*` được PO xác nhận; `infra/.env.example` không chứa secret/IP/VLAN thật. (`A-LAB-01..06`) |
| **CP1-02** | `CORE-DB` | **P0** | Khởi tạo dự án `backend/` (`Python 3.12+`, `FastAPI`, `Pydantic v2`, `SQLAlchemy 2.0 async`, `Alembic`, `pytest`, `ruff`, `mypy`); viết `config.py` (cấm secret mặc định ở non-dev) và `core/` (JSON logger UTC có `request_id`/`correlation_id` + filter redaction SĐT/email/MAC/token, `errors.py` theo SDD §5.4, `time.py` UTC, `security.py` token ≥128-bit/SHA-256/CSRF, `crypto.py` `HMAC-SHA256(tenant_salt, mac)`). | `backend/pyproject.toml`, `backend/Dockerfile`, `backend/src/swm/__init__.py`, `backend/src/swm/config.py`, `backend/src/swm/core/**`, `tests/unit/test_core_security_and_logging.py` | `pytest`, `ruff`, `mypy` pass cho `core/`; test chứng minh cấm default secret non-dev và redaction hoạt động. (`SDD §1, §5.4, §6`, `INV-4`) |
| **CP1-03** | `INFRA` | **P0** | Cấu hình Edge Nginx TLS `443` (`503` Fail-Closed khi backend down, rate-limit theo IP, gắn `X-Request-ID`/`X-Forwarded-For`, CSP chặt, không log PII/query nhạy cảm); viết `gen_lab_ca.sh` (placeholder `<portal-domain>`) và template Snapshot `S1..S4` + `Snapshot Register` theo `07` §1–2. | `infra/nginx/**`, `infra/scripts/gen_lab_ca.sh`, `infra/runbooks/snapshot-s1-s4-templates.md` | `nginx -t` hợp lệ trên config mẫu; script CA chạy dry/test ok; template `S1..S4` đủ checksum & metadata `07` §2.2. (`INV-2`, `NFR-08`, `07 §1–2`) |

---

### Nhóm 2 — Lõi Dữ liệu Canonical, Hợp đồng `VendorAdapter` & FreeRADIUS Fail-Closed
- **Đầu vào:** Nhóm 1 `Done`.
- **Chứng minh độc lập:**
  - `CP1-04` chỉ chạm `backend/alembic*`, `backend/src/swm/db/**`, `tests/integration/test_m001_migration.py`.
  - `CP1-05` chỉ chạm `backend/src/swm/adapters/{__init__,base,errors,registry}.py`, `tests/contract/**`.
  - `CP1-06` chỉ chạm `infra/freeradius/**`, `infra/docker-compose.yml`.

| ID | Hạng mục | Ưu tiên | Nội dung & Đầu ra cụ thể | Phạm vi sở hữu (Độc lập) | Tiêu chí `Done` & Ánh xạ |
| :--- | :--- | :---: | :--- | :--- | :--- |
| **CP1-04** | `CORE-DB` | **P0** | Hiện thực SQLAlchemy 2.0 async models & Alembic migration `m001_cp1_foundation` gồm 10 bảng CP1 (`05` §2.8: `tenants`, `locations`, `access_points`, `campaigns`, `campaign_revisions`, `portal_attempts`, `network_sessions`, `accounting_events`, `analytics_events`, `audit_logs`), đủ index (`05` §2.7), `CHECK` state transition, seed giả lập (1 Tenant, 1 Location, 1 AP22, 1 Default Campaign) và hàm `downgrade()`. | `backend/alembic.ini`, `backend/alembic/**`, `backend/src/swm/db/**`, `tests/integration/test_m001_migration.py` | Chạy pass `upgrade → downgrade → upgrade` trên PostgreSQL 16 test; seed đủ dữ liệu giả lập; không dùng tên bảng PoC cũ (`projects`/`deployment_sites`). (`ADR-010`, `05 §2`) |
| **CP1-05** | `ADAPTER` | **P0** | Định nghĩa `VendorAdapter` Protocol (6 hàm Tier 1 + 6 hàm Tier 2 mặc định raise `AdapterNotSupportedError`), Pydantic DTOs (`CapabilityState`, `GrantMethod`, `AdapterCapabilityMatrix`, `EntryContext`, `ValidatedGrantTarget`, `GrantAction`, `DeclineAction`, `ReconciliationKeys`), Error Taxonomy (`04` §2.1), `AdapterRegistry` (chặn `mock` ở non-dev) & bộ Contract Tests chung. | `backend/src/swm/adapters/{__init__,base,errors,registry}.py`, `tests/contract/{conftest,test_adapter_contract}.py` | Contract test suite sẵn sàng verify bất kỳ implementation nào; `AdapterRegistry` chặn `mock` khi `ENV != dev/ci`. (`ADR-003`, `INV-3`, `INV-5`, `04 §1–2`) |
| **CP1-06** | `PORTAL-AAA` | **P0** | Cấu hình `FreeRADIUS 3.x` + `rlm_sql` Fail-Closed theo `04` §3.5: chỉ `Access-Accept` khi `portal_attempts.status = 'GRANT_INITIATED'` trong cửa sổ `120 s`, trả `Session-Timeout = 900`, mặc định `Access-Reject` khi DB lỗi, `radpostauth` lưu `[REDACTED]`, ghi Accounting `Start/Interim-Update/Stop` vào DB/endpoint, `clients.conf.template` dùng `<ap22-mgmt-ip>`; hoàn thiện `infra/docker-compose.yml` (`postgres:16`, `backend`, `nginx`, `freeradius`, `TZ=Etc/UTC`, healthchecks). | `infra/freeradius/**`, `infra/docker-compose.yml` | `docker compose config` hợp lệ; `freeradius -XC` (check syntax) pass trong container build; xác nhận `TZ=Etc/UTC`. (`04 §3.5`, `TC-CP1-07`, `TC-CP1-09`) |

---

### Nhóm 3 — Adapters Cụ thể & Các Module Lõi Độc lập (`nms`, `cms`, `analytics`)
- **Đầu vào:** Nhóm 2 `Done`.
- **Chứng minh độc lập:**
  - `CP1-07` chỉ chạm `adapters/{hpe_instant_on,mock}.py` và contract test tương ứng.
  - `CP1-08` chỉ chạm `modules/nms/**`, `modules/cms/**` và unit test của chúng.
  - `CP1-09` chỉ chạm `modules/analytics/**` và unit test của chúng.

| ID | Hạng mục | Ưu tiên | Nội dung & Đầu ra cụ thể | Phạm vi sở hữu (Độc lập) | Tiêu chí `Done` & Ánh xạ |
| :--- | :--- | :---: | :--- | :--- | :--- |
| **CP1-07** | `ADAPTER` | **P0** | Hiện thực `HpeInstantOnAdapter` (`hpe_instant_on`): Tier 1 `SUPPORTED`, Tier 2 `UNSUPPORTED` (`discover`, `provision`, `readback`, `disconnect_session`, `apply_policy`), `fetch_telemetry = UNKNOWN`; parse 8 tham số `cmd/mac/network/ip/apmac/site/post/url`; validate host `https` + `allowed_grant_hosts_json` (mặc định `captive-2022.aio.cloudauth.net`); không log `client_mac` thô. Hiện thực `MockAdapter` (Dev/CI only). | `backend/src/swm/adapters/{hpe_instant_on,mock}.py`, `tests/contract/test_{hpe_instant_on,mock}_adapter.py` | Cả `hpe_instant_on` và `mock` pass 100% `test_adapter_contract`; `provision`/`disconnect_session` trên AP22 raise `AdapterNotSupportedError`. (`TC-CP1-10`, `04 §3–4`) |
| **CP1-08** | `PORTAL-AAA` | **P0** | Hiện thực module `nms` (`ApRegistry.get_by_binding()` resolve `tenant_id`, `location_id`, `ap_id`, `vendor_code`, `allowed_grant_hosts` hoàn toàn từ DB phía server, bỏ qua `tenant_id` từ client) & module `cms` (`CampaignResolver.resolve()` tất định theo SDD §4.3: `priority` → độ đặc hiệu target → `activated_at` → `campaign_id`, fallback Default Campaign, lỗi an toàn khi thiếu fallback). | `backend/src/swm/modules/nms/**`, `backend/src/swm/modules/cms/**`, `tests/unit/test_{nms_service,cms_resolver}.py` | Unit tests pass: spoof binding bị chặn, resolver tất định mọi nhánh fallback. (`INV-2`, `INV-5`, `SDD §1.2, §4.3`) |
| **CP1-09** | `PORTAL-AAA` | **P0** | Hiện thực module `analytics` (`EventIngest.record()` dedupe `(tenant_id, source, source_event_id)`, chặn/quarantine PII thô trong `payload`, snapshot `location_id`/`campaign_revision_id`/`ap_id`, UTC timestamp) & `AuditLogger` append-only đã mask (`detail` không chứa secret/PII). | `backend/src/swm/modules/analytics/**`, `tests/unit/test_analytics_ingest.py` | Unit tests pass: trùng `source_event_id` không nhân đôi bản ghi; payload chứa SĐT/email/MAC bị từ chối/quarantine. (`INV-4`, `05 §5.1`) |

---

### Nhóm 4 — Portal Runtime State Machine, AAA Reconcile & Giao diện Portal SSR
- **Đầu vào:** Nhóm 3 `Done`.
- **Chứng minh độc lập:**
  - `CP1-10` chỉ chạm `modules/delivery/**` và `test_delivery_state_machine.py` (gọi qua interface `nms`/`cms`/`analytics`/`adapters`).
  - `CP1-11` chỉ chạm `modules/aaa/**` và `test_aaa_reconcile.py`.
  - `CP1-12` chỉ chạm `templates/portal/**`, `static/portal/**` và `test_portal_templates.py`.

| ID | Hạng mục | Ưu tiên | Nội dung & Đầu ra cụ thể | Phạm vi sở hữu (Độc lập) | Tiêu chí `Done` & Ánh xạ |
| :--- | :--- | :---: | :--- | :--- | :--- |
| **CP1-10** | `PORTAL-AAA` | **P0** | Hiện thực module `delivery` (`PortalService.enter()`, `.decide()`, `.get_status()`): state machine `INIT→RENDERED→CONSENTED→GRANT_INITIATED` / `DECLINED` / `EXPIRED` / `ERROR`; cập nhật nguyên tử `UPDATE portal_attempts ... WHERE status='RENDERED' AND expires_at > now()`; tạo `network_sessions` ở trạng thái `PENDING` khi `GRANT_INITIATED`; **0** `if vendor ==`. | `backend/src/swm/modules/delivery/**`, `tests/unit/test_delivery_state_machine.py` | Unit tests pass: replay token cho `rowcount=0` Fail-Closed; hết TTL trả `EXPIRED`; `GRANT_INITIATED` không bao giờ tự gán `ACTIVE`. (`INV-1`, `INV-2`, `SDD §2.1–2.2`) |
| **CP1-11** | `PORTAL-AAA` | **P0** | Hiện thực module `aaa` (`AccountingIngest.handle()`): xử lý sự kiện `START/INTERIM/STOP`, dedupe `(tenant_id, source_event_id)`, đối soát qua `Acct-Session-Id`/`correlation_key`, chỉ chuyển `network_sessions` `PENDING→ACTIVE` khi có `START` (`INV-1`), tách `lifecycle_state` vs `observation_state` (`FRESH/STALE/UNKNOWN`), phát `SESSION_ACTIVE`/`SESSION_ENDED` tới `analytics`. | `backend/src/swm/modules/aaa/**`, `tests/unit/test_aaa_reconcile.py` | Unit tests pass: `Access-Accept` hoặc thiếu `START` giữ nguyên `PENDING`; `STOP` chuyển `ENDED`; mất cập nhật chuyển `observation_state=STALE/UNKNOWN`. (`INV-1`, `TC-CP1-07`, `05 §2.4`) |
| **CP1-12** | `PORTAL-AAA` | **P1** | Xây dựng giao diện Portal SSR CP1 (`Jinja2` + CSS nội bộ tối giản, tải đầu `≤ 150 KB`, 0 inline script, Jinja2 autoescape): `base.html`, `cp1_entry.html` (hiển thị thông điệp chào + nút Đồng ý / Từ chối + hidden CSRF/token + fallback mở trình duyệt), `cp1_grant_post.html` (form `HTML_FORM_POST` tới `target.url` có nút bấm thủ công dự phòng cho CNA chặn auto-submit), `cp1_declined.html`, `cp1_error.html`. | `backend/src/swm/templates/portal/**`, `backend/src/swm/static/portal/**`, `tests/unit/test_portal_templates.py` | Tổng kích thước response HTML + CSS `≤ 150 KB`; `0` `<script>` inline; CSP header tương thích; render sạch không lỗi escape. (`ADR-012`, `NFR-10`, `SDD §6`) |

---

### Nhóm 5 — Ghép nối FastAPI, Bộ Script Kiểm định Tự động & Cấu hình Hạ tầng Lab Thực tế
- **Đầu vào:** Nhóm 4 `Done`.
- **Chứng minh độc lập:**
  - `CP1-13` chỉ chạm `backend/src/swm/main.py` và `backend/src/swm/api/**`.
  - `CP1-14` chỉ tạo mới 4 script trong `infra/scripts/`.
  - `CP1-15` thao tác trực tiếp trên hạ tầng mạng/VM/AP22 thật theo `CP1-01` và viết `infra/runbooks/ap22-lab-setup-runbook.md`.

| ID | Hạng mục | Ưu tiên | Nội dung & Đầu ra cụ thể | Phạm vi sở hữu (Độc lập) | Tiêu chí `Done` & Ánh xạ |
| :--- | :--- | :---: | :--- | :--- | :--- |
| **CP1-13** | `PORTAL-AAA` | **P0** | Ghép nối `main.py` (lifespan DB pool, đăng ký Adapter theo `ENV`, middleware `X-Request-ID`/CSP/rate-limit, global error handler theo mã lỗi SDD §5.4) và routers: `api/portal.py` (`GET /portal`, `POST /portal/decision`, `POST /portal/event`, `GET /portal/status/{attempt_id}`), `api/health.py` (`/healthz`, `/readyz` không lộ chi tiết nội bộ), `api/internal_aaa.py` (ingest nội bộ Docker cho `FreeRADIUS`). | `backend/src/swm/main.py`, `backend/src/swm/api/**` | App FastAPI khởi động sạch; OpenAPI schema đầy đủ endpoint CP1; lỗi trả JSON chuẩn `{"error": {"code", "message", "correlation_id"}}`. (`SDD §5.1, §5.4`) |
| **CP1-14** | `QA-OPS` | **P1** | Viết 4 script tự động: `verify_portal_url.sh` (kiểm tra TLS, CSP, `/healthz`, `/readyz`, 503 Fail-Closed), `reconcile_logs.py` (đối chiếu `analytics_events`/`network_sessions`/`accounting_events` ↔ RADIUS/Cloud Portal trong ngưỡng `UTC ±5s`), `check_zero_vendor_branching.py` (quét AST/regex phát hiện `if vendor` ngoài `adapters/`), `check_redaction.py` (quét mẫu IP nội bộ, MAC chưa che, SĐT, secret, token theo `06` §5.2). | `infra/scripts/verify_portal_url.sh`, `infra/scripts/reconcile_logs.py`, `infra/scripts/check_zero_vendor_branching.py`, `infra/scripts/check_redaction.py` | Cả 4 script chạy độc lập có exit code chuẩn (`0` pass / `1` fail); `check_zero_vendor_branching.py` trả `0` trên `backend/src/swm/`. (`TC-CP1-11`, `TC-CP1-12a`, `06 §5.2`) |
| **CP1-15** | `INFRA` | **P0** | Thiết lập hạ tầng Lab thật theo thông số `CP1-01`: cấu hình Lab VM (`NTP Etc/UTC`, DNS nội bộ `<portal-domain> → <lab-ip>`), chạy `gen_lab_ca.sh` và cài **Local Lab Root CA** lên 3 thiết bị test (`iOS`, `Android`, `Windows`), cấu hình Switch Tagged Guest VLAN `<guest-vlan-id>` + Firewall/UFW ACL 2 lớp (`02` §5.1), cấu hình AP22 trên HPE Cloud Portal (`External Portal`, 2 SSID Lab, Allowed Domains tối thiểu, External RADIUS, **tắt Fail-Open/Bypass**) và ghi lại `infra/runbooks/ap22-lab-setup-runbook.md` (chỉ placeholder). | Hạ tầng mạng Lab + AP22 + 3 thiết bị test + `infra/runbooks/ap22-lab-setup-runbook.md` | 3 thiết bị kết nối SSID Lab nhận đúng IP Guest VLAN và tin cậy chứng chỉ `<portal-domain>`; `timedatectl` trên Lab VM là `Etc/UTC`. (`A-LAB-01..05`, `06 §1`) |

---

### Nhóm 6 — Integration Tests Pre-Gate, Deploy Lab VM + Xác minh `HTML_FORM_POST` & Runbook Rollback/Probe
- **Đầu vào:** Nhóm 5 `Done`.
- **Chứng minh độc lập:**
  - `CP1-16` chạy hoàn toàn trên môi trường Dev/CI test local (Docker/PG test riêng, không chạm Lab VM hay AP22).
  - `CP1-17` thao tác duy nhất trên Lab VM & AP22 thật để deploy stack và xác minh thực nghiệm `HTML_FORM_POST`.
  - `CP1-18` chỉ tạo tài liệu & script probe trong `infra/runbooks/` và `infra/scripts/`.

| ID | Hạng mục | Ưu tiên | Nội dung & Đầu ra cụ thể | Phạm vi sở hữu (Độc lập) | Tiêu chí `Done` & Ánh xạ |
| :--- | :--- | :---: | :--- | :--- | :--- |
| **CP1-16** | `QA-OPS` | **P0** | Viết và chạy Integration Tests nội bộ cho toàn bộ luồng CP1: `DECLINED` (`TC-CP1-04`), `EXPIRED 403` (`TC-CP1-05`), Replay `rowcount=0` (`TC-CP1-06`), Open Redirect `403`, DB/Adapter lỗi `503`, gọi Tier 2 trên AP22 raise `AdapterNotSupportedError` (`TC-CP1-10`), chạy `check_zero_vendor_branching.py = 0` (`TC-CP1-11`), kiểm chứng `mock` bị từ chối khởi động khi `ENV != dev/ci`. | `tests/integration/test_portal_flow_fail_closed.py`, `tests/integration/test_capability_truth_and_static_checks.py` | 100% `pytest` + `ruff` + `mypy` + static check pass xanh trên Dev/CI. (`TC-CP1-04..06`, `TC-CP1-10`, `TC-CP1-11`) |
| **CP1-17** | `INFRA` | **P0** | Triển khai `infra/docker-compose.yml` lên Lab VM với `.env` local (ngoài repo); chạy `alembic upgrade head` + seed CP1; kiểm `verify_portal_url.sh`, `NTP Etc/UTC`, cổng `UDP 1812/1813`; **xác minh thực nghiệm tham số `HTML_FORM_POST` với AP22 Cloud Auth** (`03` §2.3, `04` §3.3 — cập nhật `hpe_instant_on.py` & chạy lại `CP1-16` nếu tên trường/credential thực tế cần điều chỉnh); chụp Pre-Test Snapshot `S1..S4` ngoài repo; viết `lab-vm-deploy-and-ops.md`. | Lab VM + AP22 + `infra/runbooks/lab-vm-deploy-and-ops.md` + Pre-Test Snapshot `S1..S4` ngoài repo | Stack chạy khỏe trên Lab VM (`healthz`/`readyz` 200); xác minh xong gói `HTML_FORM_POST` thật tới `captive-2022.aio.cloudauth.net`; Snapshot `S1..S4` đã lưu checksum. (`03 §2.3`, `04 §3.3`, `07 §2`) |
| **CP1-18** | `QA-OPS` | **P1** | Soạn Runbook Rollback khẩn cấp `< 15 phút` theo `07` §3–4 (khôi phục S1/S2/S3/S4, quy trình xác minh Fail-Closed 5 bước, 3 kịch bản diễn tập `RB-01..03`, bảng xử lý sự cố Fail-Closed) và viết script `probe_guest_isolation.sh` kiểm tra chặn mạng nội bộ, `<ap22-mgmt-ip>`, SSH `22`, PG `5432`, RADIUS `1812/1813`, chỉ thông `TCP 443` tới `<lab-ip>`. | `infra/runbooks/emergency-rollback-runbook.md`, `infra/scripts/probe_guest_isolation.sh` | Runbook đầy đủ checklist 5 bước `07` §3.4 & `RB-01..03`; script `probe_guest_isolation.sh` sẵn sàng chạy từ client Guest. (`07 §3–4`, `TC-CP1-08`) |

---

### Nhóm 7 — Kiểm thử Phần cứng thật AP22 `3/3` OS ở trạng thái Steady-State
- **Đầu vào:** Nhóm 6 `Done` (Lab VM và AP22 đã ổn định, không thay đổi cấu hình).
- **Chứng minh độc lập:**
  - Trong toàn bộ Nhóm 7, **nghiêm cấm** restart container, đổi cấu hình AP22 hoặc tác động vào firewall/DB.
  - 3 task sử dụng **3 thiết bị vật lý riêng biệt** (`iOS`, `Android`, `Windows`) và ghi bằng chứng vào **3 thư mục riêng ngoài repo** (`evidence/cp1/...`).
  - Mỗi lượt test tạo `attempt_id` / `correlation_id` riêng biệt, không xung đột trạng thái DB.

| ID | Hạng mục | Ưu tiên | Nội dung & Đầu ra cụ thể | Phạm vi sở hữu (Độc lập) | Tiêu chí `Done` & Ánh xạ |
| :--- | :--- | :---: | :--- | :--- | :--- |
| **CP1-19** | `QA-OPS` | **P0** | Chạy E2E phần cứng thật trên **iOS** qua AP22 (`TC-CP1-01`): kết nối SSID → CNA tự bật → đồng ý → truy cập Internet. Kết hợp trích xuất & kiểm chứng toàn chuỗi RADIUS (`Access-Request`/`Access-Accept`, `Session-Timeout=900`, `Accounting Start/Interim-Update/Stop`, `Acct-Session-Id`, `network_sessions` chuyển `PENDING → ACTIVE` **chỉ sau** `Start` — `TC-CP1-07`). | Thiết bị **iOS** thật + `evidence/cp1/tc-cp1-01-07-ios/` (ngoài repo) | Pass `TC-CP1-01` & `TC-CP1-07`; ghi đủ `model`, `OS version`, chế độ Private MAC, `correlation_id`, `timestamp_utc`. (`ADR-007`, `INV-1`, `TC-CP1-01`, `TC-CP1-07`) |
| **CP1-20** | `QA-OPS` | **P0** | Chạy E2E phần cứng thật trên **Android** qua AP22 (`TC-CP1-02`) và 3 kịch bản Fail-Closed trên phần cứng thật: Từ chối (`TC-CP1-04` → `DECLINED`, không Internet), Chờ quá TTL (`TC-CP1-05` → `EXPIRED 403`, không Internet), Replay token (`TC-CP1-06` → lần 2 bị từ chối `rowcount=0`, không tạo session thứ hai). | Thiết bị **Android** thật + `evidence/cp1/tc-cp1-02-04-06-android/` (ngoài repo) | Pass 4/4 ca `TC-CP1-02`, `-04`, `-05`, `-06`; lưu ảnh CNA + trích xuất DB/log UTC. (`TC-CP1-02`, `TC-CP1-04..06`) |
| **CP1-21** | `QA-OPS` | **P0** | Chạy E2E phần cứng thật trên **Windows** qua AP22 (`TC-CP1-03`: kiểm tra Windows CNA tự bật và ra Internet) và thực thi `probe_guest_isolation.sh` từ Windows trên Guest VLAN (`TC-CP1-08`) kiểm tra chặn mạng LAN nội bộ, `<ap22-mgmt-ip>`, SSH `22`, PostgreSQL `5432`, RADIUS `1812/1813`; chỉ mở `TCP 443` tới `<lab-ip>`. | Thiết bị **Windows** thật + `evidence/cp1/tc-cp1-03-08-windows/` (ngoài repo) | Pass `TC-CP1-03` & `TC-CP1-08`; mọi đích nội bộ đều bị chặn 100%; lưu log probe. (`TC-CP1-03`, `TC-CP1-08`, `02 §5.1`) |

---

### Nhóm 8 — Kiểm thử Phá hủy Fail-Closed & Rollback Drill, Đối soát Log & Đồng bộ Hồ sơ Thực nghiệm
- **Đầu vào:** Nhóm 7 `Done` (đã xuất snapshot log từ Nhóm 7 trước khi chạy test phá hủy).
- **Chứng minh độc lập:**
  - `CP1-22` độc quyền thao tác bật/tắt dịch vụ trên Lab VM và AP22 để test phá hủy & drill rollback.
  - `CP1-23` chạy hoàn toàn offline trên máy trạm phân tích bản xuất log từ Nhóm 7 (read-only) + kết quả static check.
  - `CP1-24` chỉ cập nhật phần tài liệu thực nghiệm `04` §3 và `09` trong `Planning/`.

| ID | Hạng mục | Ưu tiên | Nội dung & Đầu ra cụ thể | Phạm vi sở hữu (Độc lập) | Tiêu chí `Done` & Ánh xạ |
| :--- | :--- | :---: | :--- | :--- | :--- |
| **CP1-22** | `QA-OPS` | **P0** | Kiểm thử Fail-Closed khi dịch vụ lỗi (`TC-CP1-09`): dừng lần lượt Portal Backend / PostgreSQL / FreeRADIUS, xác minh không mở Internet & Nginx trả `503`. Thực hiện đủ **3 kịch bản Rollback Drill** (`07` §3.5): `RB-01` (sai cấu hình RADIUS trên AP22), `RB-02` (migration giả lập lỗi), `RB-03` (container Portal lỗi), đo RTO `< 15 phút` và chạy đủ 5 bước xác minh Fail-Closed `07` §3.4 (`TC-CP1-12b`). | Lab VM + AP22 + `evidence/cp1/tc-cp1-09-12b-failclosed-rollback.md` (ngoài repo) | Pass `TC-CP1-09` & `TC-CP1-12b`; RTO cả 3 drill `< 15 phút`; 5/5 bước xác minh Fail-Closed sau khôi phục đạt. (`TC-CP1-09`, `TC-CP1-12b`, `07 §3.4–3.5`) |
| **CP1-23** | `QA-OPS` | **P0** | Chạy offline `reconcile_logs.py` đối chiếu bản log đã thu ở Nhóm 7 (`analytics_events` / `network_sessions` / `accounting_events` ↔ FreeRADIUS / HPE Cloud Portal) kiểm chứng sai số `UTC ±5s` và khớp khóa `correlation_key` / `client_mac_hash` / `ap_mac_hash` / `Acct-Session-Id` (`TC-CP1-12a`); tổng hợp bằng chứng `TC-CP1-10` & `TC-CP1-11`. | Máy trạm offline (bản log xuất từ Nhóm 7) + `evidence/cp1/tc-cp1-10-11-12a-reconcile-static.md` (ngoài repo) | Sai lệch đồng hồ ≤ `5 s`, khớp 100% khóa đối soát các phiên Nhóm 7; đính kèm output `TC-CP1-10` & `TC-CP1-11`. (`TC-CP1-10..12a`, `06 §5.1`) |
| **CP1-24** | `ADAPTER` | **P1** | Đồng bộ kết quả thực nghiệm AP22 vào [04-hardware-abstraction-and-adapter-spec.md](../04-hardware-abstraction-and-adapter-spec.md) §3 (chi tiết tham số `HTML_FORM_POST` đã quan sát, trạng thái năng lực đã xác minh) và cập nhật sổ rủi ro/giả định `R-01..10`, `A-LAB-01..06` trong [09-risks-assumptions-and-open-items.md](../09-risks-assumptions-and-open-items.md) (chỉ dùng placeholder). | `Planning/04-hardware-abstraction-and-adapter-spec.md`, `Planning/09-risks-assumptions-and-open-items.md` | Không còn mục `HTML_FORM_POST` mơ hồ; `A-LAB-06` cập nhật rõ trạng thái; không lọt giá trị thật. (`04 §3`, `09 §1–2`) |

---

### Nhóm 9 — Đóng gói Nghiệm thu CP1 trước Cổng dừng PO
- **Đầu vào:** Nhóm 8 `Done` (tất cả `TC-CP1-01..12` đều pass).
- **Chứng minh độc lập:**
  - `CP1-25` quét read-only toàn repo & xử lý ảnh/log sang `evidence/cp1/redacted/` (ngoài repo).
  - `CP1-26` chụp Snapshot Pre-Sign-off trên Lab VM/Hypervisor & diễn tập `pg_restore` vào DB tạm.
  - `CP1-27` soạn hồ sơ nghiệm thu `Planning/checkpoints/cp1-acceptance-packet.md` (không sửa `Planning/06`, để PO ký duyệt).

| ID | Hạng mục | Ưu tiên | Nội dung & Đầu ra cụ thể | Phạm vi sở hữu (Độc lập) | Tiêu chí `Done` & Ánh xạ |
| :--- | :--- | :---: | :--- | :--- | :--- |
| **CP1-25** | `QA-OPS` | **P0** | Thực thi đầy đủ **7 bước Checklist Redaction** (`06` §5.2) trên toàn bộ repo Git (`check_redaction.py`) và toàn bộ bằng chứng trong `evidence/cp1/` (che 3 byte cuối MAC, thay IP/host bằng placeholder, xóa token/secret/cookie, che tên tổ chức trên ảnh Cloud Portal); xuất `evidence/cp1/redaction-audit-report.md` (ngoài repo). | Read-only repo scan + `evidence/cp1/redacted/` & `evidence/cp1/redaction-audit-report.md` (ngoài repo) | `check_redaction.py` trả `0` cảnh báo trên repo và thư mục bằng chứng đã che; hoàn tất 7/7 bước `06` §5.2. (`06 §5.2`, `Planning/00-index.md §4.2`) |
| **CP1-26** | `INFRA` | **P0** | Tạo bộ Snapshot trạng thái sạch sau nghiệm thu kỹ thuật (`S1..S4`) theo quy ước `swm-<asset>-cp1-<YYYYMMDD>-<HHMM>Z-01` (`07` §2.2), tính `SHA-256`, **diễn tập `pg_restore` S4 vào DB tạm thành công** (`07` §2.3 bước 4) và ghi vào `Snapshot Register` ngoài repo để sẵn sàng gắn nhãn **Golden Snapshot CP1** sau khi PO ký. | Lab VM/Hypervisor + kho backup mã hóa ngoài repo + `Snapshot Register` ngoài repo | Đủ 4 asset `S1..S4` kèm `SHA-256`, commit Git, `alembic current`; `pg_restore` thử nghiệm thành công (`Y`). (`07 §2`) |
| **CP1-27** | `QA-OPS` | **P0** | Soạn Hồ sơ Nghiệm thu CP1 trình PO: ánh xạ đủ `TC-CP1-01..12` với 5 hạng mục Sign-off tại [06](../06-lab-test-matrix-and-acceptance.md) §6.1, xác nhận 5 bất biến `INV-1..5`, liệt kê các mục mở chuyển tiếp CP2 (nếu có) và tham chiếu đường dẫn bằng chứng đã redaction. **Dừng chờ PO duyệt** (không tự đánh dấu ký thay PO trong `06`). | `Planning/checkpoints/cp1-acceptance-packet.md` | Hồ sơ đầy đủ, chính xác theo bằng chứng thực tế; đạt điều kiện vào Cổng dừng PO. (`06 §6.1`, `Planning/00-index.md §4.3`) |

---

## 5. Cổng Dừng Bắt Buộc — PO Sign-off Gate (Checkpoint 1) & Bảo mật/Redaction

Theo [Planning/00-index.md](../00-index.md) §4.3, [01](../01-enterprise-architecture-and-roadmap.md) §6 và [06](../06-lab-test-matrix-and-acceptance.md) §6.1:
- **PO / Researcher là Reviewer duy nhất.** Sau khi **Nhóm 9** hoàn tất, toàn bộ hoạt động triển khai **BẮT BUỘC DỪNG**. Không tự động bắt đầu CP2, không tự `merge` vào `main`, không gắn `tag` phát hành khi chưa có xác nhận trực tiếp của PO.

### 5.1. Checklist Cổng Nghiệm thu CP1 (Đối chiếu `06` §6.1)

| Hạng mục DoD (`06` §6.1) | Test / Task kiểm chứng | Điều kiện qua cổng | Trạng thái PO |
| :--- | :--- | :--- | :---: |
| Adapter sạch, `0` vendor branching, Tier 2 `UNSUPPORTED` trung thực | `TC-CP1-10`, `TC-CP1-11` (`CP1-16`, `CP1-23`) | `0` nhánh hãng ngoài `adapters/`; `AdapterNotSupportedError` chuẩn | ☑ PASS (PO ký `2026-12-24`) |
| `3/3` OS trên AP22 thật | `TC-CP1-01..03` (`CP1-19..21`) | iOS, Android, Windows đều tự bật CNA, đồng ý và vào Internet | ☑ PASS (PO ký `2026-12-24`) |
| Fail-Closed + cô lập Guest VLAN | `TC-CP1-04..06`, `-08`, `-09` (`CP1-20..22`) | 100% ca lỗi/từ chối/hết hạn/replay/down đều chặn; probe Guest bị chặn | ☑ PASS (PO ký `2026-12-24`) |
| RADIUS Auth/Acct; Control/Data separation | `TC-CP1-07` (`CP1-19`) | `PENDING→ACTIVE` chỉ sau `Accounting Start`; `Session-Timeout=900` | ☑ PASS (PO ký `2026-12-24`) |
| Log `UTC ±5s` + Snapshot Rollback | `TC-CP1-12` (`CP1-22`, `CP1-23`, `CP1-26`) | Đối soát `≤ 5s`; 3 drill `< 15 phút` + 5 bước Fail-Closed; `pg_restore` OK | ☑ PASS (PO ký `2026-12-24`) |
| Vệ sinh bảo mật & Redaction 7/7 | `06` §5.2 (`CP1-25`) | Không `.env`, secret, PII, IP/MAC/VLAN thật trong repo & bằng chứng | ☑ PASS (PO ký `2026-12-24`) |

### 5.2. Hành động chỉ được thực hiện SAU KHI PO ký duyệt
1. ☑ Ghi nhận kết quả và ký duyệt chính thức vào bảng §6.1 của [06-lab-test-matrix-and-acceptance.md](../06-lab-test-matrix-and-acceptance.md) (`2026-12-24`).
2. ☑ Thực hiện `merge` nhánh phát triển CP1 vào `main` (`2026-12-24`) và gắn tag **`v0.1.0-cp1`** tại `3336d07` ngày `2026-12-30` sau gói post-CP1 hygiene & chuẩn hóa cấu trúc (PR #19).
3. ☑ Gắn nhãn **Golden Snapshot CP1** (`Golden = Y`) cho bộ snapshot `S1..S4` đã tạo tại `CP1-26` ([07](../07-snapshot-rollback-and-recovery-strategy.md) §2.1).
4. ☐ Mở khóa lập kế hoạch / triển khai **Checkpoint 2 (Nhịp 2a → 2b)**.

---

## 6. Bảng Theo dõi Trạng thái Tổng hợp (Tracking Checklist)

> Quy ước trạng thái: `Todo` | `In Progress` | `Done` (chỉ chuyển sang `Done` khi đạt đủ tiêu chí hoàn tất và đã ghi bằng chứng bên dưới).

| ID | Tên task | Hạng mục | Ưu tiên | Nhóm độc lập | Trạng thái | Ngày cập nhật | Ghi chú / Bằng chứng |
| :--- | :--- | :--- | :-: | :-: | :-: | :-: | :--- |
| **CP1-01** | Chốt `A-LAB-01..06` & tạo `infra/.env.example` | `INFRA` | P0 | Nhóm 1 | `Done` | `2026-12-24` | Hoàn tất toàn bộ `A-LAB-01..06`: `A-LAB-01` (`Closed — Deferred`), `A-LAB-02..05` (`Closed`: CA `3/3` OS, DHCP Reservation `<ap22-mgmt-ip>`, Cloud Portal Lớp 1 + UFW Lớp 2 + `DOCKER-USER`, đã xử lý xung đột IP sang `<lab-ip>` mới), `A-LAB-06` (`Closed`: xác minh thực nghiệm 8 tham số redirect, `HTML_FORM_POST` tới `captive-2022.aio.cloudauth.net/cgi-bin/login`, bắt buộc `Message-Authenticator` trên FreeRADIUS `post-auth`) |
| **CP1-02** | Khung Backend (`FastAPI`), `config.py` & `core/` (log UTC, redaction, crypto) | `CORE-DB` | P0 | Nhóm 1 | `Done` | `2026-12-17` | Commit `b7341ee`: `pytest` 15/15 passed; `ruff check` (`backend/` & root) & `ruff format --check` pass (9 files); `mypy --strict` 0 issues (9 files, `.venv`); `.env.example` ↔ `Settings.from_env` khớp |
| **CP1-03** | Nginx Edge TLS 443 (`503` Fail-Closed), `gen_lab_ca.sh` & mẫu Snapshot `S1..S4` | `INFRA` | P0 | Nhóm 1 | `Done` | `2026-12-17` | Commit `b7341ee`: hoàn thiện `infra/nginx/**` (sửa `/503-fail-closed.html`), `gen_lab_ca.sh` (`bash -n` & `--dry-run` pass, LF sạch), `snapshot-s1-s4-templates.md`; `nginx -t` pass trên `nginx:1.27-alpine` (Lab VM Ubuntu) |
| **CP1-04** | SQLAlchemy ORM + Alembic `m001_cp1_foundation` (10 bảng CP1 + seed) | `CORE-DB` | P0 | Nhóm 2 | `Done` | `2026-12-17` | Commits `545bd91`/`08d1256`: `swm/db/**`, `alembic/**` (`m001_cp1_foundation`: 10 bảng, `7` triggers, FK composite cô lập tenant đa bảng, `swm_radius_reader` least-privilege); `ruff check` & `ruff format --check` pass; `mypy --strict` 0 issues; `alembic upgrade/downgrade --sql` exit 0; **Lab VM Ubuntu PostgreSQL 16 live:** `pytest` **20/20 passed (0 skipped)** (`upgrade → downgrade → upgrade`, seed idempotent, state-machine/immutability triggers, cross-tenant composite FKs, `swm_radius_reader` `permission denied` trên `audit_logs`/`analytics_events`) |
| **CP1-05** | Contract `VendorAdapter` Tier 1/2, Capability Matrix, Registry & Contract Tests | `ADAPTER` | P0 | Nhóm 2 | `Done` | `2026-12-17` | Commit `545bd91`: `adapters/{__init__,base,errors,registry}.py` + `tests/contract/`: `pytest` 70 passed (55 contract + 15 unit); `ruff check` & `ruff format --check` pass; `mypy --strict` 0 issues; `GrantAction.fields` `repr=False`, `_RAW_MAC_RE` chặn cả Cisco dot/12-hex, fixture RFC 5737, registry chặn `mock` khi `ENV != dev/ci` (`ADR-003`, `INV-3`, `INV-5`) |
| **CP1-06** | Cấu hình `FreeRADIUS 3.x` (`rlm_sql` Fail-Closed) & `docker-compose.yml` | `PORTAL-AAA` | P0 | Nhóm 2 | `Done` | `2026-12-17` | Commits `545bd91`/`08d1256`: `infra/freeradius/**` (12 tệp) & `infra/docker-compose.yml` (13/13 tệp LF sạch, `swm_radius_reader` least-privilege, `RADIUS_REQUIRE_MESSAGE_AUTHENTICATOR=yes`, `pg_input_is_valid(..., 'uuid')`, `validate_client_ip`, runtime `-C`); **Lab VM Ubuntu xác minh pass:** `bash -n OK` (3/3 script), `docker compose config` OK, `docker compose build freeradius` + `freeradius -XC` (`FreeRADIUS 3.2.1`, `Configuration appears to be OK`), và `date +%Z` = `UTC` |
| **CP1-07** | Adapter `hpe_instant_on` (Tier 2 `UNSUPPORTED`) & `mock` (Dev/CI only) | `ADAPTER` | P0 | Nhóm 3 | `Done` | `2026-12-17` | Commit `556842f` (nhánh `feat/cp1-group-3`): hoàn thiện `hpe_instant_on.py` & `mock.py` (đã audit-harden: bỏ qua UUID khi quét MAC thô, tách `SWM_MAC_HASH_KEY_VERSION` khỏi `SWM_PII_KEY_VERSION`); Tier 2 trên AP22 raise `AdapterNotSupportedError`; tổng `tests/unit` + `tests/contract` **249/249 passed**, `ruff check/format` (46 files) & `mypy --strict` (45 files) 0 issues (`TC-CP1-10`, `INV-2..5`) |
| **CP1-08** | Module `nms` (`ApRegistry`) & `cms` (`CampaignResolver` tất định + fallback) | `PORTAL-AAA` | P0 | Nhóm 3 | `Done` | `2026-12-17` | Commit `556842f` (nhánh `feat/cp1-group-3`): hoàn thiện `swm/modules/__init__.py`, `swm/modules/nms/**` (`ApRegistry`, FQDN/no-IP allowlist khớp trigger DB, CTE `WITH RECURSIVE` 1 query, bỏ qua ancestor query cho root location) & `swm/modules/cms/**` (`CampaignResolver` cô lập ứng viên thường lỗi cấu hình, bắt buộc `doc_version_ref` & `MARKETING.required=False`, per-call `allowed_redirect_hosts`, `tzdata` dependency); tổng `tests/unit` + `tests/contract` **249/249 passed**, `ruff` & `mypy --strict` 0 issues (`INV-2`, `INV-5`, `SDD §1.2, §4.3`) |
| **CP1-09** | Module `analytics` (`EventIngest` dedupe, chống PII) & `AuditLogger` | `PORTAL-AAA` | P0 | Nhóm 3 | `Done` | `2026-12-17` | Commit `556842f` (nhánh `feat/cp1-group-3`): hoàn thiện `swm/modules/analytics/**` (`EventIngest` dedupe `(tenant_id, source, source_event_id)` + `ON CONFLICT DO NOTHING` + giữ `quarantine_reasons` khi dedupe, PII/secret guard chuẩn hóa SĐT VN/quốc tế & mọi `*_ip`, chuẩn hóa `SQLAlchemyError` → `FailClosedError`; `AuditLogger` mask chặt email/phone bẩn & strip `correlation_id`); tổng `tests/unit` + `tests/contract` **249/249 passed** (`263 passed, 6 skipped` full suite), `ruff` & `mypy --strict` 0 issues (`INV-4`, `INV-5`, `05 §5.1`) |
| **CP1-10** | Module `delivery` (`PortalService` + state machine nguyên tử, chống replay) | `PORTAL-AAA` | P0 | Nhóm 4 | `Done` | `2026-12-17` | Commit `05a70d7` (nhánh `feat/cp1-group-4`): hoàn thiện & audit-harden `swm/modules/delivery/**` (khớp khóa `correlation_key`, `PortalDecisionInput` chuẩn hóa chữ hoa/thường, xử lý `EXPIRED` an toàn trước lệch đồng hồ DB, kiểm tra sở hữu AP + bọc lỗi nhánh `DECLINE`, `network_sessions=PENDING`, 0 vendor branching); `pytest` **20/20 passed** (`test_delivery_state_machine.py`, toàn bộ `tests/unit` + `tests/contract` **310/310 passed**), `ruff check/format` & `mypy --strict` 0 issues (`INV-1`, `INV-2`, `INV-4`, `INV-5`, `SDD §2`) |
| **CP1-11** | Module `aaa` (`AccountingIngest` `START/INTERIM/STOP` & `PENDING→ACTIVE`) | `PORTAL-AAA` | P0 | Nhóm 4 | `Done` | `2026-12-17` | Commit `05a70d7` (nhánh `feat/cp1-group-4`): hoàn thiện & audit-harden `swm/modules/aaa/**` (hỗ trợ JSON lồng FreeRADIUS `rlm_rest` + timestamp chữ, ưu tiên `attempt_id` + phiên mở khi tái sử dụng `Acct-Session-Id` + kiểm tra `attempt_id_mismatch`, savepoint nguyên tử dedupe ↔ cập nhật session, giữ `PENDING/UNKNOWN` sau `ACCESS_ACCEPT`, `source_event_id` SHA-256 không cắt cụt & băm an toàn `acct_session_id` khỏi false-positive PII); `pytest` **15/15 passed** (`test_aaa_reconcile.py`), `ruff check/format` & `mypy --strict` 0 issues (`INV-1`, `TC-CP1-07`, `05 §2.4/5.1`) |
| **CP1-12** | Giao diện Portal SSR CP1 (`Jinja2`, `≤ 150 KB`, 0 inline script, CSP) | `PORTAL-AAA` | P1 | Nhóm 4 | `Done` | `2026-12-17` | Commit `05a70d7` (nhánh `feat/cp1-group-4`): tạo & audit-harden `swm/templates/portal/{base,cp1_entry,cp1_grant_post,cp1_declined,cp1_error}.html`, `swm/static/portal/{portal.css,grant_autosubmit.js}`, khai báo `package-data` trong `backend/pyproject.toml` cho Docker build & `tests/unit/test_portal_templates.py` (`value="ACCEPT/DECLINE"`, chặn `/\\`, URL ngoài & `https://` rỗng host, `HTMLFormElement.prototype.submit.call`, bỏ div rỗng): tổng kích thước lớn nhất `6,612 B` (`cp1_grant_post.html` `2,491 B` + `portal.css` `3,540 B` + `grant_autosubmit.js` `581 B`, ≤ `150 KB`), `0` inline script/style, Jinja2 autoescape + XSS guard pass; `pytest` **26/26 passed**, `ruff check/format` & `mypy --strict` 0 issues (`ADR-012`, `NFR-10`, `SDD §6`) |
| **CP1-13** | Ghép nối `main.py` & routers `api/portal.py`, `api/health.py`, `api/internal_aaa.py` | `PORTAL-AAA` | P0 | Nhóm 5 | `Done` | `2026-12-22` | Commit `0adce11` (nhánh `feat/cp1-group-5`): `swm/main.py` & `swm/api/**` (đã audit-harden: `Jinja2Templates(env=...)`, `build_default_registry` trong `adapters/registry.py`, bắt buộc `X-Attempt-Token` trên `/portal/status/{id}`, `X-Real-IP` + bounded rate-limit, rollback `SwmError` Fail-Closed, UTC validator, `SWM_MAC_HASH_KEY_VERSION` & `SWM_CSRF_SECRET_KEY`); `tests/unit/test_api_app.py` + full suite `pytest` **351 passed, 7 skipped**, `ruff check/format` & `mypy --strict` (59 files) 0 lỗi; smoke OpenAPI 8/8 routes pass |
| **CP1-14** | Bộ 4 script: `verify_portal_url.sh`, `reconcile_logs.py`, `check_zero_vendor_branching.py`, `check_redaction.py` | `QA-OPS` | P1 | Nhóm 5 | `Done` | `2026-12-22` | Commit `0adce11` (nhánh `feat/cp1-group-5`): 4 script LF sạch trong `infra/scripts/` (`verify_portal_url.sh` hỗ trợ `--portal-query` & 400 Fail-Closed, `reconcile_logs.py` tách pre-AAA/phase, `check_zero_vendor_branching.py` trả `0` trên `backend/src/swm/` 50 files, `check_redaction.py` trả `0` trên `Planning/` & `infra/` 28 files) + `tests/unit/test_cp1_verification_scripts.py` pass |
| **CP1-15** | Cấu hình hạ tầng Lab thật (VM NTP/DNS/CA 3 OS, VLAN/ACL, AP22 Cloud Portal) + Runbook | `INFRA` | P0 | Nhóm 5 | `Done` | `2026-12-24` | Hoàn tất toàn bộ hạ tầng Lab: `VM_Lab` `NTP Etc/UTC`, DNS `swm-lab-dns` (`dnsmasq`, `nslookup` OK), Local Lab Root CA xoay mới & xác nhận **`3/3` OS** (Windows `LocalMachine\Root` + `CurrentUser\Root`, iOS Full Trust ON, Android User CA; ảnh lưu ngoài repo), HPE Cloud Portal cập nhật `<lab-ip>` + lưu Pre-Test `S1` (`1920x1080`), Netplan tĩnh + UFW Lớp 2 + `DOCKER-USER` (`UDP 1812/1813`) + DHCP Reservation `<ap22-mgmt-ip>` (`A-LAB-01` `Deferred`), runbook [ap22-lab-setup-runbook.md](../../infra/runbooks/ap22-lab-setup-runbook.md) 100% placeholder |
| **CP1-16** | Integration tests Fail-Closed, Capability Truth, `mock` guard & `0` vendor branching | `QA-OPS` | P0 | Nhóm 6 | `Done` | `2026-12-24` | Đã sửa 3 lỗi test-only trong `tests/integration/test_portal_flow_fail_closed.py` & `tests/unit/test_cp1_verification_scripts.py` (0 thay đổi mã production); chạy xanh trên `VM_Lab` (`postgres:16` + `python:3.12-slim`): `pytest` **376/376 passed** (0 failed, 0 skipped, gồm live PG 16), targeted sau chỉnh format **28/28 passed**, `ruff check` All checks passed, `ruff format --check` **77 files already formatted**, `mypy --strict` **0 issues (56 source files)**, `check_zero_vendor_branching.py` **PASS (50 files, 0 findings)** (`TC-CP1-04..06`, `TC-CP1-10`, `TC-CP1-11`) |
| **CP1-17** | Deploy Lab VM, chạy `m001`, xác minh `HTML_FORM_POST` AP22 thật & Snapshot Pre-Test `S1..S4` | `INFRA` | P0 | Nhóm 6 | `Done` | `2026-12-24` | Stack `infra/docker-compose.yml` **4/4 `healthy`** + `swm-lab-dns` live; `alembic upgrade head` (`m001_cp1_foundation`, `13` bảng, seed `1/1/1/1/1`); `freeradius -XC` OK; `Etc/UTC`; `verify_portal_url.sh` **9/9 pass**; Pre-Test `S1..S4` lưu ngoài repo kèm `SHA-256` & `pg_restore=Y`; **xác minh thực nghiệm `HTML_FORM_POST` AP22 FW `3.4.2.0` PASS** (`cmd=authenticate`, `user`/`password`, phát hiện & vá `&Message-Authenticator := 0x00` trong `default.template`) |
| **CP1-18** | Soạn Runbook Rollback `< 15 phút` (`RB-01..03`) & viết `probe_guest_isolation.sh` | `QA-OPS` | P1 | Nhóm 6 | `Done` | `2026-12-23` | **Ngoại lệ PO (`§7 bước 5`, `2026-12-23`)** — Commit `f4d367d`: đã tạo `infra/runbooks/emergency-rollback-runbook.md` (lưu đồ `S1..S4`, checklist 5 bước Fail-Closed `07 §3.4`, `RB-01..03`, bảng xử lý sự cố `07 §4`) & `infra/scripts/probe_guest_isolation.sh` (LF `0` CR, Git Bash `bash -n` exit 0, `--help` exit 0, `--dry-run` text/JSON exit 0, negative placeholder exit 1, redaction `0` cảnh báo) |
| **CP1-19** | Test phần cứng thật AP22 — **iOS** (`TC-CP1-01`) + RADIUS Auth/Acct (`TC-CP1-07`) | `QA-OPS` | P0 | Nhóm 7 | `Done` | `2026-12-24` | **PASS `TC-CP1-01` & `TC-CP1-07` (`INV-1`):** `iPhone 16 Pro` (`iOS 27.2.1`, Private Wi-Fi Address `Rotating`), CNA tự bật → Portal → `Ket noi WiFi` → `google.com` tải thành công; DB + FreeRADIUS: `PORTAL_STARTED` → `CONSENT_ACCEPTED`/`GRANT_INITIATED` → `Access-Accept` (kèm `Message-Authenticator`) → `Accounting Start (MATCHED)` chuyển `PENDING → ACTIVE (FRESH)` (`SESSION_ACTIVE`); 2 lượt pre-fix giữ nguyên `PENDING/UNKNOWN`. Bằng chứng ngoài repo: `evidence/cp1/tc-cp1-01-07-ios/` (`cp1-19-ios-result.md` + 8 ảnh) |
| **CP1-20** | Test phần cứng thật AP22 — **Android** (`TC-CP1-02`) + Từ chối/TTL/Replay (`TC-CP1-04..06`) | `QA-OPS` | P0 | Nhóm 7 | `Done` | `2026-12-24` | **4/4 PASS (`TC-CP1-02`, `-04`, `-05`, `-06`):** `Xiaomi Redmi Note 14 5G` (`HyperOS 3.0.303.0 / Android 16`, Randomized MAC `On`); `-04` `DECLINED`/`0` session; `-05` `EXPIRED`/`403 TOKEN_EXPIRED`/`0` session; `-02` `GRANT_INITIATED` → `Accounting Start MATCHED` (`ACTIVE/FRESH`, `google.com` tải OK); `-06` replay cùng token trả `403 TOKEN_EXPIRED` (`session_count=1`, `rowcount=0`). Ghi nhận WebView CNA Android 16 chỉ tin System CA (`R-01`). Bằng chứng: `evidence/cp1/tc-cp1-02-04-06-android/` (`cp1-20-android-result.md` + 14 ảnh) |
| **CP1-21** | Test phần cứng thật AP22 — **Windows** (`TC-CP1-03`) + Probe cô lập Guest VLAN (`TC-CP1-08`) | `QA-OPS` | P0 | Nhóm 7 | `Done` | `2026-12-24` | **PASS `TC-CP1-03` & `TC-CP1-08` (`18/18` checks PASS, `0` FAIL):** `ASUS-TUF` (`Windows 11 24H2`, Random HW Addr `Off`), chuyển bridge `VM_Lab` sang Ethernet & bỏ IPv4 Ethernet tạm để đi 100% qua Guest Wi-Fi; `TC-CP1-03` redirect `<portal-domain>/portal` → `Ket noi WiFi` → `google.com` tải OK (`ACTIVE/FRESH`, `radacctid=11`); `TC-CP1-08` `probe_guest_isolation.sh` (`16/16` + `2/2` PowerShell UDP `1812/1813` blocked, `PROBE_EXIT=0`). Bằng chứng: `evidence/cp1/tc-cp1-03-08-windows/` |
| **CP1-22** | Test dừng dịch vụ Fail-Closed (`TC-CP1-09`) & Drill Rollback `RB-01..03` `< 15 phút` (`TC-CP1-12b`) | `QA-OPS` | P0 | Nhóm 8 | `Done` | `2026-12-24` | **PASS `TC-CP1-09` (3/3 dịch vụ trên iOS & Android) & `TC-CP1-12b` (3/3 drill):** `backend` down `503` (`pass=9 fail=0`), `postgres` down `503` (`LEAKS_PG=NO`), `freeradius` down giữ **`PENDING/UNKNOWN`** chặn Internet; Rollback **`RB-01 = 10s`**, **`RB-02 = 17s`** (restore `S4` + `downgrade base → upgrade head` `13` bảng), **`RB-03 = 16s`** (`RTO < 15 phút`); 5/5 bước `07 §3.4` + smoke `TC-CP1-04`/`09` PASS. Bằng chứng: `evidence/cp1/tc-cp1-09-12b-failclosed-rollback.md` + `tc-cp1-09-12b-shots/` (6 ảnh) |
| **CP1-23** | Đối soát log offline `UTC ±5s` (`TC-CP1-12a`) & tổng hợp `TC-CP1-10`, `-11` | `QA-OPS` | P0 | Nhóm 8 | `Done` | `2026-12-24` | **PASS `TC-CP1-10`, `TC-CP1-11`, `TC-CP1-12a`:** `reconcile_logs.py` trên **6/6 phiên phần cứng thật Nhóm 7** (`network_sessions` ↔ `radacct`) đạt `matched_count=6`, **`max_drift_seconds=0.0`**, `violation_count=0` (`Etc/UTC`, NTP active); `check_zero_vendor_branching.py` **PASS (50 files, 0 findings)**; `AdapterNotSupportedError` PASS trong `CP1-16`. Bằng chứng: `evidence/cp1/tc-cp1-10-11-12a-reconcile-static.md` & `reconcile-live-20261224/` |
| **CP1-24** | Đồng bộ kết quả thực nghiệm AP22 vào `Planning/04` §3 & cập nhật `Planning/09` | `ADAPTER` | P1 | Nhóm 8 | `Done` | `2026-12-24` | Đã đồng bộ [04-hardware-abstraction-and-adapter-spec.md](../04-hardware-abstraction-and-adapter-spec.md) §3.3 (`HTML_FORM_POST`, `Message-Authenticator`, `Session-Timeout=900`, `Start/Stop`, Private Network Mode/CoA `UNSUPPORTED`) và [09-risks-assumptions-and-open-items.md](../09-risks-assumptions-and-open-items.md) (`R-01` Android 16 CNA, `A-LAB-05/06` `Closed`), cập nhật `cp1-24-unknown-verification-checklist.md` (100% placeholder) |
| **CP1-25** | Kiểm tra Redaction & Vệ sinh bảo mật 7/7 bước (`06` §5.2) trên repo & bằng chứng | `QA-OPS` | P0 | Nhóm 9 | `Done` | `2026-12-24` | Đã tạo `10` bản sao bằng chứng đã che sạch tại `evidence/cp1/redacted/` và chạy `check_redaction.py` trên `VM_Lab`: **`/scan/redacted` PASS (`11` files, `0` findings, `exit=0`)**; `Planning infra` (`48` files, `4` false-positive vô hại shell/placeholder); repo excluding `tests/` (`120` files, `0` bí mật/MAC/IP thật); ảnh chụp gốc lưu riêng ngoài Git (`0` file `.env`/ảnh trong Git). Báo cáo: `evidence/cp1/redaction-audit-report.md` |
| **CP1-26** | Chụp Snapshot Pre-Sign-off `S1..S4`, checksum `SHA-256` & thử `pg_restore` DB tạm | `INFRA` | P0 | Nhóm 9 | `Done` | `2026-12-24` | Đã chụp bộ `S1..S4` lưu ngoài repo kèm `SHA256SUMS.txt`: `S1` (`20261224-0839Z-01`, `7` ảnh `1920x1080`, chỉ đọc, Shared Secret không lộ), `S2..S4` (`20261224-0838Z-01`), **`pg_restore=Y`** (`13` bảng, `alembic=m001_cp1_foundation`, đã DROP DB tạm `swm_restore_verify`). Đã nâng lên **`Golden = Y`** trong `Snapshot-Register-rehearsal.md` sau PO ký `2026-12-24` |
| **CP1-27** | Lập Hồ sơ Nghiệm thu CP1 trình PO Sign-off Gate (`Planning/checkpoints/cp1-acceptance-packet.md`) | `QA-OPS` | P0 | Nhóm 9 | `Done` | `2026-12-24` | Đã hoàn thiện [cp1-acceptance-packet.md](./cp1-acceptance-packet.md) (100% placeholder): tổng hợp `12/12` TC PASS, `INV-1..5`, `CP1-16`, `reconcile_logs.py` (`0.0s`), `RB-01..03` (`10s/17s/16s`), Redaction 7/7, Golden `S1..S4` (`pg_restore=Y`, `Golden = Y`); **PO đã rà soát & ký duyệt tại `06 §6.1` ngày `2026-12-24`** (đã gắn tag `v0.1.0-cp1` tại `3336d07` ngày `2026-12-30`) |

---

## 7. Quy tắc Cập nhật Bắt buộc sau Mỗi Task Hoàn thành

Mỗi khi thực hiện và hoàn tất bất kỳ task nào trong kế hoạch này, **bắt buộc** cập nhật trực tiếp file [checkpoint-1-execution-plan.md](./checkpoint-1-execution-plan.md) theo 5 bước sau:

1. **Khi bắt đầu task:** Đổi cột `Trạng thái` của task tương ứng từ `Todo` → `In Progress` và điền `Ngày cập nhật` (`YYYY-MM-DD`).
2. **Ngay sau khi task hoàn tất:** Đổi `Trạng thái` từ `In Progress` → `Done` và cập nhật `Ngày cập nhật` (`YYYY-MM-DD`).
3. **Ghi bằng chứng vào cột `Ghi chú / Bằng chứng`:** Ghi ngắn gọn mã commit Git, tóm tắt kết quả chạy test (`pytest`, `ruff`, `mypy`, `reconcile_logs.py`) hoặc đường dẫn thư mục bằng chứng đã che nhạy cảm ngoài repo (tuyệt đối **không** dán secret, `.env`, IP/MAC/VLAN/Serial thật).
4. **Cập nhật thanh `Progress Summary` ở đầu tài liệu:** Cập nhật lại chính xác số lượng `Done`, `In Progress`, `Todo` và `Nhóm hiện tại`.
5. **Kiểm tra điều kiện chuyển nhóm:** Chỉ mở khóa thực thi **Nhóm `k+1`** khi toàn bộ task của **Nhóm `k`** đã chuyển sang `Done` (nếu có ngoại lệ cần chạy sớm task không phụ thuộc, phải được PO đồng ý và ghi rõ lý do).
