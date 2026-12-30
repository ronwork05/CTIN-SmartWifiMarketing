# 03 — System Design Document (SDD) — CTIN Smart WiFi Marketing (SWM)

| Thuộc tính | Giá trị |
| :--- | :--- |
| **Mã tài liệu** | `SWM-PLN-03` |
| **Đối tượng đọc chính** | Dev, Architect |
| **Trạng thái** | `Active Baseline v2.0 — Clean-Slate Rebuild` (lập `2026-12-16`) |
| **Quyết định nền** | `A5` → `ADR-011` (Stack Option 1), `ADR-012` (SSR Portal vs SPA Admin), `B2` → `ADR-008`, `ADR-013` *(Accepted — kéo Dashboard AP NMS & `admin-ui/` lên đầu CP2)* |
| **Liên quan** | [02](./02-system-architecture.md) · [04](./04-hardware-abstraction-and-adapter-spec.md) · [05](./05-data-and-analytics-model.md) · [06](./06-lab-test-matrix-and-acceptance.md) · [08](./08-architecture-decision-records.md) |

> Tài liệu này mô tả **thiết kế để xây mới từ con số 0**. Mã nguồn PoC cũ trong repo (`app/`, `tests/`, `nginx/`...) **không** là baseline; chỉ được tái sử dụng có chọn lọc sau khi PO duyệt.

---

## 1. Tech Stack chính thức (`ADR-011`, `ADR-012`)

| Lớp | Công nghệ | Lý do chọn (tóm tắt) |
| :--- | :--- | :--- |
| Backend Core | `Python 3.12+`, `FastAPI`, `Pydantic v2`, `SQLAlchemy 2.0 (async)`, `Alembic` | Một Researcher dựng nhanh Lab→CP3; Pydantic v2 validate JSON Schema CP2; nối liền AI/ML ở CP-ADV |
| Kiến trúc | **Modular Monolith** (module logic §1.2) | Tránh over-engineering; tách service sau khi có số đo |
| Portal UI (CP2) | **SSR**: `Jinja2` + `HTMX` + CSS tối giản | CNA hạn chế JS nặng; tải nhanh; ổn định `3/3` OS (`ADR-012`) |
| Admin UI (CP2-0 NMS → CP3 Analytics) | `TypeScript` + `Next.js` (App Router) + `Tailwind CSS` (`Node 22 LTS`, `npm`, `output: 'standalone'`; `Recharts`/`ECharts` chỉ bật từ CP3) | Khởi tạo gọn cho Dashboard AP NMS (`CP2-0`), mở rộng biểu đồ/bảng/form Analytics ở CP3 |
| CSDL | `PostgreSQL 16+` (`JSONB`, Materialized View, Composite Index) | ACID đa tenant/consent/lead; JSONB cho `portal_flow_config` |
| AAA | `FreeRADIUS 3.x` + `rlm_sql` → PostgreSQL | RFC 2865/2866; Auth/Accounting chuẩn |
| Edge & đóng gói | `Nginx` (TLS 443), `Docker Compose` | Lab/Small Size gọn nhẹ |
| Scale path | `Redis` (cache/rate-limit), `Redis Streams`/`Kafka` (event bus), `ClickHouse` (OLAP), `Kubernetes` (HA) | Chỉ bật khi đạt ngưỡng tải (Regional Size / CP-ADV) |
| Chất lượng | `pytest`, `ruff`, `mypy`, `Playwright` (E2E Admin), `pre-commit` | Kiểm thử tự động nội bộ (không thay Gate phần cứng thật) |

### 1.1. Cây thư mục mã nguồn đề xuất (Modular Monolith)

> **Quy ước đường dẫn gốc (đã chốt ngày `2026-12-17` tại [checkpoint-1-execution-plan.md](./checkpoints/checkpoint-1-execution-plan.md) §2.2):** Đặt trực tiếp `backend/`, `infra/`, `tests/`, `Planning/` ngang hàng tại root repo (`<repo-root>/`), giữ nguyên package Python `backend/src/swm/`.

```text
<repo-root>/
├── backend/
│   ├── pyproject.toml
│   ├── alembic/                       # Migration theo CP1 / CP2 / CP3
│   └── src/swm/
│       ├── main.py                    # Khởi tạo FastAPI, middleware, router
│       ├── config.py                  # Cấu hình từ biến môi trường (không secret trong repo)
│       ├── core/                      # logging JSON UTC, security, crypto, errors, time
│       ├── adapters/                  # VendorAdapter (Tier 1/2), registry, hpe_instant_on, mock
│       ├── modules/
│       │   ├── delivery/              # Portal Runtime, state machine, template engine
│       │   ├── cms/                   # campaigns, revisions, resolver, flow schema
│       │   ├── nms/                   # tenants, locations, access_points, rbac
│       │   ├── lead/                  # leads, submissions, consent, DSR, export
│       │   ├── analytics/             # ingest, dedupe, kpi, queries
│       │   ├── aaa/                   # accounting ingest, reconcile (FreeRADIUS SQL)
│       │   └── hooks/                 # outbox, webhook dispatcher
│       ├── api/
│       │   ├── portal.py              # /portal/*
│       │   └── v1/                    # /api/v1/admin, analytics, leads, hooks
│       └── templates/portal/          # Jinja2 (spike_basic, spike_advanced, flow_engine)
├── admin-ui/                          # Next.js (khởi tạo CP2-0 cho NMS; mở rộng Analytics/CMS ở CP3)
├── infra/
│   ├── docker-compose.yml
│   ├── nginx/
│   ├── freeradius/                    # templates SQL, entrypoint fail-closed
│   └── scripts/                       # gen CA/cert, verify_portal_url, reconcile_logs
├── tests/                             # unit, integration, contract (adapter), e2e
└── Planning/                          # Tài liệu này
```

### 1.2. Ranh giới module

| Module (`modules/`) | Public service interface (ví dụ) | Không được |
| :--- | :--- | :--- |
| `delivery` | `PortalService.enter()`, `.decide()` | Truy cập trực tiếp bảng `leads` (đi qua `lead`) |
| `cms` | `CampaignResolver.resolve(ap, ssid, now)` | Biết chi tiết nhà sản xuất AP |
| `nms` | `ApRegistry.get_by_binding()` | Render nội dung |
| `lead` | `LeadService.capture()`, `.export()` | Ghi PII vào log/event |
| `analytics` | `EventIngest.record()`, `KpiQuery.*` | Chứa PII |
| `aaa` | `AccountingIngest.handle()` | Tự cấp quyền mạng |
| `hooks` | `Outbox.enqueue()` | Gửi PII thô |

---

## 2. Portal Runtime & State Machine nguyên tử

### 2.1. State machine `portal_attempts.status`

```mermaid
stateDiagram-v2
    [*] --> INIT: Entry hợp lệ, tạo attempt
    INIT --> RENDERED: Render Portal
    RENDERED --> CONSENTED: Đồng ý, UPDATE nguyên tử
    RENDERED --> DECLINED: Từ chối
    CONSENTED --> GRANT_INITIATED: Adapter build Grant Action
    INIT --> EXPIRED: Quá TTL
    RENDERED --> EXPIRED: Quá TTL
    CONSENTED --> ERROR: Adapter hoặc DB lỗi
    INIT --> ERROR: Lỗi
    RENDERED --> ERROR: Lỗi
    DECLINED --> [*]
    GRANT_INITIATED --> [*]
    EXPIRED --> [*]
    ERROR --> [*]
```

**Quy tắc chống Replay (INV-2):**

```sql
-- Chỉ MỘT request thắng; request lặp lại nhận rowcount = 0 => chặn (Fail-Closed)
UPDATE portal_attempts
SET status = 'CONSENTED', consented_at = now()
WHERE attempt_id = :id
  AND token_hash = :token_hash
  AND status = 'RENDERED'
  AND expires_at > now();
```

### 2.2. State machine `network_sessions`

```mermaid
stateDiagram-v2
    [*] --> PENDING: Tạo khi GRANT_INITIATED
    PENDING --> ACTIVE: Accounting Start hoặc xác nhận thiết bị
    PENDING --> FAILED: Access-Reject, timeout, lỗi xác định
    ACTIVE --> ENDED: Accounting Stop hoặc Disconnect xác nhận
    ACTIVE --> ACTIVE: Interim-Update
    ENDED --> [*]
    FAILED --> [*]
```

- `lifecycle_state` (`PENDING/ACTIVE/ENDED/FAILED`) **tách** `observation_state` (`FRESH/STALE/UNKNOWN`). Thiếu sự kiện → `STALE/UNKNOWN`, **không** tự suy ra `ENDED`.
- Timeout khi chờ xác nhận ≠ thành công: giữ `PENDING` rồi đối soát.

### 2.3. Sequence E2E — AP22 + FreeRADIUS (14 bước, `Nhánh HTML_FORM_POST + RADIUS`)

```mermaid
sequenceDiagram
    autonumber
    participant G as Thiết bị khách
    participant AP as AP22
    participant N as Nginx
    participant D as Delivery
    participant V as VendorAdapter
    participant C as CMS
    participant DB as PostgreSQL
    participant CL as HPE Cloud Auth
    participant R as FreeRADIUS
    participant A as Analytics

    G->>AP: Kết nối Guest SSID, nhận IP
    AP-->>G: Pre-auth: redirect CNA kèm query cmd, mac, apmac, site, post, url
    G->>N: GET /portal?... qua HTTPS 443
    N->>D: Chuyển tiếp kèm X-Request-ID
    D->>V: parse_entry_request, validate
    V-->>D: EntryContext hợp lệ hoặc lỗi Fail-Closed
    D->>C: resolve campaign cho AP và SSID tại thời điểm hiện tại
    C-->>D: campaign_revision và portal_flow_config
    D->>DB: INSERT portal_attempts INIT, rồi RENDERED, lưu token_hash
    D->>A: IMPRESSION, PORTAL_STARTED
    D-->>G: Render Portal, token dùng một lần
    G->>D: POST /portal/decision, token, quyết định
    D->>DB: UPDATE nguyên tử RENDERED sang CONSENTED
    D->>V: validate_grant_target, build_grant_action
    D->>DB: GRANT_INITIATED và network_sessions PENDING
    D-->>G: Grant Action: HTML_FORM_POST tới Cloud Auth
    G->>CL: POST thông tin xác thực một lần
    CL->>R: RADIUS Access-Request, UDP 1812
    R->>DB: SQL: chỉ cho phép attempt GRANT_INITIATED trong cửa sổ ngắn
    R-->>CL: Access-Accept, Session-Timeout 900
    CL-->>AP: Mở truy cập cho client
    AP->>R: Accounting Start, UDP 1813
    R->>DB: Ghi accounting_events, network_sessions sang ACTIVE
    R->>A: SESSION_ACTIVE
```

> Tham số chính xác của bước `HTML_FORM_POST` tới Cloud Auth (tên trường, định dạng credential một lần) được **xác minh bằng thực nghiệm ở CP1** (`TC-CP1-01..03`) và ghi vào [04](./04-hardware-abstraction-and-adapter-spec.md) §3; tài liệu không giả định ngoài những gì đã quan sát.

### 2.4. Nguyên tắc xử lý lỗi (Fail-Closed)

| Tình huống | Hành vi | HTTP | Sự kiện |
| :--- | :--- | :---: | :--- |
| Entry sai chữ ký/thiếu tham số | Từ chối, không tạo attempt hợp lệ | `400` | `ERROR` |
| `tenant`/AP không resolve được | Từ chối | `403` | `ERROR` |
| Token hết hạn / đã dùng | Từ chối, yêu cầu redirect mới | `403` | `EXPIRED` |
| Grant host ∉ allowlist | Từ chối, không redirect | `403` | `ERROR` |
| DB/Adapter/RADIUS lỗi | Không cấp quyền | `503` | `ERROR` |
| Người dùng từ chối | Trang từ chối, không cấp | `200` | `CONSENT_DECLINED` |

---

## 3. Checkpoint 2 — NMS (`CP2-0`) & Dual-Track (`ADR-008`, `ADR-013`)

### 3.0. Chặng `CP2-0` — Dashboard Quản trị AP (NMS & khung `admin-ui/`, `ADR-013` *Accepted*)

Kéo gọn module NMS và khung `admin-ui/` lên đầu CP2 theo 3 đợt ngắn (giữ **0** biểu đồ Analytics/KPI, Lead CRM hay Campaign Builder của CP3):

- **Đợt 1 — Khung, Auth/RBAC & Cô lập Edge:** Migration `m002_cp2_auth_rbac` (`users`, `roles`, `memberships`); Auth API same-origin qua Nginx Admin (`POST /api/v1/auth/login`, `POST /api/v1/auth/logout`, `GET /api/v1/auth/me`); phiên đăng nhập dùng session cookie `swm_admin_session` (`HttpOnly; Secure; SameSite=Strict; Path=/`; không đặt `Domain`), CSRF cookie `swm_admin_csrf` (`HttpOnly=false; Secure; SameSite=Strict; Path=/`; không đặt `Domain`) và header bắt buộc `X-CSRF-Token` (double-submit) cho mọi state-changing request trừ `login`, kèm kiểm `auth_version` + Argon2id + login rate limit; quyền tối thiểu (`nms.view`, `nms.manage`, `campaign.manage`, `audit.view`); MFA TOTP sau feature flag (`SWM_ADMIN_MFA_ENABLED=false` ở Lab CP2); `admin-ui/` chạy `output: 'standalone'`, port nội bộ `3000/tcp` chỉ gắn mạng `swm_internal` (không publish port ra host, `512m` RAM); reverse proxy qua `admin.conf.template` trên `ADMIN_HTTPS_PORT=8443` / `ADMIN_DOMAIN=<admin-domain>` (ngoài Walled Garden AP22) + IP allowlist (`allow <admin-lan-cidr>; deny <ap22-mgmt-ip>; deny all;`) + UFW; CI tĩnh (`eslint`, `tsc --noEmit`, `next build`, quét `INV-5` trên `admin-ui/src/`). Hợp đồng khóa chi tiết xem [cp2-execution-plan.md](./checkpoints/cp2-execution-plan.md) §2.0.
- **Đợt 2 — Inventory, Capability Matrix & RADIUS Observation:** CRUD mềm (`row_version` optimistic lock → `409 CONFLICT`, Archive/Retire, cấm xóa cứng) cho cây `Location` (`SITE → BUILDING → FLOOR → ZONE`) và `access_points` (`vendor_code` qua `AdapterRegistry`, `model_code`, `ap_identifier`, `ssid_map`, `location_id`, `status`). UI Capability Matrix đọc từ `capability_profile_json` (khóa/ẩn nút Tier 2 trên AP22 kèm drawer Runbook [07](./07-snapshot-rollback-and-recovery-strategy.md) §3.1, `0` vendor branching). Tách bạch `ap.health_state` (`UNKNOWN` trên AP22) + `ap.last_observed_at` (RADIUS) với bảng `network_sessions` (`lifecycle_state` vs `observation_state`; `STALE` khi phiên `ACTIVE` quá `SWM_SESSION_STALE_SECONDS`, mặc định `960s` > `Session-Timeout 900s`).
- **Đợt 3 — Remote Post-Connect Redirect, Dual Allowlist & Audit:** Sửa từ xa `redirect_after_connect` qua dịch vụ `cms` để publish `campaign_revision` mới bất biến (clone `portal_flow_config`, cập nhật `campaigns.active_revision_id` kèm `row_version`); tách rạch ròi 2 allowlist `https://` (`allowed_grant_hosts_json` cho Auth Grant host vs `allowed_redirect_hosts` cấp Tenant/config cho Landing host); ghi `audit_logs` đầy đủ kèm modal nhắc Snapshot `S1`/`S4` + ô `snapshot_ref` (tùy chọn).

### 3.1. Nhịp 2a — Fast-Spike HTML (kiểm chứng nhanh trên AP22)

Hai template Jinja2 tách biệt, **chủ đích đơn giản**, dùng để thử UX/CNA trên AP22 thật. Chúng vẫn dùng chung lõi an toàn (token, state machine, Adapter, Analytics); chỉ phần *trình bày* là hardcode.

| Demo | Luồng | Dữ liệu ghi |
| :--- | :--- | :--- |
| `SWM-DemoBasic` | Banner/Ads → nút "Kết nối WiFi" → Grant → redirect đích | `analytics_events` (`IMPRESSION`, `CLICK`, `GRANT_INITIATED`); **không** Lead |
| `SWM-DemoAdvanced` | Banner + Form (Họ tên, SĐT) + `ACCESS_TERMS` (bắt buộc) + `MARKETING` (mặc định bỏ chọn) → "Kết nối WiFi" → Grant → redirect | `leads`, `lead_submissions`, `consent_evidences`, `analytics_events` |

**Kỷ luật chống nợ kỹ thuật (R-09):** mã Fast-Spike phải đánh dấu rõ (`# SPIKE-2A`), nằm riêng thư mục `templates/portal/spike_*`, và **bị xóa** khi nhịp 2b đạt DoD (`TC-CP2-03`).

### 3.2. Nhịp 2b — Config-Driven Template Engine

`campaign_revisions.portal_flow_config` (JSONB) mô tả toàn bộ trải nghiệm Portal. Engine: (1) validate bằng JSON Schema/Pydantic khi **publish revision**; (2) render từ config tại runtime; (3) `flow_type` quyết định bộ bước (`steps`).

**Các khối (components) chuẩn:** `media` (ảnh/video/banner), `text`, `form` (field + validation), `consent` (`purpose` ∈ `ACCESS_TERMS|MARKETING`), `timer_gate` (xem ≥ `n` giây mới mở nút), `survey`, `button_connect` (hành động cấp mạng), `redirect` (đích sau khi kết nối, thuộc allowlist).

#### Schema chuẩn (rút gọn, `swm.portal_flow/1.0`)

```json
{
  "$schema": "https://json-schema.org/draft/2020-12/schema",
  "$id": "swm.portal_flow/1.0",
  "type": "object",
  "required": ["schema_version", "flow_type", "locale", "steps", "redirect_after_connect"],
  "properties": {
    "schema_version": { "const": "1.0" },
    "flow_type": { "enum": ["ads_clickthrough", "lead_form", "video_gate", "survey", "event_checkin", "agenda"] },
    "locale": { "type": "string" },
    "documents": { "type": "object", "description": "Map doc_ref -> {purpose, locale, version, text}; bất biến theo revision" },
    "steps": {
      "type": "array", "minItems": 1,
      "items": { "$ref": "#/$defs/step" }
    },
    "redirect_after_connect": { "type": "string", "format": "uri", "pattern": "^https://" }
  },
  "$defs": {
    "step": {
      "type": "object", "required": ["id", "type"],
      "properties": {
        "id": { "type": "string" },
        "type": { "enum": ["media", "text", "form", "consent", "timer_gate", "survey", "button_connect"] }
      },
      "additionalProperties": true
    }
  }
}
```

Mọi `doc_version_ref` của khối `consent` phải trỏ tới một mục trong `documents` của **cùng revision** (xem [05](./05-data-and-analytics-model.md) §2.3); các ví dụ dưới đây lược bỏ `documents` cho gọn.

Ràng buộc nghiệp vụ bổ sung (kiểm khi publish, ngoài JSON Schema): luôn có đúng một `button_connect`; có ít nhất một `consent` với `purpose=ACCESS_TERMS` nếu flow thu form; mọi `consent` `MARKETING` có `default_checked=false`; `redirect_after_connect` và URL media ∈ allowlist; **cấm script tùy ý** (chỉ component allowlist, sanitize HTML).

#### Ví dụ `SWM-DemoBasic` (`ads_clickthrough`)

```json
{
  "schema_version": "1.0",
  "flow_type": "ads_clickthrough",
  "locale": "vi-VN",
  "steps": [
    { "id": "s1", "type": "media", "asset_ref": "asset-demo-banner-01", "alt": "Banner khuyến mãi demo" },
    { "id": "s2", "type": "consent", "purpose": "ACCESS_TERMS", "doc_version_ref": "doc-terms-v1", "required": true, "mode": "implicit_on_connect" },
    { "id": "s3", "type": "button_connect", "label": "Kết nối WiFi" }
  ],
  "redirect_after_connect": "https://example.com/demo-landing"
}
```

#### Ví dụ `SWM-DemoAdvanced` (`lead_form`)

```json
{
  "schema_version": "1.0",
  "flow_type": "lead_form",
  "locale": "vi-VN",
  "steps": [
    { "id": "s1", "type": "media", "asset_ref": "asset-demo-banner-02" },
    { "id": "s2", "type": "form", "fields": [
        { "key": "full_name", "label": "Họ tên", "type": "text", "required": true, "max_len": 80 },
        { "key": "phone", "label": "Số điện thoại", "type": "phone", "required": true, "identifier": true }
    ]},
    { "id": "s3", "type": "consent", "purpose": "ACCESS_TERMS", "doc_version_ref": "doc-terms-v1", "required": true },
    { "id": "s4", "type": "consent", "purpose": "MARKETING", "doc_version_ref": "doc-mkt-v1", "required": false, "default_checked": false },
    { "id": "s5", "type": "button_connect", "label": "Kết nối WiFi" }
  ],
  "redirect_after_connect": "https://example.com/demo-landing"
}
```

#### Mẫu mở rộng (không sửa lõi Portal)

```json
{
  "schema_version": "1.0",
  "flow_type": "video_gate",
  "locale": "vi-VN",
  "steps": [
    { "id": "v1", "type": "media", "media_kind": "video", "asset_ref": "asset-demo-video-01" },
    { "id": "v2", "type": "timer_gate", "min_seconds": 15, "unlocks": "b1" },
    { "id": "b1", "type": "button_connect", "label": "Kết nối WiFi" }
  ],
  "redirect_after_connect": "https://example.com/demo-landing"
}
```

| Case Study tương lai | `flow_type` | Thành phần mới cần |
| :--- | :--- | :--- |
| WiFi Check-in Event | `event_checkin` | `form` (tên + `checkin_code`), validator mã |
| WiFi Agenda | `agenda` | `text/list` + `redirect` tới trang Agenda |
| WiFi Survey | `survey` | `survey` renderer + lưu `lead_submissions.fields` |
| WiFi Marketing Video `n` giây | `video_gate` | `timer_gate` |
| OTP / Zalo / Social Login | (bước xác thực) | `auth_step` mới (CP-ADV), gắn `leads.assurance_level=VERIFIED` |

---

## 4. Checkpoint 3 — Connect Marketing (`ADR-009`)

### 4.1. Năm module Live

| # | Module | UI (Admin) | API chính | Dữ liệu | Quy tắc |
| :-: | :--- | :--- | :--- | :--- | :--- |
| 1 | Hiệu quả Ads | Thẻ KPI + biểu đồ theo campaign/thời gian | `GET /api/v1/analytics/ads` | `analytics_events` | `CTR` theo cohort (xem `05` §5) |
| 2 | Traffic | Biểu đồ giờ/ngày, bảng Top Traffic | `GET /api/v1/analytics/traffic` | `analytics_events`, `network_sessions` | Bucket theo UTC, hiển thị theo timezone chọn |
| 3 | New vs Returning (2 tầng) | 2 biểu đồ tách bạch, nhãn tường minh | `GET /api/v1/analytics/visitors` | `portal_attempts.client_mac_hash`, `leads` | `Device Visits` ≠ `Returning Lead`; không merge theo MAC |
| 4 | Lead CRM | Bảng, lọc, mask, xuất CSV/Excel | `GET /api/v1/leads`, `POST /api/v1/leads/exports` | `leads`, `consent_evidences` | `pii.view`/`pii.export`; audit; chống formula injection |
| 5 | Campaign & KPI | CRUD campaign, đổi banner/field/link, theo dõi KPI | `*/api/v1/admin/campaigns*` | `campaigns`, `campaign_revisions` | Publish tạo revision bất biến; resolver tất định |

### 4.2. Ba module Schema/API-ready (`#6–#8`)

| # | Module | Có sẵn trong CP3 | Chưa làm |
| :-: | :--- | :--- | :--- |
| 6 | Địa lý | `locations.city_code/region_code/geo_*`; `analytics_events.location_id` snapshot; endpoint `GET /api/v1/analytics/geo` trả dữ liệu | UI bản đồ nhiều tỉnh |
| 7 | Source Campaign | `analytics_events.source_channel`; endpoint ingest ngoài `POST /api/v1/hooks/events` | Kết nối gửi Email/SMS |
| 8 | e-Voucher/Đơn hàng | Bảng `vouchers`; `integration_outbox`; webhook contract | Quản lý đơn hàng, call/shipping |

### 4.3. Resolver Campaign tất định
Thứ tự: `priority` cao hơn → độ đặc hiệu target (`AP > Group > Location (sâu hơn trước) > AllTenant`) → `activated_at` mới hơn → `campaign_id` tăng dần. Không có ứng viên → **Default Campaign**; fallback cũng lỗi → lỗi an toàn (không cấp quyền). Lịch lưu UTC, định nghĩa theo IANA timezone.

---

## 5. Đặc tả API

**Quy ước chung:** JSON UTF-8; thời gian ISO-8601 UTC; mọi response lỗi có dạng `{"error": {"code": "...", "message": "...", "correlation_id": "..."}}`; mọi request ghi nhận `X-Request-ID`. Quản trị (`/api/v1/*`) yêu cầu phiên đăng nhập + permission + Location scope phía server.

### 5.1. Portal (không xác thực quản trị, bảo vệ bằng token attempt)

| Method | Đường dẫn | Mục đích | Ghi chú |
| :-: | :--- | :--- | :--- |
| `GET` | `/portal` | Entry từ AP (query vendor) | Verify qua Adapter; tạo attempt; render |
| `POST` | `/portal/decision` | Gửi quyết định + form | CSRF + token một lần; atomic update |
| `POST` | `/portal/event` | Sự kiện client (`CLICK`, `IMPRESSION`) | Không dữ liệu form thô; dedupe `event_id` |
| `GET` | `/portal/status/{attempt_id}` | Trạng thái kết nối | Chỉ báo `Connected` khi `ACTIVE` |
| `GET` | `/healthz`, `/readyz` | Health | Không lộ chi tiết nội bộ |

### 5.2. Admin & Analytics

| Method | Đường dẫn | Permission | Mục đích |
| :-: | :--- | :--- | :--- |
| `POST` | `/api/v1/auth/login` · `/logout` · `GET /api/v1/auth/me` | — / đã xác thực | Đăng nhập/đăng xuất quản trị (`swm_admin_session` HttpOnly cookie, `swm_admin_csrf` + `X-CSRF-Token`, rate limit, MFA flag) |
| `GET/POST/PATCH` | `/api/v1/admin/locations` | `nms.view` / `nms.manage` | Inventory cây địa điểm (CRUD mềm, `row_version`) |
| `GET/POST/PATCH` | `/api/v1/admin/access-points` | `nms.view` / `nms.manage` | Inventory AP, Capability Matrix, allowlist (CRUD mềm, `row_version`) |
| `GET` | `/api/v1/admin/access-points/{id}/sessions` | `nms.view` | Phiên gần đây (`lifecycle_state` tách `observation_state`, RADIUS) |
| `GET/POST/PATCH` | `/api/v1/admin/campaigns` | `campaign.manage` | CRUD campaign |
| `POST` | `/api/v1/admin/campaigns/{id}/redirect-revision` | `campaign.manage` | Publish revision bất biến chỉ đổi `redirect_after_connect` (`CP2-0`) |
| `POST` | `/api/v1/admin/campaigns/{id}/revisions` | `campaign.manage` | Tạo/validate/publish revision |
| `GET` | `/api/v1/admin/audit-logs` | `audit.view` | Nhật ký kiểm toán đã mask (chỉ đọc) |
| `GET` | `/api/v1/analytics/ads` · `/traffic` · `/visitors` · `/geo` | `analytics.view` | KPI |
| `GET` | `/api/v1/leads` | `lead.view` (mask), `pii.view` (đầy đủ) | Danh sách Lead |
| `POST` | `/api/v1/leads/exports` · `GET /api/v1/leads/exports/{id}` | `pii.export` | Xuất dữ liệu (link TTL, audit) |
| `POST` | `/api/v1/leads/{id}/consent/withdraw` | `lead.manage` | Rút consent |

### 5.3. Hooks (Integration)

| Method | Đường dẫn | Mục đích |
| :-: | :--- | :--- |
| `POST` | `/api/v1/hooks/events` | Nhận sự kiện ngoài (`source_channel` = email/sms/zalo/other) |
| `GET/POST` | `/api/v1/hooks/subscriptions` | Quản lý đích Webhook |
| (nội bộ) | `Outbox dispatcher` | Gửi Webhook ký HMAC, retry/backoff, không PII thô |

### 5.4. Mã lỗi chuẩn

`VALIDATION` · `UNAUTHENTICATED` · `FORBIDDEN` · `NOT_FOUND` (che sự tồn tại khi sai tenant) · `CONFLICT` · `NOT_SUPPORTED` · `RATE_LIMIT` · `UNREACHABLE` · `TIMEOUT` · `ADAPTER_ERROR` · `TOKEN_EXPIRED` · `FAIL_CLOSED`.

---

## 6. Bảo mật ứng dụng

| Hạng mục | Thiết kế |
| :--- | :--- |
| **CSRF** | Token CSRF theo attempt cho `POST /portal/*`; Admin dùng cookie `swm_admin_session` + `swm_admin_csrf` (`SameSite=Strict`, `Path=/`, host-only không đặt `Domain`) và header bắt buộc `X-CSRF-Token` (double-submit) cho mọi state-changing request trừ `login` |
| **XSS/CSP** | Jinja2 autoescape; CSP chặt (`default-src 'self'`; không inline script trên Portal); sanitize HTML của khối text; allowlist component |
| **Open Redirect** | Mọi URL đích: `https://` nghiêm ngặt; tách 2 allowlist: `access_points.allowed_grant_hosts_json` (chỉ Auth Grant host) và `allowed_redirect_hosts` cấp Tenant/config (chỉ Landing host `redirect_after_connect`); không phản chiếu `url` đầu vào |
| **Rate Limiting** | Nginx + app theo IP/attempt/MAC-hash cho Portal; theo tài khoản/IP cho login quản trị |
| **Token** | `attempt_token` ngẫu nhiên ≥ 128-bit; DB chỉ lưu `token_hash` (SHA-256); TTL ngắn (mặc định 300 s) |
| **Băm MAC** | `client_mac_hash = HMAC-SHA256(tenant_salt, mac_chuẩn_hóa)`; salt/khóa theo tenant lưu ngoài repo |
| **Mã hóa PII** | AES-256-GCM (hoặc Fernet) ở tầng ứng dụng cho `name`, `contact`, `fields`; khóa trong secret manager/biến môi trường (không commit); xoay khóa có phiên bản |
| **Mask** | Giao diện mặc định mask (`09***123`); chỉ `pii.view` mới thấy đầy đủ; mọi lần xem đầy đủ/xuất ghi `audit_logs` |
| **CSV Injection** | Ô bắt đầu bằng `=`, `+`, `-`, `@`, `\t`, `\r` được prefix `'`; file tạm mã hóa; link TTL; quyền kiểm lại khi tải |
| **Quản trị** | Mật khẩu băm Argon2id; cookie `swm_admin_session` (`HttpOnly; Secure; SameSite=Strict; Path=/`; không đặt `Domain`) + CSRF double-submit (`swm_admin_csrf` + `X-CSRF-Token`); MFA TOTP đặt sau cờ `SWM_ADMIN_MFA_ENABLED` (tắt ở Lab CP2, **bắt buộc bật** trước `Test Small Size` cho platform/tenant admin); phiên có thể thu hồi (`auth_version`) |
| **Cấu hình** | Cấm giá trị mặc định cho secret ở môi trường không-dev (ứng dụng từ chối khởi động) |
| **Log** | JSON, UTC, có `request_id`/`correlation_id`; bộ lọc redaction cho SĐT/email/MAC/token; không log body form |
