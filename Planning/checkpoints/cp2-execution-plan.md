# Kế hoạch Triển khai Thực hiện Dự án — Checkpoint 2 (CP2)

| Thuộc tính | Giá trị |
| :--- | :--- |
| **Mã tài liệu** | `SWM-PLN-CP2-EXEC` |
| **Phiên bản** | `v1.1 — Approved (PO ký duyệt 2026-12-30; Pre-Batch Gate hoàn tất)` |
| **Ngày lập** | `2026-12-30` |
| **Nguồn baseline chuẩn** | [00-index.md](../00-index.md) · [01](../01-enterprise-architecture-and-roadmap.md) · [02](../02-system-architecture.md) · [03](../03-system-design-document.md) · [04](../04-hardware-abstraction-and-adapter-spec.md) · [05](../05-data-and-analytics-model.md) · [06](../06-lab-test-matrix-and-acceptance.md) · [07](../07-snapshot-rollback-and-recovery-strategy.md) · [08](../08-architecture-decision-records.md) · [09](../09-risks-assumptions-and-open-items.md) |
| **Quyết định nền** | `B2` / `ADR-008`, `ADR-010..012`, **`ADR-013 (Accepted — 2026-12-30)`** |
| **Cổng dừng & Phê duyệt** | **PO / Researcher** — Reviewer duy nhất ([00-index.md](../00-index.md) §5.3, [06](../06-lab-test-matrix-and-acceptance.md) §6.2) |

> **Progress Summary:** `Tổng số task: 18` | `Done: 9 (CP2-01..09)` | `In Progress: 0` | `Todo: 9` | `Trạng thái: IN PROGRESS (2026-12-30) — Pre-CP2 Golden Snapshot S1..S4 đã xác nhận ngoài repo; Chặng CP2-0 NMS (Batch 1–3: CP2-01..09) hoàn tất 9/18 & TC-CP2-11..13 PASS trên VM_Lab + AP22 thật (reconcile_logs.py 3/3, max_drift 0.000s); sẵn sàng chờ PO xác nhận mở Batch 4 (CP2-a: CP2-10..12)`
>
> **Nguyên tắc vệ sinh bảo mật:** Tài liệu này chỉ sử dụng placeholder chuẩn (`<lab-ip>`, `<ap22-mgmt-ip>`, `<portal-domain>`, `<admin-domain>`, `<admin-lan-cidr>`, `<guest-vlan-id>`, `A8:BA:25:XX:XX:XX`, `09***123`, `captive-2022.aio.cloudauth.net`, `https://example.com/demo-landing`). Tuyệt đối **không** ghi `.env`, mật khẩu, API key, shared secret RADIUS, token, khóa mã hóa, PII hay IP/MAC/VLAN/hostname/Serial nội bộ thật.

---

## 1. Tổng quan Phạm vi Checkpoint 2 (CP2) & 3 Chặng Thực thi

Checkpoint 2 được tổ chức thành **3 chặng nối tiếp**: **`CP2-0` (Dashboard quản trị AP — NMS, 3 đợt ngắn) → `CP2-a` (Fast-Spike HTML + Lead/Consent) → `CP2-b` (Config-Driven Template Engine)**, kéo sớm module NMS và khung `admin-ui/` từ CP3 lên đầu CP2 để hỗ trợ quản trị thiết bị, kiểm chứng capability trung thực và sửa redirect đích từ xa an toàn trước khi mở rộng trải nghiệm Portal.

### 1.1. Tám quyết định đã chốt từ phiên phản biện `Grill-Me` (`2026-12-30`)

| Mã | Chủ đề | Quyết định đã chốt (PO Approved) |
| :--- | :--- | :--- |
| **`Q1-A`** | Thứ tự migration Alembic | Tách additive: `m001_cp1_foundation` (Done) → `m002_cp2_auth_rbac` (`users`, `roles`, `memberships` ở `CP2-0`) → `m003_cp2_lead_consent` (`leads`, `lead_submissions`, `consent_evidences` ở `CP2-a`) → `m004_cp3_admin_analytics` (`vouchers`, `integration_outbox`, materialized views ở `CP3`). Mọi migration giữ `downgrade()` đã kiểm thử. |
| **`Q2-Default`** | Auth & RBAC tối thiểu (`CP2-0`) | `HttpOnly + Secure + SameSite=Strict` cookie + CSRF double-submit header + kiểm `auth_version` server-side + Argon2id + login rate limit. Quyền tối thiểu: `nms.view`, `nms.manage`, `campaign.manage`, `audit.view` (lọc `tenant_id` & `location_scope` phía server). MFA TOTP đặt sau feature flag (`SWM_ADMIN_MFA_ENABLED=false` ở Lab CP2; bắt buộc trước `Test Small Size`). |
| **`Q3-Default`** | CRUD mềm & trạng thái AP/RADIUS | Soft CRUD (Create/Read/Update với `row_version` trả `409 CONFLICT` + Archive/Retire; cấm xóa cứng) cho cây `Location` và `access_points`. Tách bạch `ap.health_state` (`UNKNOWN` trên AP22 do `fetch_telemetry = UNKNOWN`) + `ap.last_observed_at` (RADIUS) với bảng `network_sessions` (`lifecycle_state` vs `observation_state`; ngưỡng `STALE` qua `SWM_SESSION_STALE_SECONDS`, mặc định `960s` > `Session-Timeout 900s`). |
| **`Q4-Default`** | Remote Redirect & 2 Allowlist | Sửa từ xa `redirect_after_connect` qua dịch vụ `cms` để publish `campaign_revision` mới bất biến (`revision_no + 1`, clone `portal_flow_config`, cập nhật `campaigns.active_revision_id` kèm `row_version`, ghi `audit_logs`). Tách rạch ròi 2 allowlist `https://`: `access_points.allowed_grant_hosts_json` (chỉ Auth Grant host) và allowlist riêng cho `redirect_after_connect` (Landing host). |
| **`Q5-Default`** | Snapshot modal & Runbook Tier 2 | Modal xác nhận có checkbox nhắc kiểm tra Snapshot `S1`/`S4` + ô nhập `snapshot_ref` (tùy chọn) ghi vào `audit_logs.detail` khi lưu thay đổi nhạy cảm. Khóa/ẩn toàn bộ nút Tier 2 hoàn toàn dựa trên `capability_profile_json` từ API (`0` dòng `if vendor === ...`), kèm ngăn kéo (drawer) Runbook thủ công ([07](../07-snapshot-rollback-and-recovery-strategy.md) §3.1). |
| **`Q6-Default`** | Cô lập Edge `admin-ui` khỏi Guest SSID | Tách server block Nginx riêng (`infra/nginx/templates/admin.conf.template`) trên `ADMIN_DOMAIN` / `ADMIN_HTTPS_PORT` (không nằm trong `Allowed Domains` của AP22) + IP allowlist (`allow <admin-lan-cidr>; deny <ap22-mgmt-ip>; deny all;`) + UFW chặn lưu lượng từ `<ap22-mgmt-ip>`. Giữ nguyên `portal.conf.template` chỉ phục vụ `/portal*` (trả `404`/`403` cho `/admin*`, `/api/v1/*`). |
| **`Q7-Default`** | Container `admin-ui/` & CI tĩnh | `Node 22 LTS` + `npm` + Next.js App Router + TypeScript + Tailwind CSS, chế độ `output: 'standalone'`, giới hạn `512m` RAM / `1.0` CPU, `TZ=Etc/UTC`, chỉ gắn mạng nội bộ `swm_internal` (không expose port trực tiếp ra host). Mở rộng CI: `eslint`, `tsc --noEmit`, `next build`, và quét `INV-5` trên `admin-ui/src/`. |
| **`Q8-Default`** | Cấu trúc CP2, Test & ADR | Chia CP2 thành `CP2-0 → CP2-a → CP2-b`; giữ nguyên `TC-CP2-01..10`, bổ sung `TC-CP2-11..13` tại [06](../06-lab-test-matrix-and-acceptance.md) §3 & §6.2; cập nhật DoD CP2 tại [01](../01-enterprise-architecture-and-roadmap.md) §4.2; ghi nhận `ADR-013` (đã nâng `Accepted` ngày `2026-12-30`) tại [08](../08-architecture-decision-records.md). |

### 1.2. Definition of Done (DoD — CP2)

1. **`CP2-0` — Dashboard AP NMS:** `admin-ui/` tách biệt Guest SSID (`TC-CP2-11`); Auth/RBAC (`m002_cp2_auth_rbac`); CRUD mềm Location/AP có `row_version` (`409`); Capability Matrix trung thực (AP22 Tier 2 `UNSUPPORTED` + Runbook, `0` vendor branching ở backend & frontend); tách `lifecycle_state` vs `observation_state` từ RADIUS (`TC-CP2-12`); sửa từ xa `redirect_after_connect` sinh revision bất biến + tách 2 allowlist `https://` + `audit_logs` + nhắc Snapshot `S1`/`S4` (`TC-CP2-13`).
2. **Nhịp `CP2-a`:** `SWM-DemoBasic` và `SWM-DemoAdvanced` chạy thật trên AP22 `3/3` OS (Fast-Spike HTML `# SPIKE-2A`, `TC-CP2-01..02`).
3. **Nhịp `CP2-b`:** Hợp nhất vào Config-Driven Template Engine đọc `campaign_revisions.portal_flow_config`, xóa sạch `# SPIKE-2A`, thêm flow mẫu mới (`video_gate` hoặc `survey`) không sửa lõi Portal (`TC-CP2-03`, `TC-CP2-10`).
4. **Lead, Consent & Privacy (`INV-4`):** `ACCESS_TERMS` tách `MARKETING` (mặc định bỏ chọn); PII mã hóa at-rest; `0` PII thô trong log/`analytics_events` (`TC-CP2-04..07`).
5. **Control/Data Separation & AppSec (`INV-1`, `INV-2`):** Submit form trước khi có xác nhận Data Plane không đánh dấu phiên `ACTIVE`; chặn Open Redirect, CSRF, XSS, Tenant spoof, Enumeration (`TC-CP2-08..09`).

### 1.3. Bảo toàn 5 Bất biến & Non-Goals của `CP2-0`

- **5 Bất biến (`INV-1..5`, [02](../02-system-architecture.md) §2):** Tách Control/Data Plane (`INV-1`), Zero-Trust & Fail-Closed (`INV-2`), Capability Truth (`INV-3`), Privacy-by-Design & Redaction 7/7 (`INV-4`), Vendor-Agnostic Core `0` `if vendor == ...` ở cả backend và frontend (`INV-5`).
- **Non-Goals của `CP2-0` (giữ gọn phạm vi, để lại CP3):** Không dựng biểu đồ Analytics/KPI (`Impression`, `Click`, `CTR`, Traffic, New vs Returning); không dựng Lead CRM / Export CSV UI; không dựng full Campaign Builder (editor banner/form/lịch); không dựng UI `#6–#8` (Địa lý, Source Campaign, e-Voucher/Đơn hàng); không giả lập thao tác Tier 2 trên AP22.

---

## 2. Đặc tả Chặng `CP2-0` — Dashboard Quản trị AP (NMS, 3 Đợt ngắn)

### 2.0. Hợp đồng Giao tiếp Batch 1 đã khóa (Locked Interface Contract — `CP2-01..03`)

Ba thông số giao tiếp dưới đây đã được **khóa** trước khi mở Batch 1 để `backend` (`CP2-01`), `admin-ui` (`CP2-02`) và `infra`/Nginx (`CP2-03`) khớp 100%, không mâu thuẫn:

| Thông số | Đặc tả đã khóa | Ràng buộc Fail-Closed (`INV-2`, `INV-4`) |
| :--- | :--- | :--- |
| **1. Đường dẫn API Auth** | Same-origin qua Nginx Admin (`admin.conf.template` → `http://backend:8000`): `POST /api/v1/auth/login`, `POST /api/v1/auth/logout`, `GET /api/v1/auth/me` | `portal.conf.template` (port `443`) giữ nguyên trả `404`/`403` cho `/api/v1/*` và `/admin*` |
| **2. Cookie & CSRF Header** | Session cookie `swm_admin_session` (`HttpOnly; Secure; SameSite=Strict; Path=/`; host-only); CSRF cookie `swm_admin_csrf` (`HttpOnly=false; Secure; SameSite=Strict; Path=/`; host-only); Header `X-CSRF-Token` | So sánh hằng thời gian `hmac.compare_digest` giữa `X-CSRF-Token` và `swm_admin_csrf` kèm xác thực chữ ký gắn phiên; sai/thiếu trả `403 FORBIDDEN` |
| **3. Port & Network `admin-ui`** | Container `admin-ui` (`output: 'standalone'`, non-root, `TZ=Etc/UTC`, `512m` RAM / `1.0` CPU) listen **`PORT=3000`**, gắn duy nhất **`swm_internal`**, không `ports:` ra host | Proxy qua Nginx `${NGINX_BIND_ADDRESS:-0.0.0.0}:${ADMIN_HTTPS_PORT:-8443}:8443` (`${ADMIN_DOMAIN}` ngoài Walled Garden AP22) + IP allowlist + UFW/`DOCKER-USER` |

- **(1) Hợp đồng API Auth:**
  - `POST /api/v1/auth/login`: Unauthenticated, JSON `{"email", "password"}` (MFA TOTP sau cờ `SWM_ADMIN_MFA_ENABLED=false` ở Lab CP2), rate-limited theo IP + email chuẩn hóa, lỗi chung `401 UNAUTHENTICATED` chống enumeration; thành công `200 OK` cấp cặp cookie `swm_admin_session` + `swm_admin_csrf` và trả hồ sơ phiên (`user_id`, `email`, `display_name`, `tenant_id`, `roles`, `permissions`, `location_scope`, `mfa_required`).
  - `POST /api/v1/auth/logout`: Yêu cầu cookie `swm_admin_session` + header `X-CSRF-Token`; thu hồi phiên phía server (kiểm/tăng `auth_version` hoặc vô hiệu phiên), xóa cả 2 cookie (`Max-Age=0`), ghi `audit_logs`, trả `204 No Content`.
  - `GET /api/v1/auth/me`: Yêu cầu cookie `swm_admin_session` (phương thức `GET` không cần `X-CSRF-Token`); xác thực chữ ký + `users.auth_version` + `memberships.auth_version` + `status=ACTIVE` phía server (bỏ qua mọi `tenant_id` từ client), trả `200 OK` bối cảnh phiên hiện hành hoặc `401`/`403`.
- **(2) Hợp đồng Cookie & CSRF Double-Submit:**
  - **`swm_admin_session`**: `HttpOnly=true`; `Secure=true` (bắt buộc ngoài `dev`/`ci`); `SameSite=Strict`; `Path=/`; **không đặt `Domain`** (host-only cookie, chống cookie tossing từ `<portal-domain>`); `Max-Age` = `SWM_ADMIN_SESSION_TTL_SECONDS` (mặc định `28800`s = 8h); giá trị ký bằng `SWM_APP_SECRET_KEY` gắn `(user_id, tenant_id, auth_version, exp, jti)`, không chứa PII/mật khẩu.
  - **`swm_admin_csrf`**: `HttpOnly=false` (để `admin-ui` đọc và đính kèm header); `Secure=true` (bắt buộc ngoài `dev`/`ci`); `SameSite=Strict`; `Path=/`; **không đặt `Domain`**; `Max-Age` đồng bộ phiên; giá trị token `≥ 128-bit` ký HMAC gắn phiên bằng `SWM_CSRF_SECRET_KEY`.
  - **`X-CSRF-Token`**: Bắt buộc trên mọi state-changing request (`POST`, `PUT`, `PATCH`, `DELETE`) tới `/api/v1/*` (trừ `POST /api/v1/auth/login`).
- **(3) Hợp đồng Port, Network & Cô lập Edge `admin-ui`:**
  - Healthcheck nội bộ `admin-ui`: `GET http://127.0.0.1:3000/api/health` (`200 OK`); server listen `HOSTNAME=0.0.0.0`, `PORT=3000`.
  - Gọi API: Browser gọi relative same-origin `/api/v1/*`; Server-side calls (nếu dùng) gọi `INTERNAL_API_BASE_URL=http://backend:8000` qua `swm_internal`.
  - Edge Nginx (`infra/nginx/templates/admin.conf.template`): Khai báo `listen 8443 ssl default_server; ssl_reject_handshake on;` và `server_name ${ADMIN_DOMAIN};`; cập nhật `NGINX_ENVSUBST_FILTER` trong `CP2-03` để thay `PORTAL_DOMAIN|ADMIN_DOMAIN|ADMIN_HTTPS_PORT|ADMIN_LAN_CIDR|AP22_MGMT_IP`; proxy `/api/v1/*` → `http://swm_backend` (`backend:8000`), `/` → `http://swm_admin_ui` (`admin-ui:3000`), chặn `/internal/*` (`403`).
  - Tách biệt hoàn toàn khỏi Walled Garden AP22: `<admin-domain>` và cổng `8443/tcp` **tuyệt đối không** nằm trong `Allowed Domains` của AP22; bảo vệ 2 lớp bằng Nginx IP allowlist (`allow <admin-lan-cidr>; deny <ap22-mgmt-ip>; deny all;`) + UFW & `DOCKER-USER` chặn `<ap22-mgmt-ip>` và drop mặc định tới `8443/tcp`.

### 2.1. Đợt 1 — Khung `admin-ui/`, Auth/RBAC & Cô lập Edge

- **DB (`m002_cp2_auth_rbac`):** Tạo `users`, `roles`, `memberships` (additive, có `downgrade()`), seed 1 tài khoản Lab Admin (mật khẩu nạp qua biến môi trường/secret ngoài repo, cấm hardcode) và 2 role cơ bản (`tenant_admin`, `nms_operator`).
- **Auth & Session:** `POST /api/v1/auth/login`, `POST /api/v1/auth/logout`, `GET /api/v1/auth/me`; mật khẩu băm `Argon2id`; cookie `HttpOnly + Secure + SameSite=Strict`; CSRF double-submit header; kiểm `auth_version` server-side để thu hồi phiên tức thời; rate limit đăng nhập + thông báo lỗi chung chống enumeration. MFA TOTP đặt sau cờ `SWM_ADMIN_MFA_ENABLED` (`false` ở Lab CP2; bắt buộc `true` trước `Test Small Size`).
- **RBAC:** `nms.view`, `nms.manage`, `campaign.manage`, `audit.view`; mọi query ràng buộc `tenant_id` và `location_scope` phía server (bỏ qua mọi `tenant_id` từ client).
- **Frontend (`admin-ui/`):** Next.js App Router + TypeScript + Tailwind CSS (`Node 22 LTS`, `npm`, `output: 'standalone'`), không dùng `Recharts`/`ECharts` ở CP2; container gắn duy nhất mạng `swm_internal` (`512m` RAM, `1.0` CPU, `TZ=Etc/UTC`).
- **Cô lập Edge (đáp ứng `A-LAB-01` chế độ `AP-NAT + Restricted`):** Thêm `infra/nginx/templates/admin.conf.template` chạy trên `ADMIN_DOMAIN` / `ADMIN_HTTPS_PORT` (ví dụ `<admin-domain>:443` hoặc `<lab-ip>:8443`, tuyệt đối **không** thêm vào `Allowed Domains` trên AP22) kèm `allow <admin-lan-cidr>; deny <ap22-mgmt-ip>; deny all;` và quy tắc UFW chặn `<ap22-mgmt-ip>` tới port quản trị. Giữ nguyên `portal.conf.template` chỉ phục vụ `/portal*` (trả `404`/`403` cho `/admin*`, `/api/v1/*`).
- **CI tĩnh:** Mở rộng pipeline với `eslint`, `tsc --noEmit`, `next build`, và quét `INV-5` (`0` vendor branching) trên `admin-ui/src/`.

### 2.2. Đợt 2 — Inventory, Capability Matrix & RADIUS Observation

- **Soft CRUD Location (`SITE → BUILDING → FLOOR → ZONE`):** Create/Read/Update với `row_version` optimistic lock (`409 CONFLICT` khi ghi đè) + Archive (`ARCHIVED`), cấm xóa cứng (`DELETE`), cấm vòng lặp `parent_id`, các cột Geo (`#6`) ẩn hoặc optional.
- **Soft CRUD Access Points:** Create/Read/Update với `row_version` + Retire/Maintenance (`RETIRED`/`MAINTENANCE`/`INACTIVE`/`ACTIVE`), cấm xóa cứng; `vendor_code` chọn từ `AdapterRegistry` (`hpe_instant_on`, ...), hiển thị/sửa `model_code`, `ap_identifier`, `ssid_map`, `location_id`, `status`; mask `ap_mac_hash`/ẩn MAC thô, tuyệt đối không hiển thị RADIUS shared secret.
- **Capability Matrix & Runbook:** Hiển thị trạng thái `SUPPORTED / UNSUPPORTED / UNKNOWN` đọc từ `capability_profile_json` API; toàn bộ nút Tier 2 (`Provision`, `Readback`, `Disconnect`, `Apply Policy`) bị khóa/ẩn theo capability (`0` logic tên hãng trên UI) kèm drawer hướng dẫn Runbook thủ công ([07](../07-snapshot-rollback-and-recovery-strategy.md) §3.1).
- **Observation Truthfulness (`INV-1`, `INV-3`):** Trên trang chi tiết AP hiển thị 2 khối tách bạch:
  1. `ap.health_state` (trung thực `UNKNOWN` trên AP22 kèm tooltip `fetch_telemetry = UNKNOWN`) + `ap.last_observed_at` lấy từ sự kiện RADIUS Accounting mới nhất.
  2. Bảng phiên gần đây từ `network_sessions` tách rõ cột `lifecycle_state` (`PENDING/ACTIVE/ENDED/FAILED`) và `observation_state` (`FRESH/STALE/UNKNOWN`; chuyển `STALE` khi phiên `ACTIVE` quá `SWM_SESSION_STALE_SECONDS`, mặc định `960s` > `Session-Timeout 900s`, mà không nhận `Interim-Update`/`Stop`).

### 2.3. Đợt 3 — Remote Post-Connect Redirect, Dual Allowlist & Audit

- **Sửa `redirect_after_connect` từ xa:** Form chỉnh URL đích sau kết nối (và chọn binding SSID ↔ Campaign có sẵn) trên Dashboard AP gọi dịch vụ `cms` (`POST /api/v1/admin/campaigns/{id}/redirect-revision`) để **publish `campaign_revision` mới bất biến** (`revision_no + 1`, clone `portal_flow_config` hiện hành, chỉ thay `redirect_after_connect`, cập nhật `campaigns.active_revision_id` kèm `row_version`, kiểm `409 CONFLICT`). Không chỉnh sửa banner/form/lịch ở `CP2-0`.
- **Tách 2 Allowlist `https://` (`INV-2`):**
  1. `access_points.allowed_grant_hosts_json`: **chỉ** chứa Auth Grant host (ví dụ `captive-2022.aio.cloudauth.net`).
  2. `allowed_redirect_hosts` (cấp Tenant/config): **chỉ** chứa Landing host cho `redirect_after_connect` (ví dụ `example.com`). Cả 2 từ chối `http://`, IP trần/host ngoài allowlist và ghi `audit_logs` khi thay đổi.
- **Audit & Snapshot Reminder:** Ghi `audit_logs` (append-only, đã mask) cho mọi thao tác thêm/sửa AP, Location, Allowlist, Redirect Revision và đăng nhập quản trị. Khi lưu thay đổi nhạy cảm (`allowed_grant_hosts_json`, `allowed_redirect_hosts`, `ssid_map`, `status` AP, `redirect_after_connect`), hiển thị modal xác nhận có checkbox nhắc Snapshot `S1`/`S4` + ô `snapshot_ref` (tùy chọn) ghi thẳng vào `audit_logs.detail`.

---

## 3. Chặng `CP2-a` & `CP2-b` — Dual-Track Portal (`ADR-008`)

- **Chặng `CP2-a` (Fast-Spike HTML + Lead/Consent):**
  - Chạy migration `m003_cp2_lead_consent` (`leads`, `lead_submissions`, `consent_evidences` + trigger append-only cấm `UPDATE`/`DELETE`, có `downgrade()`).
  - Hiện thực module `lead` (mã hóa AES-256-GCM/Fernet ở tầng ứng dụng cho `name_enc`, `contact_enc`, `fields_enc`; `identifier_hash` bằng HMAC theo tenant; mask mặc định `09***123`; tách `ACCESS_TERMS` bắt buộc khỏi `MARKETING` mặc định bỏ chọn).
  - Dựng `SWM-DemoBasic` và `SWM-DemoAdvanced` (`# SPIKE-2A`, đặt trong `backend/src/swm/templates/portal/spike_*`), kiểm chứng trên AP22 thật `3/3` OS (`TC-CP2-01..02`, `04..09`).
- **Chặng `CP2-b` (Config-Driven Template Engine):**
  - Hiện thực validator JSON Schema / Pydantic v2 cho `swm.portal_flow/1.0` ([03](../03-system-design-document.md) §3.2) và renderer động trong `delivery`/`cms` (các khối `media`, `text`, `form`, `consent`, `timer_gate`, `survey`, `button_connect`, `redirect`, cấm script tùy ý).
  - Chuyển cả 2 demo sang đọc từ `campaign_revisions.portal_flow_config`, **xóa toàn bộ** file/mã `# SPIKE-2A` (`R-09`, `TC-CP2-03`).
  - Chứng minh khả năng mở rộng bằng cách thêm 1 flow mẫu (`video_gate` hoặc `survey`) chỉ qua cấu hình DB, `0` dòng sửa mã lõi Portal (`TC-CP2-10`).
  - Chạy hồi quy đầy đủ `TC-CP2-01..13` trên AP22 `3/3` OS, đối soát log `UTC ±5s`, quét Redaction 7/7, lập `Planning/checkpoints/cp2-acceptance-packet.md` và dừng tại cổng PO Sign-off ([06](../06-lab-test-matrix-and-acceptance.md) §6.2).

---

## 4. Kế hoạch Phân rã Batch & Task (`CP2-01..CP2-18` — 6 Batch × 3 Task)

> Mỗi task chỉ định rõ **write-owner** duy nhất theo [AGENTS.md](../../AGENTS.md) §4.1. Trong cùng một Batch, 3 task sở hữu bề mặt file độc lập 100%.

### Batch 1 — `CP2-0` Đợt 1: Nền tảng Auth/RBAC, `admin-ui/` & Cô lập Edge *(Done — 2026-12-30)*

| ID | Write-Owner | Nội dung & Đầu ra cụ thể | Phạm vi sở hữu (Độc lập) | Tiêu chí `Done` & Ánh xạ |
| :--- | :--- | :--- | :--- | :--- |
| **CP2-01** | `agency-backend-architect` / `agency-database-optimizer` | Migration `m002_cp2_auth_rbac` (`users`, `roles`, `memberships` + `downgrade()` + seed Lab Admin/roles từ env); Argon2id, HttpOnly Secure Cookie (`SameSite=Strict`), CSRF double-submit, `auth_version`, login rate limit, MFA flag, RBAC middleware; API `/api/v1/auth/{login,logout,me}`. | `backend/alembic/versions/m002_cp2_auth_rbac.py`, `backend/src/swm/db/**`, `backend/src/swm/core/auth*`, `backend/src/swm/api/v1/auth.py` | `upgrade → downgrade → upgrade` pass; unit test cookie/CSRF/rate-limit/RBAC pass. (`Q1-A`, `Q2-Default`) |
| **CP2-02** | `agency-frontend-developer` | Khởi tạo `admin-ui/` (`Node 22 LTS`, `npm`, Next.js App Router, TypeScript, Tailwind, `output: 'standalone'`), `Dockerfile`, trang Login, App Shell & guard route, client gọi API kèm CSRF header. Cấu hình `eslint`, `tsc --noEmit`, `next build` trong CI. | `admin-ui/**`, `.github/workflows/ci.yml` | Build standalone pass; `eslint` + `tsc --noEmit` `0` lỗi; `0` biểu đồ CP3. (`Q7-Default`, `ADR-012`) |
| **CP2-03** | `agency-network-engineer` / `agency-devops-automator` | Thêm `infra/nginx/templates/admin.conf.template` (vhost/port riêng ngoài Walled Garden AP22, IP allowlist chặn `<ap22-mgmt-ip>`), cập nhật `infra/docker-compose.yml` thêm service `admin-ui` (`512m` RAM, `swm_internal` only, `TZ=Etc/UTC`), cập nhật UFW template & `.env.example` placeholder. | `infra/nginx/templates/admin.conf.template`, `infra/docker-compose.yml`, `infra/.env.example`, `infra/host-network/**` | `docker compose config -q` pass; `nginx -t` pass; `portal.conf.template` giữ nguyên phạm vi `/portal*`. (`Q6-Default`, `Q7-Default`) |

### Batch 2 — `CP2-0` Đợt 2: Inventory, Capability Matrix & RADIUS Observation *(Done — 2026-12-30)*

| ID | Write-Owner | Nội dung & Đầu ra cụ thể | Phạm vi sở hữu (Độc lập) | Tiêu chí `Done` & Ánh xạ |
| :--- | :--- | :--- | :--- | :--- |
| **CP2-04** | `agency-backend-architect` | API NMS CRUD mềm `Location` & `AccessPoint` (`row_version` optimistic lock → `409 CONFLICT`, Archive/Retire, cấm `DELETE`), expose `capability_profile_json` từ `AdapterRegistry`, API `GET /api/v1/admin/access-points/{id}/sessions` tách `lifecycle_state` vs `observation_state` (`SWM_SESSION_STALE_SECONDS=960`). | `backend/src/swm/modules/nms/**`, `backend/src/swm/api/v1/admin_nms.py` | Filter `tenant_id` & `location_scope` phía server; không trả secret/MAC thô; AP22 `health_state` giữ `UNKNOWN`. (`Q3-Default`, `INV-1`, `INV-3`) |
| **CP2-05** | `agency-frontend-developer` | Trang cây `Location`, danh sách & chi tiết `AccessPoint` (form soft CRUD + `row_version`), bảng Capability Matrix (`SUPPORTED`/`UNSUPPORTED`/`UNKNOWN`), khóa/ẩn nút Tier 2 + drawer Runbook thủ công ([07](../07-snapshot-rollback-and-recovery-strategy.md) §3.1), bảng phiên gần đây tách `lifecycle_state` / `observation_state` + `last_observed_at`. | `admin-ui/src/app/(protected)/locations/**`, `admin-ui/src/app/(protected)/access-points/**`, `admin-ui/src/components/nms/**` | `0` `if vendor === ...` trong `admin-ui/src/`; `tsc`/`eslint`/`build` pass. (`Q3-Default`, `Q5-Default`, `INV-5`) |
| **CP2-06** | `agency-api-tester` | Bộ test tự động API/contract/security cho Đợt 1–2: Auth cookie/CSRF, RBAC `403`, IDOR chéo tenant, optimistic lock `409`, AP22 Tier 2 `UNSUPPORTED`, `observation_state` `FRESH/STALE/UNKNOWN`, mở rộng quét `INV-5` cho `admin-ui/src/`. | `tests/unit/test_auth_rbac.py`, `tests/integration/test_nms_inventory_api.py`, `infra/scripts/check_zero_vendor_branching.py`, `admin-ui/scripts/check-zero-vendor-branching.mjs` | Toàn bộ test pass; quét `INV-5` báo `0` phát hiện ở cả backend và `admin-ui/src/`. (`TC-CP2-11`, `TC-CP2-12`) |

### Batch 3 — `CP2-0` Đợt 3: Remote Redirect, Dual Allowlist, Audit & Gate giữa chặng *(Done — 2026-12-30)*

| ID | Write-Owner | Nội dung & Đầu ra cụ thể | Phạm vi sở hữu (Độc lập) | Tiêu chí `Done` & Ánh xạ |
| :--- | :--- | :--- | :--- | :--- |
| **CP2-07** | `agency-backend-architect` | API `POST /api/v1/admin/campaigns/{id}/redirect-revision` (publish `campaign_revision` mới bất biến qua `cms`, check `campaigns.row_version`), tách validator 2 allowlist `https://` (`allowed_grant_hosts_json` vs `allowed_redirect_hosts`), API `GET /api/v1/admin/audit-logs` (`audit.view`, đã mask, nhận `snapshot_ref`). | `backend/src/swm/modules/cms/**`, `backend/src/swm/api/v1/admin_campaigns.py`, `backend/src/swm/api/v1/admin_audit.py` | Unit/API test: revision cũ bất biến; chặn `http://`/Open Redirect ở cả 2 allowlist; ghi `audit_logs` đầy đủ. (`Q4-Default`, `INV-2`) |
| **CP2-08** | `agency-frontend-developer` | Form sửa `redirect_after_connect` & binding SSID ↔ Campaign có sẵn; UI quản lý 2 allowlist tách nhãn rõ ràng; modal xác nhận Snapshot `S1`/`S4` + ô `snapshot_ref` (tùy chọn); trang xem `audit_logs` (chỉ đọc, đã mask). | `admin-ui/src/app/(protected)/redirects/**`, `admin-ui/src/app/(protected)/audit-logs/**`, `admin-ui/src/components/common/SnapshotConfirmModal.tsx` | Build pass; không có editor banner/form CP3; mọi thay đổi nhạy cảm qua modal Snapshot. (`Q4-Default`, `Q5-Default`) |
| **CP2-09** | `agency-evidence-collector` / `agency-network-engineer` | Chụp Snapshot `S1..S4` trước/sau triển khai `CP2-0`; kiểm chứng live `TC-CP2-11..13` trên AP22 thật và probe từ Guest SSID chứng minh bị chặn 100% tới Admin vhost/port & `/api/v1/*`. | Biên bản bằng chứng ngoài repo (đã Redaction 7/7) | `TC-CP2-11..13` PASS trên môi trường Lab thật; guest probe `100%` blocked. (`TC-CP2-11..13`, `INV-2`) |

### Batch 4 — `CP2-a`: Schema Lead/Consent, Fast-Spike HTML & Kiểm thử Bảo mật

| ID | Write-Owner | Nội dung & Đầu ra cụ thể | Phạm vi sở hữu (Độc lập) | Tiêu chí `Done` & Ánh xạ |
| :--- | :--- | :--- | :--- | :--- |
| **CP2-10** | `agency-backend-architect` / `agency-privacy-engineer` | Migration `m003_cp2_lead_consent` (`leads`, `lead_submissions`, `consent_evidences` + trigger append-only + `downgrade()`); hiện thực module `lead` (mã hóa `*_enc`, `identifier_hash`, mask `09***123`, consent tách `ACCESS_TERMS`/`MARKETING`, cấm merge theo MAC). | `backend/alembic/versions/m003_cp2_lead_consent.py`, `backend/src/swm/modules/lead/**`, `backend/src/swm/db/models_lead.py` | `upgrade → downgrade → upgrade` pass; trigger chặn `UPDATE`/`DELETE` trên `consent_evidences`. (`Q1-A`, `ADR-004`, `ADR-005`) |
| **CP2-11** | `agency-frontend-developer` / `agency-backend-architect` | Dựng 2 template Fast-Spike `# SPIKE-2A` (`SWM-DemoBasic`, `SWM-DemoAdvanced` trong `templates/portal/spike_*`) + nối `POST /portal/decision` lưu Lead/Consent & tách `PENDING` ≠ `ACTIVE` (`INV-1`). Portal giữ SSR nhẹ `≤ 150 KB` (`ADR-012`). | `backend/src/swm/templates/portal/spike_basic/**`, `backend/src/swm/templates/portal/spike_advanced/**`, `backend/src/swm/api/portal.py`, `backend/src/swm/modules/delivery/**` | Cả 2 demo render sạch, `MARKETING` mặc định bỏ chọn, từ chối `MARKETING` vẫn cấp quyền. (`ADR-008`, `ADR-012`) |
| **CP2-12** | `agency-api-tester` / `agency-privacy-engineer` | Bộ test tự động cho `TC-CP2-04..09`: tách Consent, PII mã hóa at-rest, `0` PII trong `analytics_events`/log, Open Redirect/CSRF/XSS, Tenant spoof, Rate limit, Enumeration. | `tests/integration/test_lead_consent_privacy.py`, `tests/integration/test_portal_appsec_cp2.py` | Toàn bộ test `TC-CP2-04..09` pass nội bộ. (`INV-2`, `INV-4`) |

### Batch 5 — `CP2-a` Hardware Gate & `CP2-b` Config-Driven Template Engine

| ID | Write-Owner | Nội dung & Đầu ra cụ thể | Phạm vi sở hữu (Độc lập) | Tiêu chí `Done` & Ánh xạ |
| :--- | :--- | :--- | :--- | :--- |
| **CP2-13** | `agency-evidence-collector` | Chạy kiểm chứng phần cứng thật `SWM-DemoBasic` & `SWM-DemoAdvanced` trên AP22 `3/3` OS (`iOS`, `Android`, `Windows`), xác minh submit form trước RADIUS `Start` không chuyển `ACTIVE`. | Biên bản bằng chứng ngoài repo (đã Redaction 7/7) | `TC-CP2-01..02` PASS `3/3` OS trên AP22 thật. (`INV-1`, `TC-CP2-01..02`) |
| **CP2-14** | `agency-backend-architect` | Hiện thực JSON Schema / Pydantic v2 validator (`swm.portal_flow/1.0`, [03](../03-system-design-document.md) §3.2) khi publish revision + Config-Driven Template Engine renderer (`media`, `text`, `form`, `consent`, `timer_gate`, `survey`, `button_connect`, `redirect`; cấm script tùy ý; sanitize HTML). | `backend/src/swm/modules/cms/flow_schema.py`, `backend/src/swm/modules/delivery/flow_engine.py`, `backend/src/swm/templates/portal/flow_engine/**` | Unit test validate toàn bộ ràng buộc nghiệp vụ & từ chối script/non-https. (`ADR-008`, `03 §3.2`) |
| **CP2-15** | `agency-backend-architect` / `agency-frontend-developer` | Chuyển `SWM-DemoBasic` và `SWM-DemoAdvanced` sang đọc `campaign_revisions.portal_flow_config`, **xóa toàn bộ** `spike_*` & `# SPIKE-2A`; nạp thêm 1 flow mẫu (`video_gate` hoặc `survey`) chỉ qua DB, `0` dòng sửa mã lõi Portal. | `backend/src/swm/templates/portal/**` (xóa `spike_*`), `backend/src/swm/db/seed_cp2.py`, `tests/integration/test_flow_engine_extensibility.py` | Grep `# SPIKE-2A` = `0`; `TC-CP2-03` & `TC-CP2-10` pass. (`R-09`, `TC-CP2-03`, `TC-CP2-10`) |

### Batch 6 — CP2 Full Gate, Đối soát `UTC ±5s` & Hồ sơ Nghiệm thu PO

| ID | Write-Owner | Nội dung & Đầu ra cụ thể | Phạm vi sở hữu (Độc lập) | Tiêu chí `Done` & Ánh xạ |
| :--- | :--- | :--- | :--- | :--- |
| **CP2-16** | `agency-evidence-collector` | Hồi quy đầy đủ `TC-CP2-01..13` trên AP22 thật (`3/3` OS) + đối soát log `UTC ±5s` (`analytics_events`/`network_sessions`/`accounting_events` ↔ FreeRADIUS/Cloud Portal). | Biên bản bằng chứng ngoài repo (đã Redaction 7/7) | `13/13` ca PASS; sai lệch thời gian ≤ `5s`. (`06 §3, §5.1`) |
| **CP2-17** | `agency-reality-checker` / `agency-sre` | Rà soát độc lập `check_redaction.py`, `check_zero_vendor_branching.py` (backend + `admin-ui/src/`), `ruff`, `mypy --strict`, `eslint`, `tsc --noEmit`, `next build`, `pytest`, và diễn tập rollback `m003 → m002 → m001` trên DB tạm + xác minh Fail-Closed 5 bước ([07](../07-snapshot-rollback-and-recovery-strategy.md) §3.4). | Báo cáo kiểm toán read-only | `0` lỗi bảo mật/redaction/vendor branching; rollback DB & Fail-Closed đạt `< 15 phút`. (`INV-1..5`, `07 §3`) |
| **CP2-18** | `agency-evidence-collector` | Tổng hợp `Planning/checkpoints/cp2-acceptance-packet.md` và dừng tại cổng PO Sign-off ([06](../06-lab-test-matrix-and-acceptance.md) §6.2); không tự ký, không `merge`/`tag`/`push`. | `Planning/checkpoints/cp2-acceptance-packet.md` | Packet đầy đủ liên kết bằng chứng đã che; PO rà soát & ký duyệt CP2. (`06 §6.2`) |

---

## 5. Snapshot `S1..S4`, Rollback & Cổng dừng PO

### 5.1. Checklist & Lệnh Pre-CP2 Golden Snapshot (`S1..S4`) trước `m002_cp2_auth_rbac`

> **Trạng thái Pre-CP2 Golden Snapshot (`2026-12-30`):** **PO đã xác nhận hoàn tất và kiểm chứng restore bộ Pre-CP2 Golden Snapshot `S1..S4` ngoài repo** tại `<lab-private-dir>/snapshots/pre-cp2/` (không lưu IP, đường dẫn thật hay checksum thật trong Git). Batch 1 (`CP2-01..03`) đã hoàn tất & vượt Commit Gate; DB Lab đủ điều kiện nâng cấp `m002_cp2_auth_rbac` theo đúng quy trình vận hành.
>
> **Điều kiện tiên quyết:** Không có phiên kiểm thử đang chạy; đồng hồ `Etc/UTC` (`date -u`); code ở nền `v0.1.0-cp1` (`3336d07`) / nhánh `feat/cp2-nms-and-portal`; DB đang ở `m001_cp1_foundation` (**chưa** chạy `m002_cp2_auth_rbac`). Toàn bộ file snapshot và `Snapshot Register` lưu **ngoài repo** tại `<lab-private-dir>/snapshots/pre-cp2/` (theo quy ước tên [07](../07-snapshot-rollback-and-recovery-strategy.md) §2.2; cấm commit hoặc ghi giá trị thật vào Git).

| Asset | Tên bản ghi (UTC) | Nội dung bắt buộc chụp | Xác minh | Lưu trữ |
| :---: | :--- | :--- | :--- | :--- |
| **S1** | `swm-ap22-cp2-<YYYYMMDD>-<HHMM>Z-01` | Chụp màn hình Cloud Portal AP22: 2 SSID, Guest Portal `External`, RADIUS Server/Ports/Secret ref, `Allowed Domains` (xác nhận **chưa** có `<admin-domain>`), chế độ `AP-NAT + Restricted`, `Session-Timeout`; điền bảng template đã che + `sha256sum` | Đối chiếu thủ công (Tier 2 `UNSUPPORTED`) | `<lab-private-dir>/snapshots/pre-cp2/` |
| **S2** | `swm-net-cp2-<YYYYMMDD>-<HHMM>Z-01` | Xuất `ufw status numbered`, `iptables -S DOCKER-USER`, sao lưu `/etc/ufw/after.rules`, và export cấu hình Switch/VLAN (nếu có) + `sha256sum` | Đủ rule chặn mặc định & chưa mở `8443/tcp` | `<lab-private-dir>/snapshots/pre-cp2/` |
| **S3** | `swm-vm-cp2-<YYYYMMDD>-<HHMM>Z-01` | Snapshot VM trên Hypervisor + đóng gói `tar -czf` cấu hình runtime ngoài repo (`infra/docker-compose.yml`, `infra/nginx`, `infra/freeradius`, `infra/.env`, gồm `infra/nginx/certs`), `chmod 600` + `docker compose ps` / image tags + `sha256sum` | Kiểm checksum SHA-256 & snapshot VM hoàn tất | Hypervisor + `<lab-private-dir>/snapshots/pre-cp2/` |
| **S4** | `swm-db-cp2-<YYYYMMDD>-<HHMM>Z-01` | Ghi `alembic current` (xác nhận `m001_cp1_foundation`), chạy `pg_dump -Fc`, `chmod 600` + `sha256sum`, **restore thử vào DB tạm** rồi xóa DB tạm ([07](../07-snapshot-rollback-and-recovery-strategy.md) §2.3) | `pg_restore` thành công trước khi chạy `m002_cp2_auth_rbac` | `<lab-private-dir>/snapshots/pre-cp2/` (mã hóa) |

```bash
# Chạy ngoài repo trên VM_Lab (thay <lab-private-dir>, <pg-user>, <YYYYMMDD>-<HHMM>Z)
umask 077
SNAP_DIR="<lab-private-dir>/snapshots/pre-cp2"
TS="<YYYYMMDD>-<HHMM>Z"
mkdir -p "$SNAP_DIR"
date -u > "$SNAP_DIR/captured-at-utc.txt"

# S2 — Host Firewall / UFW / DOCKER-USER
sudo ufw status numbered > "$SNAP_DIR/swm-net-cp2-${TS}-01-ufw.txt"
sudo iptables -S DOCKER-USER > "$SNAP_DIR/swm-net-cp2-${TS}-01-docker-user.txt"
sudo cp /etc/ufw/after.rules "$SNAP_DIR/swm-net-cp2-${TS}-01-after.rules"
sudo chown "$(id -u):$(id -g)" "$SNAP_DIR/swm-net-cp2-${TS}-01-after.rules"

# S3 — Compose / Nginx / FreeRADIUS / .env / certs (NGOÀI REPO) + image tags
docker compose -f infra/docker-compose.yml ps > "$SNAP_DIR/swm-vm-cp2-${TS}-01-compose-ps.txt"
docker compose -f infra/docker-compose.yml images > "$SNAP_DIR/swm-vm-cp2-${TS}-01-images.txt"
tar -czf "$SNAP_DIR/swm-vm-cp2-${TS}-01-config.tar.gz" \
  infra/docker-compose.yml infra/nginx infra/freeradius infra/.env
chmod 600 "$SNAP_DIR/swm-vm-cp2-${TS}-01-config.tar.gz"
# (Tạo thêm Hypervisor VM snapshot đặt tên swm-vm-cp2-${TS}-01)

# S4 — PostgreSQL dump + alembic current (phải là m001_cp1_foundation) + test restore
docker compose -f infra/docker-compose.yml exec -T backend \
  alembic current > "$SNAP_DIR/swm-db-cp2-${TS}-01-alembic.txt"
docker compose -f infra/docker-compose.yml exec -T postgres \
  pg_dump -U "<pg-user>" -d swm_lab -Fc > "$SNAP_DIR/swm-db-cp2-${TS}-01.dump"
chmod 600 "$SNAP_DIR/swm-db-cp2-${TS}-01.dump"
# Restore kiểm chứng vào DB tạm rồi dọn sạch
docker compose -f infra/docker-compose.yml exec -T postgres \
  createdb -U "<pg-user>" swm_lab_restore_check
docker compose -f infra/docker-compose.yml exec -T postgres \
  pg_restore -U "<pg-user>" -d swm_lab_restore_check --clean --if-exists < "$SNAP_DIR/swm-db-cp2-${TS}-01.dump"
docker compose -f infra/docker-compose.yml exec -T postgres \
  dropdb -U "<pg-user>" swm_lab_restore_check

# Checksum tất cả file snapshot (ghi thêm kết quả vào Snapshot Register ngoài repo)
sha256sum "$SNAP_DIR"/*-"${TS}"-* > "$SNAP_DIR/swm-pre-cp2-${TS}.sha256"
```

### 5.2. Mốc Snapshot xuyên suốt CP2 & Cổng dừng PO

- **Snapshot bắt buộc ([07](../07-snapshot-rollback-and-recovery-strategy.md) §2.1):**
  1. Trước khi áp `infra/nginx/templates/admin.conf.template`, quy tắc UFW mới hoặc container `admin-ui` (`S2`, `S3`).
  2. Trước khi chạy `m002_cp2_auth_rbac` (`S4`).
  3. Trước khi chạy `m003_cp2_lead_consent` (`S4`).
  4. Trước khi chuyển AP22 SSID sang template engine `CP2-b` (`S1`, `S4`).
  5. **Golden Snapshot CP2** ngay sau khi PO ký duyệt nghiệm thu CP2 ([06](../06-lab-test-matrix-and-acceptance.md) §6.2).
- **Cổng dừng bắt buộc:** `SWM-PLN-CP2-EXEC` và `ADR-013` đã được PO phê duyệt ngày `2026-12-30`. Pre-CP2 Golden Snapshot `S1..S4` ngoài repo đã được PO xác nhận hoàn tất & kiểm chứng restore (`2026-12-30`), và **Batch 1–3 (`CP2-01..09`, hoàn tất chặng `CP2-0` NMS `9/18`)** đã hoàn tất & đạt kiểm chứng live trên `VM_Lab` + AP22 thật (`TC-CP2-11..13` PASS, `reconcile_logs.py` `3/3`, `max_drift 0.000s`, Redaction 7/7 `0` findings). Các cổng dừng PO tiếp theo gồm: (a) xác nhận mở **Batch 4 (`CP2-10..12`, chặng `CP2-a`: `m003_cp2_lead_consent`, Fast-Spike HTML & Lead/Consent Privacy)** và các batch kế tiếp, (b) mọi thao tác `git merge`/`tag`/`push`, và (c) ký duyệt nghiệm thu `CP2` ([06](../06-lab-test-matrix-and-acceptance.md) §6.2) trước khi sang `CP3`.
