# Brainstorm Kiến Trúc & Chiến Lược Sản Phẩm — CTIN Smart WiFi Marketing (SWM)

| Thuộc tính | Giá trị |
| :--- | :--- |
| **Mã tài liệu** | `SWM-PLN-00` |
| **Dự án** | CTIN Smart WiFi Marketing (`SWM`) |
| **Vai trò quyết định** | Project Owner / Researcher (Toàn quyền quyết định) |
| **Vai trò đồng hành** | Principal Solution Architect & Product Strategist |
| **Ngày lập** | `2026-12-16` |
| **Trạng thái** | `Đã duyệt` |
| **Chiến lược khởi tạo** | **Clean-Slate Rebuild (First-Principles Reset)** — Thiết kế và xây mới từ con số 0 |
| **Tài liệu liên quan** | [00-index](./00-index.md) · [01](./01-enterprise-architecture-and-roadmap.md) · [02](./02-system-architecture.md) · [03](./03-system-design-document.md) · [04](./04-hardware-abstraction-and-adapter-spec.md) · [05](./05-data-and-analytics-model.md) · [08](./08-architecture-decision-records.md) |

> **Cập nhật đồng bộ Giai đoạn 3:** Tech Stack (mục `A5`) đã được chính thức chốt theo **Stack Option 1** tại [03-system-design-document.md](./03-system-design-document.md) và [08-architecture-decision-records.md](./08-architecture-decision-records.md) (`ADR-011`, `ADR-012`).

> **Nguyên tắc đối chiếu tài liệu đầu vào:** Các tài liệu tham khảo tại [docs/](./docs/) (đồng bộ từ Google Drive `SmartWifiMarketing/README/`) gồm [Wifi Marketing solution for store_sent.pdf](./docs/Wifi%20Marketing%20solution%20for%20store_sent.pdf) (giải pháp thương mại tham khảo), [CTIN_SmartWiFi_V1_Kickoff_PoC.pptx](./docs/CTIN_SmartWiFi_V1_Kickoff_PoC.pptx) (đề cương PoC cũ) và [WMP_SRS_v1.0](./docs/WMP_SRS_v1.0/WMP_SRS_v1.0_Structure_and_Summary.md) (16 tệp `.xlsx` trạng thái *Draft for review* trong [docs/WMP_SRS_v1.0/](./docs/WMP_SRS_v1.0/)) chỉ dùng để đối chiếu bối cảnh và xác định mâu thuẫn, **không được coi là bất biến**. Mọi quyết định trong tài liệu này được xác lập lại từ nguyên lý gốc qua phiên phản biện `/grill-me`.

---

## 1. Tầm nhìn Sản phẩm, Mô hình Kinh doanh & Ranh giới Phạm vi (`A1`, `A6`)

### 1.1. Đối tác mục tiêu & Nỗi đau cần giải quyết
- **Đối tác mục tiêu:** Chuỗi cửa hàng bán lẻ, F&B, bệnh viện, phòng khám, trung tâm thương mại, bến xe/nhà ga, đơn vị tổ chức sự kiện và các điểm kinh doanh công cộng.
- **Nỗi đau cốt lõi:**
  1. Mất khách hàng tiềm năng mỗi ngày tại điểm bán vì không có công cụ nhận diện và giữ chân.
  2. Thiếu dữ liệu định danh hợp lệ (SĐT, Email, Zalo ID) để thực hiện remarketing.
  3. Không đo lường được tỷ lệ khách quay lại (*Retention Rate*) một cách trung thực.
  4. Chi phí quảng cáo số (Facebook/TikTok Ads) ngày càng đắt đỏ, thiếu ngân sách chuyển đổi.
  5. Thiếu công cụ quản trị phễu khách hàng và chăm sóc trung thành (*Loyalty CRM*) gắn với điểm chạm vật lý.

### 1.2. Mô hình Kinh doanh & Định hướng Multi-Tenancy (`A1 — Option A`)
- **Khởi đầu theo mô hình Managed Service trọn gói:** CTIN cung cấp đồng bộ phần cứng/AP, đường truyền Internet, nền tảng phần mềm và dịch vụ vận hành (vận hành quảng cáo & vận hành mạng) cho đối tác theo hợp đồng dự án hoặc gói thuê bao định kỳ.
- **Lõi nền tảng thiết kế Multi-Tenant ngay từ đầu:** Toàn bộ cấu trúc dữ liệu, định tuyến và phân quyền được cô lập chặt chẽ theo phân cấp `Tenant → Location → Access Point`. Điều này cho phép CTIN vận hành tập trung ở giai đoạn đầu nhưng sẵn sàng mở rộng sang mô hình **Self-Service SaaS / License / White-label** cho chuỗi lớn mà không phải đập bỏ hay thiết kế lại kiến trúc lõi.

### 1.3. Ranh giới Lõi Sản phẩm & Điểm mở Tích hợp (`A6 — Option A`)
Để giữ lõi sản phẩm gọn, ổn định và ra thị trường nhanh, nền tảng tách bạch rõ phạm vi cốt lõi (*In-Core*) và các điểm nối mở rộng (*Integration Hooks*):
- **Phạm vi cốt lõi (`In-Core SWM`):**
  - Điều phối **WiFi Captive Portal** và cấp quyền truy cập mạng an toàn (`Fail-Closed`).
  - Phân phối nội dung & quảng cáo (**Ad Delivery**: Banner, Video, HTML, Survey, Event Check-in/Agenda...).
  - Thu thập dữ liệu khách hàng & quản lý sự đồng ý (**Lead & Consent Capture**).
  - Đo lường hiệu quả chiến dịch, lưu lượng, tỷ lệ quay lại (**Analytics & KPI**).
  - Hỗ trợ **e-Voucher cơ bản** (phát mã ưu đãi và ghi nhận trạng thái redeem phát sinh từ WiFi).
- **Điểm mở Tích hợp (`Integration Hooks` — không xây All-in-One CRM/E-commerce trong lõi):**
  - Thiết kế sẵn trường phân nguồn `source_channel` / UTM (`wifi`, `email`, `sms`, `zalo`...) để tổng hợp đối chiếu đa kênh.
  - Cung cấp sẵn **Webhook, Event Stream & Export API** để kết nối với hệ thống CRM/Loyalty, POS bán hàng, Zalo OA/ZNS hoặc công cụ gửi Email/SMS Remarketing chuyên dụng của đối tác.

---

## 2. Bảng Tổng hợp Quyết định Kiến trúc (`A1..A6`, `B1..B4`)

| Mã | Chủ đề quyết định | Phương án đã chốt | Định hướng triển khai cốt lõi |
| :--- | :--- | :--- | :--- |
| **A1** | Mô hình sản phẩm & Multi-Tenancy | **Option A** | Vận hành Managed Service trước; lõi DB/API cô lập `Tenant → Location → AP` sẵn sàng mở Self-service SaaS / White-label. |
| **A2** | Control/Data Plane & Phần cứng | **Option A + Pattern B** | Lõi dùng **Tiered Capability-Driven Adapter Contract** (Tier 1 Portal/AAA bắt buộc + Tier 2 Active Control theo năng lực hãng); ghi nhận **Option B (Gateway/Soft-Controller Proxy)** làm Deployment Pattern dự phòng cho AP giá rẻ không hỗ trợ External Portal/RADIUS. |
| **A3** | MAC Randomization & User mới/cũ | **Option A** | Tách tường minh **2 tầng định danh**: (1) *Device Visits* qua `client_mac_hash` salted cho gói Ads cơ bản; (2) *Customer / Returning Lead* qua SĐT/Email/Zalo ID cho gói thu thập dữ liệu. |
| **A4** | Bảo mật, Cô lập & PII/Consent | **Option A** | **Privacy-by-Design + Dữ liệu giả lập ở Lab**; giữ cứng **Fail-Closed** và cô lập Guest VLAN; tách điều khoản truy cập khỏi Marketing Consent; mask PII mặc định. |
| **A5** | Tech Stack cốt lõi | **Option C** | **Chưa khóa Tech Stack ở Brainstorm**; đập đi xây lại từ con số 0; tài liệu này chỉ chốt kiến trúc logic & giao thức chuẩn, Tech Stack sẽ được đánh giá và chốt tại **Giai đoạn 3 (SDD)**. |
| **A6** | Nghiệp vụ ngoài lõi WiFi | **Option A** | Tập trung sâu WiFi Marketing Core + phát/redeem e-Voucher cơ bản; mở Webhook/Export/Attribution (`source_channel`) nối CRM/POS/Email/SMS ngoài. |
| **B1** | Tiêu chí hoàn tất Checkpoint 1 | **Option A** | **Full Real-Hardware & Security Gate**: Adapter Tier 1 chuẩn, E2E thật trên AP22 pass `3/3` OS (`iOS`/`Android`/`Windows`), Fail-Closed + cô lập Guest VLAN, đối chiếu log `UTC ±5s` + Snapshot Rollback. |
| **B2** | Kiến trúc mở rộng Checkpoint 2 | **Hybrid B → A** | Chạy nhanh **Option B** (2 màn hình HTML tách biệt `SWM-DemoBasic` & `SWM-DemoAdvanced`) để test thực nghiệm tức thời trên AP22, sau đó chuẩn hóa về **Option A (Config-Driven Template Engine — JSON Schema)** để mở đường cho Survey/Video/Event. |
| **B3** | Phạm vi Checkpoint 3 ở Lab | **Option A** | Triển khai thật **5 hạng mục lõi (#1–#5)** với dữ liệu live từ AP22; **3 hạng mục (#6–#8)** (Geo Map, Source Campaign ngoài WiFi, e-Voucher/Order) dừng ở mức thiết kế sẵn Schema & API. |
| **B4** | Chiến lược Data Model | **Option A** | Thống nhất **Canonical Domain Model** ngay từ đầu (`tenants`, `locations`, `access_points`, `campaigns`, `portal_attempts`, `network_sessions`, `leads`, `consent_evidences`, `analytics_events`) xuyên suốt CP1 → CP3 → Production. |

---

## 3. Kiến trúc Logic Tổng thể (Tech-Stack Agnostic) (`A2`, `A5`)

Kiến trúc hệ thống tuân theo nguyên tắc **chưa ràng buộc ngôn ngữ lập trình hay cơ sở dữ liệu cụ thể** (sẽ chốt ở Giai đoạn 3), tập trung phân tách rạch ròi 3 tầng trách nhiệm và 5 bất biến kiến trúc.

### 3.1. Phân tầng Kiến trúc Logic
1. **Data Plane (Hạ tầng mạng tại điểm bán / Edge Network):**
   - Bao gồm Access Point (`HPE Instant On AP22` hoặc các dòng AP đa hãng / Soft-Controller), Switch VLAN, Gateway/Firewall.
   - Chịu trách nhiệm thực thi chặn truy cập trước xác thực (*Pre-auth Drop*), cô lập Guest VLAN khỏi mạng nội bộ/quản trị, mở *Walled Garden* tối thiểu (DNS/DHCP + Portal Entry + đích xác thực hãng), ép chính sách phiên (`Session-Timeout`, bandwidth nếu hỗ trợ) và phát sự kiện mạng (`RADIUS Accounting`).
2. **Edge & Captive Entry Layer (Cổng tiếp nhận lưu lượng khách):**
   - Thực hiện TLS Termination (`HTTPS`), nhận điều hướng Captive Portal từ trình duyệt khách (`CNA` trên iOS/Android/Windows), gắn ngữ cảnh phiên bảo mật, bảo vệ chống replay và giới hạn tốc độ truy cập (*Rate Limiting*).
3. **Control Plane & Software Modules (Nền tảng điều phối trung tâm):**
   - **`Delivery` (Portal Runtime):** Xác minh ngữ cảnh redirect qua `VendorAdapter`, giải mã đích chiến dịch, render nội dung Portal (`Basic` / `Advanced` / Config-Driven), điều phối bước đồng ý/thu thập thông tin và trả hành động cấp quyền cho thiết bị.
   - **`CMS` (Campaign & Content Management):** Quản lý chiến dịch, phiên bản nội dung (`Page/Flow Config`), lịch hiệu lực theo múi giờ và quy tắc phân phối tới `Location / AP / SSID`.
   - **`RADIUS / AAA Engine`:** Tiếp nhận yêu cầu xác thực (`Access-Request`) và ghi nhận trạng thái phiên mạng (`Accounting Start / Interim-Update / Stop`) theo chuẩn `RFC 2865` & `RFC 2866`.
   - **`NMS` (Network & Adapter Management):** Quản lý danh mục thiết bị (`Access Points`), năng lực hãng (`Capability Matrix`), trạng thái kết nối và đồng bộ cấu hình/telemetry với các dòng AP có hỗ trợ API.
   - **`Lead & Consent Module`:** Lưu trữ, chuẩn hóa, phân tách bằng chứng đồng ý (*Consent Evidence*), kiểm soát quyền xem/xuất PII và kiểm định tính hợp lệ cho remarketing.
   - **`Analytics Module`:** Tiếp nhận dòng sự kiện phi-PII, khử trùng lặp (*Deduplication*), đối chiếu phiên mạng và tổng hợp chỉ số (`Impression`, `Click`, `CTR`, `Traffic`, `Device Visits vs. Returning Leads`, `KPI`).
   - **`Integration Hooks`:** Cổng Webhook, Event Outbox và Export API cho CRM/POS/Zalo/Email/SMS bên ngoài.

### 3.2. Sơ đồ Kiến trúc Logic & Luồng Điều khiển

```mermaid
flowchart TB
    subgraph DP["Data Plane (Điểm bán / Lab Network)"]
        Guest["Thiết bị khách (iOS / Android / Windows)"]
        AP["Access Point / Soft-Controller (AP22 / Multi-Vendor)"]
        FW["Guest VLAN & Firewall (Cô lập nội bộ + Walled Garden)"]
    end

    subgraph EDGE["Edge & Captive Entry"]
        TLS["HTTPS Gateway / Reverse Proxy (TLS Termination)"]
    end

    subgraph CP["Control Plane (SWM Core Platform — Tech-Stack Agnostic)"]
        PORT["Delivery / Portal Runtime"]
        ADP["VendorAdapter Tier 1 & Tier 2 (Capability Matrix)"]
        AAA["RADIUS / AAA Engine (RFC 2865 / 2866)"]
        CMS["CMS & Campaign Resolver"]
        LEAD["Lead & Consent Store (PII Encrypted)"]
        ANA["Analytics & Reconcile Engine (Non-PII Events)"]
        NMS["NMS & Inventory (Tenant / Location / AP)"]
        HOOK["Integration Hooks (Webhook / Export / UTM)"]
    end

    Guest -->|"1. Kết nối Guest SSID"| AP
    AP -->|"2. Pre-auth Block & Redirect (CNA)"| TLS
    FW --- AP
    TLS -->|"3. Yêu cầu Portal Entry"| PORT
    PORT <-->|"4. Parse & Validate Vendor Context"| ADP
    PORT <-->|"5. Resolve Campaign & Flow Config"| CMS
    PORT -->|"6. Ghi Consent & Lead (nếu Advanced)"| LEAD
    PORT -->|"7. Trả Grant Action (Form Post / Redirect)"| Guest
    Guest -->|"8. Gửi Grant Action tới AP / Cloud Auth"| AP
    AP <-->|"9. RADIUS Auth (1812) & Acct (1813)"| AAA
    AAA -->|"10. Xác nhận Active / Ended (Observed)"| ANA
    PORT -->|"11. Phát Event (IMPRESSION / CLICK / CONSENT)"| ANA
    NMS -->|"12. Cấu hình & Capability Sync (Tier 2 nếu hỗ trợ)"| ADP
    LEAD -->|"13. Export / Webhook (theo Consent)"| HOOK
    ANA -->|"14. Dashboard & KPI"| CMS
```

### 3.3. Năm Bất biến Kiến trúc (Architectural Invariants)
1. **Tách biệt Control Plane và Data Plane:** Hành động bấm "Kết nối WiFi" hoặc gửi form trên Portal (`GRANT_INITIATED` / `Pending`) **không đồng nghĩa** khách đã có Internet. Phiên chỉ được coi là `Active` khi có bằng chứng xác thực từ Data Plane (như `RADIUS Accounting Start` hoặc phản hồi xác nhận từ thiết bị).
2. **Zero-Trust & Fail-Closed:** Tuyệt đối không tin `tenant_id`, `location_id`, hay `grant_url` do trình duyệt gửi lên; mọi ngữ cảnh phải được resolve và xác minh từ cấu hình gắn kết phía server. Đích cấp quyền phải thuộc danh sách trắng (`HTTPS` + `allowed_grant_hosts`) để chống *Open Redirect*. Mọi lỗi xác thực, hết hạn token, lỗi CSDL hoặc lỗi AAA đều giữ nguyên trạng thái **chặn Internet** (*Fail-Closed*).
3. **Trung thực Năng lực Thiết bị (*Capability Truth*):** Mọi thao tác tới thiết bị đều phải qua kiểm tra `Supported / Unsupported / Unknown`. Nghiêm cấm giả lập hoặc báo cáo thành công khi phần cứng không hỗ trợ tính năng đó.
4. **Privacy-by-Design:** Tách biệt điều khoản truy cập WiFi (*Access Terms*) khỏi sự đồng ý tiếp thị (*Marketing Consent*). Không ghi PII thô (tên, SĐT, email, MAC thô) vào log hệ thống hay bảng sự kiện phân tích (`analytics_events`).
5. **Lõi Phi-nhãn hiệu (*Vendor-Agnostic Core*):** Tầng nghiệp vụ cốt lõi chứa **0** câu lệnh rẽ nhánh theo tên hãng (`if vendor == ...`). Mọi sai khác về giao thức, tham số query và cơ chế cấp quyền đều bị cô lập hoàn toàn bên trong lớp Adapter.

---

## 4. Khung Trừu tượng Phần cứng & Đa hãng (`Hardware/Vendor Abstraction`) (`A2`)

### 4.1. Kiến trúc lõi: Tiered Capability-Driven Adapter Contract
Để giải quyết xung đột giữa các dòng AP SMB giá rẻ (ít API) và các dòng AP Enterprise/Controller (nhiều API), hợp đồng `VendorAdapter` được chuẩn hóa thành **2 tầng** gắn kèm **Capability Matrix**:

| Tầng Adapter | Nhóm hàm / Giao thức chuẩn | Bắt buộc | Mục đích & Hành vi khi `Unsupported` |
| :--- | :--- | :---: | :--- |
| **Tier 1: Portal & AAA Runtime** | `capabilities()`, `parse_entry_request()`, `validate_grant_target()`, `build_grant_action()`, `build_decline_action()`, `extract_reconciliation_keys()` + Giao diện chuẩn **RADIUS Auth/Accounting** (`RFC 2865/2866`) | **Bắt buộc mọi hãng** | Điều phối vòng đời Captive Portal từ lúc khách redirect vào đến lúc cấp quyền mạng và đối soát phiên. |
| **Tier 2: Active Control & NMS** | `discover()`, `provision()`, `readback()`, `disconnect()` (CoA / API), `apply_policy()`, `fetch_telemetry()` | **Tùy chọn theo hãng** | Dùng cho các hãng có Controller/Cloud API mở (Aruba Central, Meraki, UniFi, Omada...). Nếu `Unsupported`, hệ thống chặn gọi API và chuyển sang quy trình vận hành Runbook. |

### 4.2. Hồ sơ Thực nghiệm Phần cứng Lab đầu tiên — `HPE Networking Instant On AP22`
Kết quả khảo sát thực tế thiết bị `HPE Networking Instant On AP22` (Firmware `3.4.2.0`, quản trị qua *HPE Instant On Cloud Portal*) xác định rõ hồ sơ năng lực:
- **Tier 1 (`Supported`):**
  - Hỗ trợ *External Captive Portal*: AP22 chuyển hướng trình duyệt kèm bộ tham số phiên (`cmd=login`, `mac`, `network`, `ip`, `apmac`, `site`, `post=captive-2022.aio.cloudauth.net`, `url`).
  - Hỗ trợ cấp quyền qua `HTML_FORM_POST` tới `https://captive-2022.aio.cloudauth.net/cgi-bin/login` kết hợp **External RADIUS** (`UDP 1812` Auth và `UDP 1813` Accounting, hỗ trợ `Session-Timeout` giới hạn thời lượng phiên).
- **Tier 2 (`Unsupported`):**
  - Dòng AP22 thuộc phân khúc SMB Cloud-Managed, **không cung cấp Public API** để auto-provisioning cấu hình từ bên ngoài, không hỗ trợ `readback` tự động và không hỗ trợ lệnh ngắt phiên chủ động (`RADIUS CoA / Disconnect API`).
  - **Cách xử lý trung thực:** Khai báo toàn bộ Tier 2 của adapter `hpe_instant_on` là `Unsupported`. Việc thiết lập SSID, VLAN, External Portal, RADIUS và *Walled Garden* trên AP22 thực hiện theo **Runbook cấu hình chuẩn hóa + Snapshot Rollback** trước khi đưa vào vận hành.

### 4.3. Deployment Pattern Dự phòng: Gateway / Soft-Controller Proxy (`A2 — Option B`)
Khi triển khai thực tế tại các cửa hàng đang dùng sẵn **AP giá rẻ / WiFi Router dân dụng** không hỗ trợ *External Captive Portal* hoặc không hỗ trợ *RADIUS*:
- **Kiến trúc dự phòng:** Chuyển các AP hiện hữu sang chế độ *Bridge / Dumb AP*, đặt một **Gateway / Soft-Controller** (ví dụ thiết bị biên chạy MikroTik / OpenNDS / CoovaChilli) làm cổng chặn tập trung phía sau.
- **Lợi ích:** Gateway này sẽ nói chuyện với SWM Control Plane bằng một Adapter chuẩn Tier 1/Tier 2 duy nhất, giúp SWM vẫn thu thập dữ liệu, phân phối quảng cáo và kiểm soát băng thông mà không cần thay thế toàn bộ AP hiện có của đối tác.

### 4.4. Định hướng Mở rộng Đa hãng (Sau Checkpoint 1)
Khung `VendorAdapter` + `Capability Matrix` cho phép lần lượt bổ sung các Adapter mới (Aruba Central AOS 10, Cisco Meraki MR EXCAP/API, Ubiquiti UniFi, TP-Link Omada, MikroTik Hotspot, Ruckus...) bằng cách đăng ký một Adapter implementation mới và cấu hình Capability Profile trong `access_points`, **không sửa bất kỳ dòng logic nào của Portal Runtime hay Analytics**.

---

## 5. Mô hình Dữ liệu Chuẩn hóa (`Canonical Domain Model`), Định danh 2 Tầng & Bảo mật (`A3`, `A4`, `B4`)

### 5.1. Canonical Domain Model (Thống nhất từ CP1 → CP3 → Production)
Để tránh nợ kỹ thuật phải chuyển đổi tên bảng giữa PoC và nền tảng chính thức, hệ thống sử dụng duy nhất bộ thực thể chuẩn hóa sau ngay từ Checkpoint 1 (ở CP1 chỉ nạp tối thiểu dữ liệu mẫu, các bảng mở rộng kích hoạt dần ở CP2–CP3):

| Nhóm miền | Thực thể chuẩn hóa | Vai trò & Quy tắc bất biến |
| :--- | :--- | :--- |
| **Tổ chức & Quyền** | `tenants`, `users`, `roles`, `memberships` | Cô lập 100% theo `tenant_id`. Phân quyền RBAC gắn phạm vi `LocationScope`. |
| **Địa điểm & Hạ tầng** | `locations`, `access_points` | `locations` theo cây `Site → Building → Floor → Zone` (kèm thuộc tính địa lý City/Region). `access_points` gắn `location_id`, `ssid`, `vendor_code`, `capability_profile`, `allowed_grant_hosts`. |
| **Chiến dịch & Nội dung** | `campaigns`, `campaign_revisions`, `vouchers` | `campaign_revisions` lưu bất biến cấu hình hiển thị (`portal_flow_config` JSON Schema), chính sách (`policy_config`), lịch (`schedule_config`). `vouchers` thiết kế sẵn schema phát/redeem từ WiFi. |
| **Phiên & Mạng** | `portal_attempts`, `network_sessions`, `accounting_events` | `portal_attempts` cấp `session_token` ngẫu nhiên dùng 1 lần, có TTL, chống replay nguyên tử, pin `campaign_revision_id`. `network_sessions` tách riêng `LifecycleState` (`Pending/Active/Ended/Failed`) và `ObservationState` (`Fresh/Stale/Unknown`). |
| **Khách hàng & Pháp lý** | `leads`, `lead_submissions`, `consent_evidences` | `consent_evidences` là bảng **append-only** ghi nhận từng quyết định `AccessTerms` và `MarketingConsent`. `leads` lưu PII đã mã hóa, phân biệt mức xác thực `SelfDeclared` vs `Verified`. |
| **Phân tích & Tích hợp** | `analytics_events`, `integration_outbox` | `analytics_events` **không chứa PII thô**, lưu `source_channel` (`wifi`, `email`, `sms`...), snapshot `location_id` & `campaign_revision_id` tại thời điểm phát sinh, mọi mốc thời gian chuẩn **UTC**. |

### 5.2. Sơ đồ Quan hệ Thực thể Lõi (`Canonical ER Diagram`)

```mermaid
erDiagram
    TENANTS ||--o{ LOCATIONS : "owns"
    TENANTS ||--o{ MEMBERSHIPS : "has"
    USERS ||--o{ MEMBERSHIPS : "belongs_to"
    LOCATIONS ||--o{ ACCESS_POINTS : "hosts"
    TENANTS ||--o{ CAMPAIGNS : "runs"
    CAMPAIGNS ||--o{ CAMPAIGN_REVISIONS : "versions"
    CAMPAIGNS ||--o{ VOUCHERS : "issues"

    ACCESS_POINTS ||--o{ PORTAL_ATTEMPTS : "redirects_to"
    CAMPAIGN_REVISIONS ||--o{ PORTAL_ATTEMPTS : "pinned_by"
    PORTAL_ATTEMPTS ||--o| NETWORK_SESSIONS : "initiates"
    NETWORK_SESSIONS ||--o{ ACCOUNTING_EVENTS : "reconciles"

    PORTAL_ATTEMPTS ||--o{ LEAD_SUBMISSIONS : "captures"
    LEADS ||--o{ LEAD_SUBMISSIONS : "aggregates"
    LEADS ||--o{ CONSENT_EVIDENCES : "records"

    TENANTS ||--o{ ANALYTICS_EVENTS : "tracks"
    PORTAL_ATTEMPTS ||--o{ ANALYTICS_EVENTS : "emits"
```

### 5.3. Giải quyết bài toán MAC Randomization — Định danh 2 Tầng (`A3 — Option A`)
Do hệ điều hành hiện đại (iOS, Android, Windows) tự động xoay vòng địa chỉ MAC (*Private Wi-Fi Address*), việc đếm "User mới / User cũ" chỉ bằng MAC sẽ gây sai lệch nghiêm trọng chỉ số kinh doanh. Hệ thống giải quyết triệt để bằng mô hình **2 tầng định danh tách biệt**:
1. **Tầng 1 — `Device Visits` (Lượt thiết bị — dùng cho `SWM-DemoBasic` không có form):**
   - Băm địa chỉ MAC với khóa bí mật theo từng tenant (`client_mac_hash = HMAC(tenant_salt, mac)`).
   - Chỉ dùng để đối chiếu phiên mạng tức thời và ước lượng số thiết bị duy nhất theo ngày/chiến dịch.
   - Trên báo cáo Dashboard phải gắn nhãn tường minh là **"Ước lượng theo thiết bị (Device Visits)"** và không gộp làm danh tính con người.
2. **Tầng 2 — `Customer / Returning Lead` (Khách hàng thực — dùng cho `SWM-DemoAdvanced`):**
   - Định danh người quay lại dựa trên **SĐT / Email / Zalo ID** mà khách cung cấp qua form hoặc cổng xác thực.
   - Tách rõ 2 mức độ tin cậy: `SelfDeclared` (khách tự nhập form ở giai đoạn chưa bật OTP) và `Verified` (đã qua xác thực OTP/Zalo ở giai đoạn mở rộng).
   - **Quy tắc cứng:** Không bao giờ tự động gộp (*merge*) 2 hồ sơ khách hàng (`leads`) chỉ vì trùng địa chỉ MAC.

### 5.4. Bảo mật Hạ tầng & Privacy-by-Design (`A4 — Option A`)
- **Cô lập mạng & Fail-Closed:** Guest VLAN bị chặn hoàn toàn mọi kết nối tới mạng nội bộ doanh nghiệp, IP quản trị AP, máy chủ DB và cổng RADIUS (`UDP 1812/1813`). Mọi trạng thái bất thường (sai chữ ký vendor, hết hạn `portal_attempts`, DB gián đoạn, RADIUS từ chối) đều giữ trạng thái chặn Internet.
- **Tách bạch Consent theo mục đích:**
  - *Điều khoản truy cập WiFi (`AccessTerms`):* Bắt buộc đồng ý để được cấp mạng.
  - *Đồng ý nhận tin tiếp thị (`MarketingConsent`):* Checkbox tùy chọn, **mặc định không chọn (unchecked)**; khách từ chối nhận quảng cáo vẫn được kết nối WiFi bình thường nếu đạt điều kiện truy cập.
- **Bảo vệ & Che mờ PII:** Thông tin định danh cá nhân được mã hóa khi lưu trữ (*at-rest*), **mask mặc định** trên giao diện quản trị (ví dụ `09***123`), tách quyền xem/xuất (`pii.view` / `pii.export`) và ghi nhận nhật ký kiểm toán (*Audit Log*) mỗi lần xuất dữ liệu.
- **Kỷ luật dữ liệu trong Lab:** Toàn bộ quá trình kiểm thử từ CP1 đến CP3 trong Lab chỉ sử dụng **dữ liệu giả lập (synthetic data)**; không đưa SĐT, email hay địa chỉ MAC thật của người dùng cuối lên kho lưu trữ mã nguồn hoặc tài liệu công khai.

---

## 6. Lộ trình Chi tiết (`Checkpoint 1 → 2 → 3 → Advanced`) & Tiêu chí Nghiệm thu (`B1`, `B2`, `B3`)

```mermaid
flowchart LR
    CP1["Checkpoint 1<br/>Hardware-First & Vendor Abstraction<br/>(AP22 + RADIUS + Fail-Closed)"] --> CP2["Checkpoint 2<br/>Core Software & Extensible Portal<br/>(2a: Fast-Spike HTML -> 2b: JSON Schema Engine)"]
    CP2 --> CP3["Checkpoint 3 (Lab Scope)<br/>Connect Marketing & Analytics<br/>(5 Core Live Modules + 3 Schema-Ready)"]
    CP3 --> ADV["Checkpoint Advanced<br/>AI Optimization, No-Code Builder,<br/>Multi-Vendor NMS & HA/DR"]
```

### 6.1. Checkpoint 1: Hardware-First & Multi-Vendor Foundation (`B1 — Option A`)
- **Mục tiêu:** Chứng minh nền tảng kết nối thật với phần cứng **HPE Networking Instant On AP22**, cô lập mạng an toàn và định hình bộ khung trừu tượng đa hãng.
- **Phạm vi thực hiện:**
  - Dựng khung `VendorAdapter` (Tier 1 + Capability Matrix) và `Canonical Domain Model` mức tối thiểu (1 Tenant, 1 Location, 1 AP22, 1 Default Campaign).
  - Thiết lập mạng Lab: Guest VLAN cô lập, Walled Garden, TLS/HTTPS cho Portal Entry, luồng `HTML_FORM_POST` + `RADIUS Auth/Accounting` (`UDP 1812/1813`).
  - Xây dựng quy trình **Snapshot Rollback** cho cấu hình AP22 và máy chủ Lab.
- **Tiêu chí nghiệm thu bắt buộc (`Definition of Done — CP1`):**
  1. **Kiến trúc Adapter sạch:** Lớp lõi có `0` câu lệnh `if vendor == ...`; mọi thao tác qua `VendorAdapter` và khai báo trung thực `Tier 2 = Unsupported` cho AP22.
  2. **Kiểm thử phần cứng thật `3/3` OS:** Trên **AP22 thật**, cả 3 thiết bị `iOS`, `Android` và `Windows` tự bật cửa sổ Captive Portal (`CNA`), đồng ý điều khoản và ra được Internet; từ chối hoặc hết hạn token thì giữ chặn.
  3. **Kiểm chứng Fail-Closed & Cô lập mạng:** Tắt service Portal hoặc tắt RADIUS đều chặn truy cập Internet (không Fail-Open); thiết bị trên Guest VLAN không ping/truy cập được mạng nội bộ, SSH, DB hay cổng RADIUS.
  4. **Đối chiếu Log & Rollback:** Đối chiếu khớp bản ghi phiên giữa `analytics_events` / `network_sessions` và log RADIUS Accounting / Cloud Portal trong ngưỡng sai số **`UTC ±5s`**; chạy thử quy trình khôi phục **Snapshot Rollback** thành công.

### 6.2. Checkpoint 2: Core Software & Extensible Portal (`B2 — Hybrid Option B → Option A`)
- **Mục tiêu:** Giải quyết trọn vẹn **2 Case Studies cơ bản** trên phần cứng AP22 thật, đồng thời hoàn thiện kiến trúc mở cho các kịch bản kinh doanh tương lai.
- **Chiến lược triển khai 2 nhịp (đáp ứng yêu cầu test nhanh trong nghiên cứu nhưng không để lại nợ kỹ thuật):**
  - **Nhịp 2a — Research Fast-Spike (`Option B`):** Xây dựng nhanh 2 giao diện/luồng HTML tách biệt để kiểm chứng ngay trải nghiệm hiển thị trên CNA di động qua AP22:
    1. **`SWM-DemoBasic`:** Hiển thị quảng cáo (Banner/Ảnh) → Khách bấm *"Kết nối WiFi"* → Cấp mạng & chuyển hướng về trang đích Ads.
    2. **`SWM-DemoAdvanced`:** Hiển thị Banner + Form thu thập thông tin (Họ tên, SĐT, tùy chọn ghi nhận đồng ý tách biệt) → Khách điền & bấm *"Kết nối WiFi"* → Lưu `Lead` + `ConsentEvidence` → Cấp mạng & chuyển hướng trang đích Ads.
  - **Nhịp 2b — Kiến trúc hóa Mở rộng (`Option A`):** Hợp nhất 2 demo trên vào một **Config-Driven Template Engine (JSON Schema)** đọc cấu hình từ `campaign_revisions.portal_flow_config`. Kiến trúc này chia trang Portal thành các khối thành phần khai báo được (*Header/Media*, *Content/Video Timer*, *Form Schema*, *Consent Block*, *Action/Redirect*).
- **Đường mở cho Case Studies tương lai (không sửa lõi Portal):** Nhờ `portal_flow_config`, các kịch bản sau chỉ cần bổ sung component renderer mới:
  - *WiFi Check-in Event* (điền tên + mã check-in).
  - *WiFi Agenda* (xem lịch trình → kết nối → chuyển hướng trang Agenda).
  - *WiFi Survey* (trả lời câu hỏi khảo sát → kết nối).
  - *WiFi Marketing Video* (xem tối thiểu `n` giây mới mở khóa nút kết nối).
  - *OTP / Zalo OA / Social Login* (cắm thêm bước xác thực vào `AuthStep`).
- **Tiêu chí nghiệm thu (`Definition of Done — CP2`):**
  - Cả `SWM-DemoBasic` và `SWM-DemoAdvanced` chạy thông suốt trên AP22 thật (`iOS`/`Android`/`Windows`), dữ liệu cấu hình đọc từ DB JSON Schema.
  - Dữ liệu form từ `SWM-DemoAdvanced` lưu đúng vào `leads` + `consent_evidences` (tách `AccessTerms` và `MarketingConsent`), **không có PII thô** trong log hệ thống hay `analytics_events`.
  - Việc bấm nút submit form khi chưa được RADIUS/AP22 xác nhận không đánh dấu phiên `Active`.

### 6.3. Checkpoint 3: Connect Marketing — Quản trị & Phân tích (`B3 — Option A`)
Xác định rõ ranh giới **"một phần Checkpoint 3"** thực hiện trong giai đoạn Lab:

- **Phần A — 5 Hạng mục Triển khai thật trên giao diện Admin (dữ liệu live từ AP22):**
  1. **Quản lý Hiệu quả Quảng cáo:** Thống kê `Impression`, `Click`, `CTR (%)` theo chiến dịch và khoảng thời gian.
  2. **Theo dõi Lưu lượng (*Traffic*):** Biểu đồ traffic theo giờ trong ngày, theo ngày và danh sách ngày/khung giờ cao điểm (*Top Traffic*).
  3. **Phân tách `User mới vs. User cũ`:** Hiển thị rạch ròi 2 chỉ số theo nguyên tắc `A3` (*Device Visits* ước lượng từ `client_mac_hash` cho Basic và *Returning Leads* từ SĐT/Email cho Advanced).
  4. **Quản lý Dữ liệu Khách hàng (`Lead CRM cơ bản`):** Danh sách khách hàng thu được từ `SWM-DemoAdvanced`, tìm kiếm/lọc theo chiến dịch & trạng thái consent, che mờ SĐT mặc định (`09***123`), hỗ trợ xuất file CSV/Excel an toàn.
  5. **Quản lý Campaign & KPI cơ bản:** Giao diện tạo/sửa/bật-tắt cấu hình cho `SWM-DemoBasic` & `SWM-DemoAdvanced` (thay banner, thay link đích, bật tắt trường form) và theo dõi tiến độ KPI (*Target vs. Actual Click/Impression*).

- **Phần B — 3 Hạng mục Thiết kế sẵn Schema & API (chưa xây UI đầy đủ ở Lab):**
  6. **Thống kê theo Vị trí Địa lý (`Location / City / Map`):** Đã có sẵn `locations` phân cấp và snapshot `location_id` trong `analytics_events`; chưa dựng bản đồ nhiều tỉnh thành vì Lab chỉ có 1 AP22.
  7. **Thống kê theo `Source Campaign` (`WiFi`, `Email`, `SMS`...):** Đã có sẵn trường `source_channel` và API ingest chuẩn hóa; chưa kết nối cổng gửi Email/SMS ngoài.
  8. **Quản lý `e-Voucher / Đơn hàng` cơ bản:** Đã có sẵn thiết kế bảng `vouchers` và Webhook/API tích hợp POS; chưa xây phân hệ quản lý đơn hàng/call/shipping thương mại.

- **Tiêu chí nghiệm thu (`Definition of Done — CP3 Lab`):**
  - Vòng lặp khép kín hoạt động thực tế: Admin cập nhật banner hoặc trường form trên giao diện quản trị → Khách kết nối AP22 thấy ngay giao diện mới → Sau khi kết nối thành công, Dashboard tự cập nhật số `Impression`, `Click`, `CTR`, `Traffic` theo giờ/ngày, `New vs. Returning` và xuất được danh sách `Lead` (đã kiểm tra mask PII & consent).

### 6.4. Checkpoint Advanced (Tầm nhìn Dài hạn)
- Tích hợp **AI & Smart Targeting:** Cá nhân hóa nội dung banner theo khung giờ, lịch sử quay lại, hành vi và tự động tối ưu tỷ lệ chuyển đổi.
- **No-Code Visual Page Builder:** Giao diện kéo-thả hoàn chỉnh đặt lên trên `portal_flow_config` JSON Schema của CP2.
- **Full Multi-Vendor NMS & Auto-Provisioning:** Kích hoạt Tier 2 Adapter cho các hãng có API (Aruba Central, Meraki, UniFi, Omada), quản lý hàng nghìn AP tập trung, cảnh báo sức khỏe mạng thời gian thực và hỗ trợ **Gateway/Soft-Controller Proxy** cho điểm bán dùng AP phổ thông.
- **Scale & High Availability:** Cụm phân tán đa vùng, bộ đệm hiệu năng cao, hàng đợi xử lý sự kiện lưu lượng lớn cho mô hình *Regional Size* và *WiFi City*.

---

## 7. Ánh xạ Lộ trình Nghiên cứu với Quy trình Triển khai 5 Bước

| Giai đoạn Triển khai | Trạng thái / Checkpoint tương ứng | Trọng tâm kỹ thuật & Vận hành |
| :--- | :--- | :--- |
| **1. Brief** | Đầu vào trước CP1 | Khảo sát mặt bằng, số lượng/chủng loại AP, băng thông, topology mạng, concept chiến dịch của đối tác. |
| **2. Test Lab** | **CP1 → CP2 → CP3 (Lab Scope)** | Kiểm chứng trên **1 AP22 thật** tại phòng Lab với dữ liệu giả lập, Pass `3/3` OS, Fail-Closed, 2 Demo + 5 màn hình Analytics/CMS/Lead cốt lõi. |
| **3. Test Small Size** | Pilot 1 cửa hàng (Mở rộng CP3) | Chạy onsite trên **người dùng thật**; kích hoạt chính thức **Tech Stack Production**, chính sách bảo vệ PII/Consent pháp lý, theo dõi độ ổn định đường truyền và hiệu quả Ads thực. |
| **4. Test Regional Size** | Scale 1 khu vực / 1 thành phố | Bật đầy đủ báo cáo địa lý (`Location / City Map`), quản lý đa chuỗi cửa hàng (*Multi-Tenant*), mở rộng khả năng chịu tải hệ thống và đồng bộ đa nhóm AP. |
| **5. Connection** | Vận hành diện rộng | Kết nối toàn bộ hệ thống AP đa hãng của đối tác (qua Tier 1/Tier 2 Adapter hoặc Soft-Controller Proxy) vào nền tảng tập trung kèm SLA vận hành mạng & quảng cáo 24/7. |
