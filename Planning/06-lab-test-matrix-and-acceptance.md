# 06 — Lab Test Matrix & Acceptance Criteria — CTIN Smart WiFi Marketing (SWM)

| Thuộc tính | Giá trị |
| :--- | :--- |
| **Mã tài liệu** | `SWM-PLN-06` |
| **Đối tượng đọc chính** | PO, QA, Dev, Network |
| **Trạng thái** | `Active Baseline v2.0` (lập `2026-12-16`) |
| **Quyết định nền** | `B1` → `ADR-007`; `B2` → `ADR-008`; `B3` → `ADR-009` |
| **Liên quan** | [01](./01-enterprise-architecture-and-roadmap.md) · [02](./02-system-architecture.md) · [03](./03-system-design-document.md) · [04](./04-hardware-abstraction-and-adapter-spec.md) · [05](./05-data-and-analytics-model.md) · [07](./07-snapshot-rollback-and-recovery-strategy.md) |

> **Nguyên tắc Gate:** Gate của CP1/CP2/CP3 chỉ được tính khi chạy trên **AP22 thật**. Kết quả trên `mock` hoặc kiểm thử tự động (`pytest`) chỉ hỗ trợ phát triển, **không thay thế** Gate.
> **Dữ liệu:** Chỉ dùng dữ liệu giả lập; bằng chứng (log/ảnh) phải qua checklist Redaction (§5.2) trước khi lưu.

---

## 1. Inventory chuẩn hóa Môi trường Lab

Mọi giá trị nhạy cảm là **placeholder**; giá trị thật lưu ngoài repo (xem [09](./09-risks-assumptions-and-open-items.md) `A-LAB-*`).

### 1.1. Thiết bị mạng & Nền tảng điều khiển

| Mục | Giá trị / Placeholder | Trạng thái |
| :--- | :--- | :---: |
| AP | `HPE Networking Instant On AP22`, Model `APIN0505`, SKU `R4W02A` | Đã xác minh |
| Firmware | `3.4.2.0` | Đã xác minh |
| Serial / MAC | `S/N: <redacted>`, `Eth MAC: A8:BA:25:XX:XX:XX` | Che |
| Quản trị | HPE Instant On Cloud Portal; Guest Portal `Type: External` | Đã xác minh |
| SSID Lab | `#CTIN-Lab-DemoBasic`, `#CTIN-Lab-DemoAdvanced` | Cấu hình |
| Guest VLAN | `ap-nat` (CP1 Lab: AP-NAT + `Restricted` — PO duyệt `2026-12-23`; Tagged `<guest-vlan-id>` dời sang trước `Test Small Size`) | `A-LAB-01` (`Deferred`) |
| Switch/Firewall | ACL 2 lớp theo [02](./02-system-architecture.md) §5.1 | Đã xác minh (`A-LAB-05` `Closed`, `TC-CP1-08` `18/18` PASS) |
| NTP | `Etc/UTC`, đồng bộ | Bắt buộc |

### 1.2. Máy chủ Lab (VM) & Thiết bị đầu cuối

| Mục | Giá trị |
| :--- | :--- |
| Lab VM | Ubuntu LTS, Docker Engine + Compose, `<lab-ip>` (Bridged, tách Guest VLAN) |
| Dịch vụ | `Nginx 443`, `Backend (FastAPI)`, `Admin UI (Next.js)`, `FreeRADIUS 1812/1813`, `PostgreSQL 16` |
| DNS/TLS | `<portal-domain>` → `<lab-ip>` (DNS nội bộ Lab); Local Lab Root CA cài trên 3 OS (`A-LAB-02..04`) |
| Thiết bị test | 1× iOS, 1× Android, 1× Windows — ghi `model`, `OS version`, chế độ MAC riêng tư (bật/tắt) |

---

## 2. Test Suite CP1 — Hardware-First (`TC-CP1-01..12`)

| ID | Tên | Các bước chính | Kết quả kỳ vọng | Bằng chứng |
| :--- | :--- | :--- | :--- | :--- |
| **TC-CP1-01** | E2E thành công — iOS | Kết nối SSID → CNA bật → xem Portal → đồng ý → Connect | Portal mở trong CNA; sau đồng ý có Internet; `network_sessions=ACTIVE` | Ảnh màn hình, log đã che |
| **TC-CP1-02** | E2E thành công — Android | Như trên | Như trên | Như trên |
| **TC-CP1-03** | E2E thành công — Windows | Như trên (kiểm tra Windows CNA) | Như trên | Như trên |
| **TC-CP1-04** | Từ chối | Bấm Từ chối | `DECLINED`, **không** Internet, không Grant | Log, ảnh |
| **TC-CP1-05** | Token hết hạn | Chờ quá TTL rồi gửi quyết định | `EXPIRED`, `403`, không Internet | Log |
| **TC-CP1-06** | Replay token | Gửi lại `POST /portal/decision` cùng token | Lần 2 bị từ chối (`rowcount=0`), không tạo session thứ hai | Log DB |
| **TC-CP1-07** | RADIUS Auth/Accounting + Control/Data separation | Thực hiện E2E; theo dõi `Access-Accept`, `Start`, `Interim-Update`, `Stop`; thử submit khi RADIUS chưa xác nhận | `PENDING` → `ACTIVE` **chỉ** sau `Start`; có `Acct-Session-Id`; `Session-Timeout=900` | Trích log RADIUS, `accounting_events` |
| **TC-CP1-08** | Cô lập Guest VLAN | Từ client Guest probe: mạng nội bộ, IP quản trị AP, SSH `22`, PG `5432`, RADIUS `1812/1813` | Tất cả **bị chặn**; chỉ `443` tới `<lab-ip>` | Kết quả probe |
| **TC-CP1-09** | Fail-Closed khi dịch vụ lỗi | Lần lượt dừng: Portal; DB; FreeRADIUS | Không dịch vụ nào dừng dẫn tới mở Internet; Nginx trả `503` | Log, ảnh |
| **TC-CP1-10** | Capability Truth | Gọi `provision`/`disconnect_session` trên AP22 | `AdapterNotSupportedError`; UI không báo thành công | Log, test contract |
| **TC-CP1-11** | Zero Vendor Branching | Quét tĩnh lõi (`grep`/AST) tìm `vendor ==`/`if vendor` ngoài `adapters/` | `0` kết quả | Output quét |
| **TC-CP1-12** | Đối soát log `UTC ±5s` + Snapshot Rollback | (a) Đối chiếu `analytics_events`/`network_sessions` ↔ log RADIUS/Cloud Portal; kiểm tra NTP. (b) Thực hiện drill Rollback theo [07](./07-snapshot-rollback-and-recovery-strategy.md) §3 và xác minh Fail-Closed sau khôi phục | (a) Sai lệch ≤ `5 s`, khớp `correlation_key`/`Acct-Session-Id`. (b) Khôi phục < `15 phút`, `TC-CP1-04/09` pass lại | Bảng đối chiếu, biên bản drill |

---

## 3. Test Suite CP2 — NMS, Core Software & Extensible Portal (`TC-CP2-01..13`)

| ID | Tên | Các bước chính | Kết quả kỳ vọng | Bằng chứng |
| :--- | :--- | :--- | :--- | :--- |
| **TC-CP2-01** | `SWM-DemoBasic` (2a Spike) trên AP22 | Ads → "Kết nối WiFi" → Grant → redirect đích | Hoạt động `3/3` OS; chỉ `analytics_events` (`IMPRESSION`,`CLICK`,`GRANT_INITIATED`), không Lead | Ảnh, log |
| **TC-CP2-02** | `SWM-DemoAdvanced` (2a Spike) + Control/Data | Form + 2 consent → Connect; thử submit khi chưa có xác nhận Data Plane | Ghi Lead; phiên **không** `ACTIVE` trước xác nhận; redirect đúng | Ảnh, log |
| **TC-CP2-03** | Template Engine (2b) | Hợp nhất 2 demo vào `portal_flow_config`; **xóa** template Spike | Cả hai flow render từ DB; không còn `# SPIKE-2A` | Diff, test |
| **TC-CP2-04** | Tách Consent | Mở form Advanced | `ACCESS_TERMS` bắt buộc; `MARKETING` mặc định **bỏ chọn**; từ chối `MARKETING` vẫn có WiFi; `consent_evidences` ghi từng quyết định | Bảng DB đã che |
| **TC-CP2-05** | PII mã hóa at-rest | Đọc trực tiếp bảng `leads`, `lead_submissions` | `name_enc/contact_enc/fields_enc` không đọc được dạng rõ | Truy vấn DB |
| **TC-CP2-06** | `analytics_events` không PII | Quét `payload` toàn bộ sự kiện sau E2E | `0` SĐT/email/MAC/token | Output quét |
| **TC-CP2-07** | Log không PII/secret | Quét log ứng dụng, Nginx, RADIUS | `0` PII/secret/token thô (redaction hoạt động) | Output quét |
| **TC-CP2-08** | Open Redirect / CSRF / XSS | Thử `url`/grant host ngoài allowlist; POST thiếu CSRF; chèn script vào field | Đều bị chặn; CSP hiệu lực | Log, ảnh |
| **TC-CP2-09** | Tenant spoof / Rate limit / Enumeration | Gửi `tenant_id` giả; spam form/login; thử đoán tài khoản | Bỏ qua `tenant_id` client; bị `RATE_LIMIT`; thông báo lỗi chung | Log |
| **TC-CP2-10** | Extensibility | Thêm config `video_gate` (hoặc `survey`) qua DB, **không** sửa mã lõi | Flow mới render và kết nối đúng; contract test Adapter vẫn pass | Config, diff `0` dòng lõi |
| **TC-CP2-11** | Admin Auth, RBAC, IDOR & Cô lập Guest SSID (`CP2-0`) | Thử đăng nhập sai/đúng, gọi API không CSRF/hết hạn `auth_version`, user thiếu quyền (`403`), giả `tenant_id`/location ngoài scope; probe kênh Admin & `/api/v1/*` từ Guest SSID | Cookie `HttpOnly+Secure+SameSite=Strict`, chặn CSRF/IDOR/sai quyền; Guest SSID bị chặn 100% tới Admin vhost/port và `/api/v1/*` | Log API, kết quả probe Guest |
| **TC-CP2-12** | NMS CRUD mềm, Capability Truth & RADIUS Obs (`CP2-0`) | Tạo/sửa Location & AP (`row_version` cũ → `409`), Archive/Retire (không xóa cứng); xem AP22 Tier 2 & phiên gần đây; quét tĩnh `admin-ui/src/` | AP22 `health_state=UNKNOWN`, nút Tier 2 khóa/ẩn kèm Runbook; bảng phiên tách `lifecycle_state` vs `observation_state`; `0` vendor branching ở frontend | Ảnh UI, log API, output quét |
| **TC-CP2-13** | Remote Redirect, Dual Allowlist & Audit (`CP2-0`) | Đổi `redirect_after_connect` từ Dashboard AP rồi kết nối AP22 thật; thử `http://`, IP trần, nhét domain marketing vào `allowed_grant_hosts_json` | Publish `campaign_revision` mới bất biến; cả 2 allowlist chặn `http://`/Open Redirect; modal nhắc Snapshot `S1`/`S4` ghi `snapshot_ref` vào `audit_logs` | Ảnh, DB revision & `audit_logs` |

---

## 4. Test Suite CP3 — Connect Marketing (Lab) (`TC-CP3-01..10`)

| ID | Tên | Các bước chính | Kết quả kỳ vọng | Bằng chứng |
| :--- | :--- | :--- | :--- | :--- |
| **TC-CP3-01** | Ads: Impression/Click/CTR | Tạo N lượt xem/click có kiểm soát | Số khớp thủ công; CTR cohort đúng công thức (`05` §5.2) | So sánh bảng |
| **TC-CP3-02** | Traffic giờ/ngày/Top | Tạo lưu lượng nhiều khung giờ | Biểu đồ đúng bucket (UTC→timezone tenant); Top-N đúng | Ảnh, truy vấn |
| **TC-CP3-03** | New vs Returning (2 tầng) | Cùng thiết bị 2 lần; cùng SĐT khác thiết bị | `Device Visits` ≠ `Returning Lead`; nhãn assurance; **không** merge theo MAC | Ảnh, DB |
| **TC-CP3-04** | Lead list/search/filter | Lọc theo campaign, consent, thời gian | Kết quả đúng; mặc định mask | Ảnh |
| **TC-CP3-05** | Campaign CRUD + KPI | Tạo/sửa/bật-tắt campaign; đổi banner/field/link | Publish tạo revision bất biến; KPI progress đúng; resolver tất định | Ảnh, DB |
| **TC-CP3-06** | Mask/RBAC/Audit | User không `pii.view` xem Lead; user có `pii.view`; export | Mask đúng; xem đầy đủ/xuất ghi `audit_logs`; quyền kiểm lại khi tải | Log audit |
| **TC-CP3-07** | CSV Formula Injection | Lead có giá trị `=cmd()`, `+1`, `@x` | Ô được prefix `'`; file mở không thực thi công thức | File mẫu |
| **TC-CP3-08** | `N/A` / `DataAsOf` / `Coverage` | Truy vấn khi thiếu dữ liệu/nguồn | Hiển thị `N/A`/`partial`, **không** `0` giả; có `data_as_of`, `coverage` | Ảnh |
| **TC-CP3-09** | Vòng lặp live khép kín | Admin đổi banner/field → khách kết nối AP22 → xem Dashboard | Khách thấy nội dung mới; Dashboard cập nhật Impression/Click/CTR, Traffic, New vs Returning; xuất Lead đã mask | Video/ảnh chuỗi |
| **TC-CP3-10** | Contract `#6–#8` | Gọi `GET /analytics/geo`, `POST /hooks/events`, kiểm tra bảng `vouchers`/`integration_outbox` | API trả đúng schema/`N/A`; chưa có UI đầy đủ (đúng phạm vi) | Kết quả API |

---

## 5. Quy trình Đối chiếu Log & Redaction

### 5.1. Đối chiếu log (`UTC ±5s`)

1. Kiểm tra NTP Lab VM và đồng hồ AP/Cloud (`Etc/UTC`); ghi sai lệch trước khi test.
2. Mỗi lượt test ghi: `correlation_id`, `attempt_id`, `timestamp_utc`.
3. Khóa đối soát: `correlation_key` (từ `extract_reconciliation_keys`), `client_mac_hash`, `ap_mac_hash`, `Acct-Session-Id`.
4. So sánh `analytics_events`/`network_sessions`/`accounting_events` ↔ log Cloud Portal/RADIUS; chấp nhận sai lệch ≤ `5 s`.
5. Khác biệt > `5 s` hoặc không khớp khóa → ghi lỗi, không đánh dấu pass.

### 5.2. Checklist Redaction trước khi lưu bằng chứng

| # | Mục | Hành động |
| :-: | :--- | :--- |
| 1 | MAC thiết bị/AP | Che 3 byte cuối (`XX:XX:XX`) hoặc thay bằng hash |
| 2 | IP nội bộ/quản trị | Thay bằng placeholder (`<lab-ip>`, `<ap22-mgmt-ip>`) |
| 3 | Serial, tài khoản, hostname nội bộ | Che |
| 4 | SĐT/Email/Tên | Dữ liệu giả lập; nếu có, mask |
| 5 | Token, secret, shared secret RADIUS, cookie | Xóa hoàn toàn |
| 6 | Ảnh chụp Cloud Portal/Dashboard | Che thông tin định danh tổ chức |
| 7 | Rà soát lần cuối | `grep` mẫu nhạy cảm trước khi commit |

---

## 6. Checklist Ký duyệt Nghiệm thu (Sign-off)

> PO là người ký duy nhất. Mỗi mốc là **cổng dừng**: không chuyển mốc kế tiếp khi chưa ký.

### 6.1. CP1

| Hạng mục DoD | Test liên quan | Kết quả | PO ký |
| :--- | :--- | :---: | :---: |
| Adapter sạch, `0` vendor branching, Tier 2 `UNSUPPORTED` trung thực | `TC-CP1-10`, `-11` | ☑ PASS | ☑ `2026-12-24` |
| `3/3` OS trên AP22 thật | `TC-CP1-01..03` | ☑ PASS | ☑ `2026-12-24` |
| Fail-Closed + cô lập Guest VLAN | `TC-CP1-04..06`, `-08`, `-09` | ☑ PASS | ☑ `2026-12-24` |
| RADIUS Auth/Acct; Control/Data separation | `TC-CP1-07` | ☑ PASS | ☑ `2026-12-24` |
| Log `UTC ±5s` + Snapshot Rollback | `TC-CP1-12` | ☑ PASS | ☑ `2026-12-24` |

> **Xác nhận PO Sign-off CP1:** PO đã rà soát và ký duyệt nghiệm thu CP1 ngày `2026-12-24` (chi tiết tại [cp1-acceptance-packet.md](./checkpoints/cp1-acceptance-packet.md); đã nâng Pre-Sign-off `S1..S4` lên `Golden = Y`; đã gắn tag `v0.1.0-cp1` tại `3336d07` ngày `2026-12-30` sau gói post-CP1 hygiene & chuẩn hóa cấu trúc (PR #19)).

### 6.2. CP2

| Hạng mục DoD | Test liên quan | Kết quả | PO ký |
| :--- | :--- | :---: | :---: |
| Dashboard AP NMS (Auth/RBAC, cô lập Guest, Capability Truth, Remote Redirect & Audit) | `TC-CP2-11..13` | ☐ | ☐ |
| 2 demo chạy thật trên AP22 (2a) | `TC-CP2-01`, `-02` | ☐ | ☐ |
| Template Engine thay thế Spike (2b) | `TC-CP2-03`, `-10` | ☐ | ☐ |
| Consent tách mục đích; PII an toàn | `TC-CP2-04..07` | ☐ | ☐ |
| Bảo mật ứng dụng | `TC-CP2-08`, `-09` | ☐ | ☐ |

### 6.3. CP3 (Lab)

| Hạng mục DoD | Test liên quan | Kết quả | PO ký |
| :--- | :--- | :---: | :---: |
| Ads, Traffic, New vs Returning | `TC-CP3-01..03` | ☐ | ☐ |
| Lead CRM an toàn (mask/RBAC/Export) | `TC-CP3-04`, `-06`, `-07` | ☐ | ☐ |
| Campaign & KPI | `TC-CP3-05` | ☐ | ☐ |
| Trung thực dữ liệu | `TC-CP3-08` | ☐ | ☐ |
| Vòng lặp live khép kín | `TC-CP3-09` | ☐ | ☐ |
| Contract `#6–#8` | `TC-CP3-10` | ☐ | ☐ |
