# 05 — Canonical Data & Analytics Model — CTIN Smart WiFi Marketing (SWM)

| Thuộc tính | Giá trị |
| :--- | :--- |
| **Mã tài liệu** | `SWM-PLN-05` |
| **Đối tượng đọc chính** | Architect, Dev, Data/BI |
| **Trạng thái** | `Active Baseline v2.0` (lập `2026-12-16`) |
| **Quyết định nền** | `B4` → `ADR-010`; `A3` → `ADR-004`; `A4` → `ADR-005` |
| **Liên quan** | [02](./02-system-architecture.md) · [03](./03-system-design-document.md) · [04](./04-hardware-abstraction-and-adapter-spec.md) · [06](./06-lab-test-matrix-and-acceptance.md) |

> **Quy ước chung:** PK là `UUID`; mọi bảng nghiệp vụ có `tenant_id` (trừ bảng cấp nền tảng); mọi mốc thời gian lưu **UTC** (`timestamptz`); bảng có thể sửa dùng `row_version` (optimistic concurrency). Tên `projects`/`deployment_sites` của PoC cũ **đã loại bỏ** (xem `ADR-001`, `ADR-010`) và không dùng trong schema này.

---

## 1. Canonical Domain Model — 6 nhóm miền / 18 bảng

| Nhóm miền | Bảng | Mục đích | Kích hoạt (Alembic) |
| :--- | :--- | :--- | :---: |
| **Tổ chức & Quyền** | `tenants` | Khách hàng/đối tác; ranh giới cô lập | CP1 |
| | `users` | Danh tính quản trị | CP2 (`CP2-0`: `m002`) |
| | `roles` | Tập permission | CP2 (`CP2-0`: `m002`) |
| | `memberships` | Gán user–tenant–role–location scope | CP2 (`CP2-0`: `m002`) |
| **Địa điểm & Hạ tầng** | `locations` | Cây `Site → Building → Floor → Zone` + Geo/City | CP1 |
| | `access_points` | AP, vendor, capability, allowlist grant host | CP1 |
| **Chiến dịch & Nội dung** | `campaigns` | Chiến dịch (kể cả Default) | CP1 (default) → CP3 |
| | `campaign_revisions` | Revision bất biến: flow, policy, lịch, target | CP1 (default) → CP2/CP3 |
| | `vouchers` | e-Voucher (schema-ready) | CP3 (schema) |
| **Phiên & Mạng** | `portal_attempts` | Lượt vào Portal, token một lần | CP1 |
| | `network_sessions` | Phiên mạng (lifecycle + observation) | CP1 |
| | `accounting_events` | RADIUS Accounting đã chuẩn hóa | CP1 |
| **Khách hàng & Pháp lý** | `leads` | Hồ sơ khách (PII mã hóa) | CP2 |
| | `lead_submissions` | Lần gửi form | CP2 |
| | `consent_evidences` | Bằng chứng consent (append-only) | CP2 |
| **Phân tích, Tích hợp & Kiểm toán** | `analytics_events` | Sự kiện phi-PII | CP1 |
| | `integration_outbox` | Hàng đợi Webhook | CP3 (schema) |
| | `audit_logs` | Nhật ký kiểm toán bất biến | CP1 (cơ bản) → CP3 |

### 1.1. Sơ đồ ER

```mermaid
erDiagram
    TENANTS ||--o{ LOCATIONS : owns
    TENANTS ||--o{ MEMBERSHIPS : has
    USERS ||--o{ MEMBERSHIPS : joins
    ROLES ||--o{ MEMBERSHIPS : grants
    LOCATIONS ||--o{ LOCATIONS : parent_of
    LOCATIONS ||--o{ ACCESS_POINTS : hosts
    TENANTS ||--o{ CAMPAIGNS : runs
    CAMPAIGNS ||--o{ CAMPAIGN_REVISIONS : versions
    CAMPAIGNS ||--o{ VOUCHERS : issues
    ACCESS_POINTS ||--o{ PORTAL_ATTEMPTS : receives
    CAMPAIGN_REVISIONS ||--o{ PORTAL_ATTEMPTS : pinned_by
    PORTAL_ATTEMPTS ||--o| NETWORK_SESSIONS : initiates
    NETWORK_SESSIONS ||--o{ ACCOUNTING_EVENTS : reconciles
    PORTAL_ATTEMPTS ||--o{ LEAD_SUBMISSIONS : captures
    LEADS ||--o{ LEAD_SUBMISSIONS : aggregates
    LEADS ||--o{ CONSENT_EVIDENCES : records
    PORTAL_ATTEMPTS ||--o{ ANALYTICS_EVENTS : emits
    TENANTS ||--o{ ANALYTICS_EVENTS : tracks
    TENANTS ||--o{ INTEGRATION_OUTBOX : queues
    TENANTS ||--o{ AUDIT_LOGS : audits
```

---

## 2. Đặc tả Schema vật lý (PostgreSQL 16+)

> Chỉ liệt kê cột trọng yếu; DDL chi tiết sinh bằng Alembic. `PK` = khóa chính; `FK` = khóa ngoại; `UQ` = unique; `ENC` = mã hóa tầng ứng dụng.

### 2.1. Tổ chức & Quyền

| Bảng | Cột chính | Ràng buộc |
| :--- | :--- | :--- |
| `tenants` | `tenant_id` PK, `tenant_code`, `name`, `status` (`DRAFT/ACTIVE/SUSPENDED/ARCHIVED`), `timezone` (IANA), `locale`, `mac_hash_key_ref`, `created_at`, `row_version` | `UQ(tenant_code)` bất biến |
| `users` | `user_id` PK, `email`, `display_name`, `password_hash`, `status`, `auth_version` | `UQ(email)` |
| `roles` | `role_id` PK, `tenant_id` null (role mẫu nền tảng), `name`, `permissions` (text[]) | `UQ(tenant_id, name)` |
| `memberships` | `membership_id` PK, `tenant_id` FK, `user_id` FK, `role_ids`, `location_scope` (jsonb), `status`, `auth_version` | `UQ(tenant_id, user_id)`; không thu hồi Tenant Admin cuối |

### 2.2. Địa điểm & Hạ tầng

| Bảng | Cột chính | Ràng buộc |
| :--- | :--- | :--- |
| `locations` | `location_id` PK, `tenant_id` FK, `parent_id` FK, `location_code`, `name`, `type` (`SITE/BUILDING/FLOOR/ZONE`), `address`, `city_code`, `region_code`, `geo_lat`, `geo_lng`, `timezone` null (kế thừa), `status`, `row_version` | `UQ(tenant_id, location_code)`; cấm vòng lặp; parent cùng tenant |
| `access_points` | `ap_id` PK, `tenant_id` FK, `location_id` FK, `vendor_code`, `model_code`, `ap_identifier` (đã chuẩn hóa), `ap_mac_hash`, `ssid_map` (jsonb), `capability_profile_json`, `allowed_grant_hosts_json`, `adapter_version`, `health_state`, `last_observed_at`, `status`, `row_version` | `UQ(tenant_id, vendor_code, ap_identifier)`; `allowed_grant_hosts_json` chỉ chứa Auth Grant host `https://` (tách riêng với `allowed_redirect_hosts` cấp Tenant/config cho `redirect_after_connect`) |

### 2.3. Chiến dịch & Nội dung

| Bảng | Cột chính | Ràng buộc |
| :--- | :--- | :--- |
| `campaigns` | `campaign_id` PK, `tenant_id` FK, `name`, `is_default`, `status` (`DRAFT/SCHEDULED/ACTIVE/PAUSED/ENDED/ARCHIVED`), `active_revision_id`, `kpi_target_json` | `UQ(tenant_id, name)`; mỗi tenant đúng 1 default |
| `campaign_revisions` | `revision_id` PK, `tenant_id` FK, `campaign_id` FK, `revision_no`, `portal_flow_config` (jsonb), `policy_config` (jsonb: `session_timeout_s`, `idle_timeout_s`, ...), `schedule_config` (jsonb, IANA tz), `target_scope_json`, `priority`, `activated_at`, `status` (`DRAFT/PUBLISHED/SUPERSEDED`) | `UQ(campaign_id, revision_no)`; `PUBLISHED` bất biến |
| `vouchers` | `voucher_id` PK, `tenant_id` FK, `campaign_id` FK, `code_hash`, `valid_from/until`, `max_uses`, `status`, `redeemed_count` | `UQ(tenant_id, code_hash)` — *schema-ready* |

> **Consent documents:** nội dung điều khoản/consent được **phiên bản hóa ngay trong `portal_flow_config.documents`** (map `doc_ref → {purpose, locale, version, text}`) và bất biến theo revision; không cần bảng riêng. `consent_evidences` lưu `document_ref`, `document_version`, `document_hash` (SHA-256 của text) để chứng minh nội dung đã hiển thị.

### 2.4. Phiên & Mạng

| Bảng | Cột chính | Ràng buộc |
| :--- | :--- | :--- |
| `portal_attempts` | `attempt_id` PK, `tenant_id`, `ap_id`, `campaign_revision_id`, `token_hash`, `status` (`INIT/RENDERED/CONSENTED/DECLINED/GRANT_INITIATED/EXPIRED/ERROR`), `client_mac_hash`, `client_ip_hash` null, `entry_vendor_context_redacted` (jsonb), `expires_at`, `correlation_id`, `source_channel`, `created_at`, `consented_at`, `grant_initiated_at` | `UQ(token_hash)`; chỉ chuyển trạng thái hợp lệ (`CHECK` + state machine) |
| `network_sessions` | `session_id` PK, `tenant_id`, `attempt_id` FK `UQ`, `ap_id`, `external_session_id` (`Acct-Session-Id`), `lifecycle_state`, `observation_state`, `started_at`, `ended_at`, `last_observed_at`, `end_reason`, `bytes_in`, `bytes_out`, `location_snapshot` (jsonb) | `UQ(attempt_id)`; 1 attempt tối đa 1 session |
| `accounting_events` | `acct_event_id` PK, `tenant_id`, `session_id` null, `source_event_id`, `type` (`START/INTERIM/STOP`), `occurred_at`, `received_at`, `counters` (jsonb), `match_status` (`MATCHED/UNMATCHED/QUARANTINED`) | `UQ(tenant_id, source_event_id)` (dedupe) |

### 2.5. Khách hàng & Pháp lý

| Bảng | Cột chính | Ràng buộc |
| :--- | :--- | :--- |
| `leads` | `lead_id` PK, `tenant_id`, `name_enc` ENC, `contact_enc` ENC, `identifier_hash` (`HMAC(tenant_key, chuẩn hóa SĐT/Email)`), `assurance_level` (`SELF_DECLARED/VERIFIED/REVIEW`), `tags`, `status` (`ACTIVE/REVIEW/ANONYMIZED`), `created_at`, `updated_at` | `UQ(tenant_id, identifier_hash)` khi không mâu thuẫn; cấm merge theo MAC |
| `lead_submissions` | `submission_id` PK, `tenant_id`, `lead_id` FK, `attempt_id` FK, `submission_key`, `fields_enc` ENC, `source_snapshot` (jsonb: campaign/location/ap), `submitted_at` | `UQ(tenant_id, attempt_id, submission_key)` (idempotent) |
| `consent_evidences` | `evidence_id` PK, `tenant_id`, `lead_id` null, `attempt_id`, `purpose` (`ACCESS_TERMS/MARKETING`), `decision` (`ACCEPTED/DECLINED/WITHDRAWN`), `document_ref`, `document_version`, `document_hash`, `occurred_at`, `evidence_ref` | **Append-only** (cấm `UPDATE/DELETE` qua quyền DB + trigger) |

### 2.6. Phân tích, Tích hợp & Kiểm toán

| Bảng | Cột chính | Ràng buộc |
| :--- | :--- | :--- |
| `analytics_events` | `event_id` PK, `tenant_id`, `source` (`CLIENT/SERVER/ADAPTER/AAA/EXTERNAL`), `source_event_id`, `event_type`, `source_channel`, `occurred_at`, `received_at`, `attempt_id` null, `session_id` null, `lead_id` null, `campaign_revision_id`, `location_id`, `ap_id`, `payload` (jsonb, **không PII**), `status` (`ACCEPTED/QUARANTINED`) | `UQ(tenant_id, source, source_event_id)`; `payload` qua bộ lọc PII |
| `integration_outbox` | `outbox_id` PK, `tenant_id`, `event_type`, `payload_ref`, `status` (`PENDING/SENT/FAILED`), `attempts`, `next_retry_at` | Không chứa PII thô |
| `audit_logs` | `audit_id` PK, `tenant_id` null, `actor_id`, `action`, `resource_type`, `resource_id`, `outcome` (`SUCCESS/DENIED/FAILED`), `detail` (jsonb đã mask), `correlation_id`, `occurred_at` | Append-only |

### 2.7. Index trọng yếu

| Mục đích | Index |
| :--- | :--- |
| Chống replay/tra token | `UQ portal_attempts(token_hash)`, `idx(status, expires_at)` |
| Analytics theo thời gian | `analytics_events(tenant_id, event_type, occurred_at)`, `(tenant_id, campaign_revision_id, occurred_at)` |
| Device Visits | `portal_attempts(tenant_id, client_mac_hash, created_at)` |
| Returning Lead | `leads(tenant_id, identifier_hash)`, `lead_submissions(tenant_id, lead_id, submitted_at)` |
| Resolver | `campaign_revisions(tenant_id, status, priority DESC, activated_at DESC)` |
| Đối soát RADIUS | `network_sessions(external_session_id)`, `accounting_events(tenant_id, source_event_id)` |

### 2.8. Kế hoạch migration (Alembic)

| Migration | Nội dung |
| :--- | :--- |
| `m001_cp1_foundation` | `tenants`, `locations`, `access_points`, `campaigns`, `campaign_revisions` (default), `portal_attempts`, `network_sessions`, `accounting_events`, `analytics_events`, `audit_logs` (cơ bản) + seed giả lập (1 tenant, 1 location, 1 AP22, 1 default campaign) |
| `m002_cp2_auth_rbac` | `users`, `roles`, `memberships` + seed 1 Admin Lab (từ biến môi trường/secret ngoài repo) & role cơ bản (`tenant_admin`, `nms_operator`) — kích hoạt ở `CP2-0` (`ADR-013` *Proposed*) |
| `m003_cp2_lead_consent` | `leads`, `lead_submissions`, `consent_evidences` + trigger append-only — kích hoạt ở `CP2-a` |
| `m004_cp3_admin_analytics` | `vouchers`, `integration_outbox`, materialized views/index analytics — kích hoạt ở `CP3` |

Nguyên tắc: **chỉ thêm, không đổi tên/đập bảng**; mọi migration có `downgrade` kiểm thử ở `07`.

---

## 3. Định danh 2 Tầng chống MAC Randomization (`A3`, `ADR-004`)

iOS/Android/Windows xoay vòng MAC (*Private Wi-Fi Address*) nên MAC **không phải** danh tính con người.

| Tầng | Chỉ số | Khóa định danh | Nguồn | Độ tin cậy & nhãn UI |
| :--- | :--- | :--- | :--- | :--- |
| **Tầng 1** | `Device Visits` | `client_mac_hash = HMAC-SHA256(tenant_key, mac_chuẩn_hóa)` | `portal_attempts` | **"Ước lượng theo thiết bị"** — có thể phân mảnh một người thành nhiều thiết bị |
| **Tầng 2** | `Customer / Returning Lead` | `identifier_hash` của SĐT/Email/Zalo ID đã chuẩn hóa | `leads` + `lead_submissions` | `SELF_DECLARED` (tự khai) hoặc `VERIFIED` (OTP/Zalo — CP-ADV); luôn hiển thị nhãn assurance |

**Quy tắc cứng:**
1. **Cấm** hợp nhất hai `leads` chỉ vì trùng MAC/`client_mac_hash`.
2. `client_mac_hash` chỉ phục vụ đối soát phiên và ước lượng thiết bị; giữ khóa theo tenant, xoay khóa có phiên bản.
3. Báo cáo **không** gộp `Device Visits` và `Returning Lead` thành một con số.
4. Xung đột định danh (cùng `identifier_hash`, thông tin mâu thuẫn) → `assurance_level = REVIEW`, không tự merge.

---

## 4. Quản trị PII & Consent (`A4`, `ADR-005`)

| Chủ đề | Quy định |
| :--- | :--- |
| **Tách mục đích** | `ACCESS_TERMS` bắt buộc để có mạng; `MARKETING` tùy chọn, **mặc định không chọn**; từ chối `MARKETING` không chặn WiFi |
| **Bằng chứng** | `consent_evidences` append-only; trạng thái hiện tại = quyết định hợp lệ mới nhất theo `purpose`; `WITHDRAWN` không xóa lịch sử |
| **Mã hóa** | `name_enc`, `contact_enc`, `fields_enc` mã hóa at-rest ở tầng ứng dụng; `identifier_hash` dùng khóa theo tenant |
| **Mask & quyền** | UI mặc định mask (`09***123`); `pii.view` xem đầy đủ; `pii.export` xuất; hai quyền tách riêng, kèm Location scope; kiểm tra lại quyền lúc tải file |
| **Marketing eligibility** | `LeadValid` ≠ `MarketingEligible` (cần consent `MARKETING` còn hiệu lực) |
| **Rút consent / DSR** | `POST .../consent/withdraw` ghi `WITHDRAWN`; chặn export/Hook marketing tiếp theo; yêu cầu Access/Erase xử lý theo retention, tôn trọng `legal hold` (CP-ADV) |
| **Retention** | Cấu hình theo tenant; job idempotent xóa/ẩn danh Lead/Submission/Evidence theo loại; giữ aggregate vô danh; ghi `audit_logs` |
| **Không PII ở** | `analytics_events.payload`, log ứng dụng, log Nginx, `integration_outbox` (chỉ tham chiếu ID), báo cáo aggregate |
| **Lab** | Chỉ dữ liệu giả lập; không đưa PII/MAC thật vào repo, tài liệu, ảnh chụp bằng chứng chưa che |

---

## 5. Mô hình Sự kiện & Công thức KPI

### 5.1. Sự kiện chuẩn (`analytics_events.event_type`)

`PORTAL_STARTED` · `IMPRESSION` · `CLICK` · `FORM_SUBMITTED` · `CONSENT_ACCEPTED` · `CONSENT_DECLINED` · `GRANT_INITIATED` · `SESSION_ACTIVE` · `SESSION_ENDED` · `LEAD_CAPTURED` · `EXPIRED` · `ERROR`

`source_channel`: `wifi` · `email` · `sms` · `zalo` · `other`.

**Quy tắc ingest:** dedupe theo `(tenant_id, source, source_event_id)`; sự kiện sai schema/tenant/timestamp bất hợp lệ → `QUARANTINED`; client event không chứa dữ liệu form; `IMPRESSION` chỉ ghi khi có tín hiệu render từ client; lưu **snapshot** `location_id`/`campaign_revision_id`/`ap_id` tại thời điểm phát sinh (di chuyển AP hay sửa campaign **không** đổi lịch sử).

### 5.2. Công thức chuẩn

Cửa sổ thời gian `[start, end)` quy về UTC; bucket theo `occurred_at`; độ trễ đo bằng `received_at − occurred_at`.

| Chỉ số | Định nghĩa |
| :--- | :--- |
| **Impression** | `COUNT(DISTINCT event_id)` của `IMPRESSION` hợp lệ |
| **Click** | `COUNT(DISTINCT event_id)` của `CLICK` hợp lệ |
| **CTR (cohort, chỉ số chính)** | `A_click / A_imp × 100` với `A_imp` = số `attempt_id` phân biệt có `IMPRESSION`; `A_click` = số `attempt_id` phân biệt (cùng cohort) có `CLICK` |
| **CTR (event, phụ)** | `Click / Impression × 100` — luôn gắn nhãn *event-count*; **không** trộn với CTR cohort |
| **Portal attempts** | `COUNT(DISTINCT attempt_id)` có `PORTAL_STARTED` |
| **Confirmed sessions** | `COUNT(DISTINCT session_id)` ở `ACTIVE/ENDED` |
| **Traffic theo giờ/ngày** | `COUNT` attempts và sessions theo bucket giờ/ngày (hiển thị theo timezone tenant) |
| **Top Traffic** | Top-N ngày/giờ theo `portal attempts`, kèm `impression`, `click` |
| **Device Visits** | `COUNT(DISTINCT client_mac_hash)` trong cửa sổ |
| **New device** | `client_mac_hash` chưa từng xuất hiện (cùng tenant) trước `start` |
| **Returning device** | Đã xuất hiện trước `start` |
| **New Lead** | `COUNT(DISTINCT lead_id)` có `created_at` trong cửa sổ (loại test/REVIEW) |
| **Returning Lead** | Lead có `lead_submissions` ở cửa sổ **và** ít nhất 1 submission/phiên xác nhận trước `start`; luôn tách theo `assurance_level` |
| **Auth/Consent rate** | `CONSENT_ACCEPTED / (CONSENT_ACCEPTED + CONSENT_DECLINED + EXPIRED)`; mẫu số `0` → `N/A` |
| **Funnel (cohort)** | `PORTAL_STARTED → IMPRESSION → CLICK → FORM_SUBMITTED → GRANT_INITIATED → SESSION_ACTIVE → LEAD_CAPTURED` (stage không áp dụng → `N/A`) |
| **KPI Progress** | `Actual (Impression/Click) / kpi_target` trong khoảng campaign |

### 5.3. Trung thực dữ liệu (`N/A`, `Coverage`, `DataAsOf`)

- Thiếu nguồn dữ liệu/capability → hiển thị **`N/A`** hoặc `partial`; **cấm ghi `0` giả**. Chỉ trả `0` khi dữ liệu đầy đủ hợp lệ và count rỗng.
- Mọi KPI trả kèm `data_as_of` (watermark), `coverage` (tỷ lệ nguồn có dữ liệu) và định nghĩa công thức.
- Aggregate nhỏ dưới ngưỡng privacy có thể bị ẩn (suppress) theo cấu hình.
- Late/out-of-order event được xử lý idempotent; có thao tác `reprocess` cửa sổ có audit (CP3 trở đi).

---

## 6. Thiết kế Schema-ready cho `#6–#8` (`B3`)

| # | Hạng mục | Thành phần dữ liệu đã có | Việc để lại sau Lab |
| :-: | :--- | :--- | :--- |
| 6 | Thống kê địa lý | `locations.city_code/region_code/geo_lat/geo_lng`; `analytics_events.location_id` (snapshot); API `GET /api/v1/analytics/geo` | UI bản đồ nhiều tỉnh, chuẩn hóa mã tỉnh/thành |
| 7 | Source Campaign | `analytics_events.source_channel`, `portal_attempts.source_channel`; `POST /api/v1/hooks/events` | Kết nối nguồn Email/SMS thật; ánh xạ UTM |
| 8 | e-Voucher/Đơn hàng | `vouchers` (`code_hash`, `max_uses`, `redeemed_count`); `integration_outbox` (Webhook POS); sự kiện `VOUCHER_ISSUED/REDEEMED` dự phòng (thêm ở CP-ADV, không đổi enum hiện hành trong Lab) | Phân hệ đơn hàng/call/shipping; đối soát POS |

> Mở rộng enum `event_type` ở giai đoạn sau là thay đổi tương thích ngược (chỉ thêm giá trị) và phải qua ADR mới.
