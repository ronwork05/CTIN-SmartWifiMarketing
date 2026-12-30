# 02 — System Architecture (SA) — CTIN Smart WiFi Marketing (SWM)

| Thuộc tính | Giá trị |
| :--- | :--- |
| **Mã tài liệu** | `SWM-PLN-02` |
| **Đối tượng đọc chính** | Architect, Dev, Network |
| **Trạng thái** | `Active Baseline v2.0` (lập `2026-12-16`) |
| **Liên quan** | [00](./00-brainstorm.md) · [01](./01-enterprise-architecture-and-roadmap.md) · [03](./03-system-design-document.md) · [04](./04-hardware-abstraction-and-adapter-spec.md) · [05](./05-data-and-analytics-model.md) · [07](./07-snapshot-rollback-and-recovery-strategy.md) · [08](./08-architecture-decision-records.md) |

---

## 1. Kiến trúc phân tầng tổng thể

Ba tầng trách nhiệm tách bạch: **Data Plane** (thực thi mạng) ↔ **Edge/Captive Entry** (tiếp nhận lưu lượng khách) ↔ **Control Plane** (điều phối nghiệp vụ).

```mermaid
flowchart TB
    subgraph DP["Data Plane - Điểm bán / Lab Network"]
        Guest["Thiết bị khách: iOS, Android, Windows"]
        AP["Access Point: HPE Instant On AP22 hoặc đa hãng"]
        FW["Guest VLAN và Firewall: cô lập nội bộ, Walled Garden"]
    end

    subgraph EDGE["Edge và Captive Entry"]
        NGX["Nginx: HTTPS 443, TLS Termination, Rate Limit"]
    end

    subgraph CP["Control Plane - SWM Core Platform"]
        DEL["Delivery: Portal Runtime"]
        ADP["VendorAdapter: Tier 1 và Tier 2"]
        CMS["CMS: Campaign Resolver, Template Engine"]
        LEAD["Lead và Consent"]
        ANA["Analytics: Event Ingest, KPI"]
        NMS["NMS: Tenant, Location, AP Inventory"]
        HOOK["Integration Hooks: Webhook, Export"]
        AAA["RADIUS AAA: FreeRADIUS 1812 và 1813"]
        DB[("PostgreSQL")]
    end

    Guest -->|"1. Kết nối Guest SSID"| AP
    AP -->|"2. Pre-auth block và redirect CNA"| NGX
    FW --- AP
    NGX -->|"3. Portal Entry"| DEL
    DEL <-->|"4. Parse và validate vendor context"| ADP
    DEL <-->|"5. Resolve Campaign và Flow Config"| CMS
    DEL -->|"6. Ghi Consent và Lead"| LEAD
    DEL -->|"7. Trả Grant Action"| Guest
    Guest -->|"8. Gửi Grant Action tới AP hoặc Cloud Auth"| AP
    AP <-->|"9. RADIUS Auth 1812 và Acct 1813"| AAA
    AAA -->|"10. Accounting Start, Update, Stop"| ANA
    DEL -->|"11. Phát Analytics Event"| ANA
    NMS -->|"12. Capability và Inventory"| ADP
    LEAD -->|"13. Export và Webhook theo Consent"| HOOK
    DEL --- DB
    ANA --- DB
    LEAD --- DB
    CMS --- DB
    AAA --- DB
```

| Tầng | Thành phần | Trách nhiệm | Không được làm |
| :--- | :--- | :--- | :--- |
| **Data Plane** | AP, switch, Guest VLAN, firewall | Chặn pre-auth, cô lập VLAN, Walled Garden, ép `Session-Timeout`, phát Accounting | Chứa logic nghiệp vụ marketing |
| **Edge** | Nginx | TLS, rate limit, gắn `X-Request-ID`/`X-Forwarded-For`, trả `503` Fail-Closed khi backend lỗi | Tự cấp quyền mạng |
| **Control Plane** | 7 module + PostgreSQL | Resolve ngữ cảnh, render, thu Lead/Consent, ghi sự kiện, đối soát | Tin dữ liệu do trình duyệt gửi |

---

## 2. Năm Bất biến Kiến trúc (Architectural Invariants)

| # | Bất biến | Phát biểu | Cách kiểm chứng |
| :-: | :--- | :--- | :--- |
| **INV-1** | **Control/Data Plane Separation** | Bấm "Kết nối WiFi"/submit form (`GRANT_INITIATED`, `network_sessions=PENDING`) **không** đồng nghĩa đã có Internet. `ACTIVE` chỉ khi có bằng chứng từ Data Plane (RADIUS Accounting `Start` hoặc xác nhận thiết bị). | `TC-CP1-07`, `TC-CP2-02` |
| **INV-2** | **Zero-Trust & Fail-Closed** | Không tin `tenant_id`, `location_id`, `grant_url` từ client; resolve từ binding phía server. Đích cấp quyền ∈ allowlist (`https` + `allowed_grant_hosts_json`). Mọi lỗi (token, DB, Adapter, RADIUS) giữ trạng thái chặn. | `TC-CP1-05..09` |
| **INV-3** | **Capability Truth** | Mọi thao tác thiết bị phải qua `Supported / Unsupported / Unknown`. Cấm giả lập thành công khi `Unsupported`/`Unknown`. | `TC-CP1-10` |
| **INV-4** | **Privacy-by-Design** | `ACCESS_TERMS` tách `MARKETING`; PII mã hóa at-rest, mask mặc định; **không** PII thô (tên, SĐT, email, MAC thô) trong log hoặc `analytics_events`. | `TC-CP2-05..07` |
| **INV-5** | **Vendor-Agnostic Core** | Lõi có `0` `if vendor == ...`; mọi khác biệt hãng nằm trong Adapter. | `TC-CP1-11` |

---

## 3. Kiến trúc 7 Module Phần mềm

> Tương ứng 5 module tham chiếu (`CMS`, `Delivery`, `Analytics`, `RADIUS`, `NMS`) cộng 2 module bổ sung theo `A4`/`A6`: `Lead & Consent`, `Integration Hooks`. Tất cả là **module logic trong một Modular Monolith** (xem [03](./03-system-design-document.md)).

| Module | Trách nhiệm | Dữ liệu sở hữu (bảng) | Giai đoạn |
| :--- | :--- | :--- | :---: |
| **Delivery** | Portal Runtime: nhận redirect, tạo `portal_attempts`, render, nhận quyết định, trả Grant Action | `portal_attempts`, `network_sessions` (tạo `PENDING`) | CP1–CP2 |
| **CMS** | Campaign, revision, Resolver, Template Engine, KPI target | `campaigns`, `campaign_revisions`, `vouchers` | CP1 (default) → CP3 |
| **RADIUS/AAA** | Auth/Accounting theo RFC 2865/2866; `FreeRADIUS` + `rlm_sql` | `accounting_events` (+ bảng `radacct` của FreeRADIUS) | CP1 |
| **NMS** | Tenant, Location, AP inventory, Capability profile | `tenants`, `locations`, `access_points`, `users`, `roles`, `memberships` | CP1 → CP2 (`CP2-0` NMS Dashboard) → CP3 |
| **Lead & Consent** | Lead, submission, bằng chứng consent, DSR/retention | `leads`, `lead_submissions`, `consent_evidences` | CP2 |
| **Analytics** | Ingest/dedupe sự kiện phi-PII, tổng hợp KPI | `analytics_events` | CP1 (ghi) → CP3 (báo cáo) |
| **Integration Hooks** | Webhook, Outbox, Export | `integration_outbox`, `audit_logs` (export) | CP3 (schema-ready) |

### 3.1. Ma trận giao tiếp giữa các module

| Từ \ Đến | Delivery | CMS | AAA | NMS | Lead | Analytics | Hooks | VendorAdapter |
| :--- | :-: | :-: | :-: | :-: | :-: | :-: | :-: | :-: |
| **Delivery** | — | gọi (resolve) | đọc trạng thái | gọi (resolve AP) | gọi (ghi) | gọi (phát event) | — | gọi |
| **CMS** | — | — | — | gọi (target) | — | — | — | — |
| **AAA** | — | — | — | — | — | phát event | — | — |
| **NMS** | — | — | — | — | — | — | — | gọi (Tier 2) |
| **Lead** | — | — | — | — | — | phát event | ghi Outbox | — |
| **Analytics** | — | đọc | — | đọc | đọc (đếm) | — | — | — |
| **Hooks** | — | — | — | — | đọc | đọc | — | — |

Quy tắc: module chỉ gọi nhau qua **service interface** của module đích (không truy cập trực tiếp bảng của module khác, trừ Analytics đọc có kiểm soát).

---

## 4. Deployment Topology theo 3 giai đoạn

### 4.1. Giai đoạn `Test Lab` — 1 AP22 + 1 Lab VM

```mermaid
flowchart TB
    subgraph TERM["Thiết bị đầu cuối"]
        T1["iOS"]
        T2["Android"]
        T3["Windows"]
    end

    subgraph NET["Mạng Lab"]
        AP22["HPE Instant On AP22 - SSID #CTIN-Lab-DemoBasic, #CTIN-Lab-DemoAdvanced"]
        SW["Switch: Tagged Guest VLAN guest-vlan-id"]
        FWL["Firewall hoặc UFW: ACL 2 lớp"]
        CLOUD["HPE Instant On Cloud Portal: quản trị AP22"]
    end

    subgraph VM["Lab VM Ubuntu - Docker Compose, NTP Etc/UTC"]
        NGX["Nginx TLS 443"]
        API["SWM Backend: FastAPI"]
        ADMIN["Admin UI: Next.js"]
        FRAD["FreeRADIUS UDP 1812/1813"]
        PG[("PostgreSQL 16")]
    end

    T1 --> AP22
    T2 --> AP22
    T3 --> AP22
    AP22 --- SW
    SW --- FWL
    FWL -->|"TCP 443 tới lab-ip"| NGX
    FWL -.->|"chỉ mở 1812/1813 giữa ap22-mgmt-ip và lab-ip"| FRAD
    AP22 -. "quản trị" .-> CLOUD
    NGX --> API
    NGX --> ADMIN
    API --> PG
    FRAD --> PG
```

- **1 Tenant, 1 Location, 1 AP22, 1 Default Campaign** (nạp seed giả lập).
- **2 SSID / 1 Guest VLAN**: một SSID cho `SWM-DemoBasic`, một cho `SWM-DemoAdvanced`.
- **TLS:** Local Lab Root CA cài lên 3 OS test (Let's Encrypt DNS-01 là tùy chọn). Giá trị thật (`<lab-ip>`, `<guest-vlan-id>`, `<portal-domain>`) **chỉ** lưu ngoài repo; xem [09](./09-risks-assumptions-and-open-items.md) `A-LAB-*`.
- **Admin UI (`admin-ui/`, khởi tạo từ `CP2-0`):** Chạy trên kênh HTTPS quản trị tách biệt (`<admin-domain>:443` hoặc `<lab-ip>:8443`, **không** thêm vào `Allowed Domains` của AP22), bảo vệ bằng Nginx IP allowlist (`allow <admin-lan-cidr>; deny <ap22-mgmt-ip>; deny all;`) và quy tắc UFW chặn lưu lượng từ Guest SSID/`<ap22-mgmt-ip>` ngay cả trong chế độ `A-LAB-01` (`AP-NAT + Restricted`).

### 4.2. Giai đoạn `Test Small Size` — 1 cửa hàng thật

- Một Tenant thật (hoặc Tenant demo) + 1 Location + vài AP; Lab VM nâng lên **máy chủ/VM production nhỏ** (vẫn Docker Compose), bật backup theo `07` §5.
- Bật đầy đủ Consent/PII pháp lý; người dùng thật.
- Kênh quản trị: `Admin UI` qua HTTPS riêng, MFA cho quản trị.

### 4.3. Giai đoạn `Test Regional Size` / `Connection`

- Nhiều Tenant/Location; tách DB và ứng dụng thành các node; bổ sung `Redis` (rate-limit/cache), event bus (`Redis Streams` hoặc `Kafka`), `ClickHouse` cho OLAP; `Kubernetes` khi cần HA.
- Đấu nối AP đa hãng (Tier 1/Tier 2) hoặc **Gateway/Soft-Controller Proxy** ([04](./04-hardware-abstraction-and-adapter-spec.md) §5).

| Tiêu chí | Test Lab | Small Size | Regional/Connection |
| :--- | :--- | :--- | :--- |
| Dữ liệu | Giả lập (synthetic) | Người dùng thật | Người dùng thật |
| Hạ tầng | 1 VM, Docker Compose | 1 VM/server nhỏ | Cụm đa node |
| AP | 1 (AP22) | Vài AP | Hàng trăm–hàng nghìn, đa hãng |
| Backup/DR | Snapshot thủ công | Backup tự động | HA + DR |

---

## 5. An toàn mạng, Threat Model & Privacy-by-Design

### 5.1. Cô lập mạng bắt buộc (ACL 2 lớp)

| Lớp | Vị trí | Quy tắc |
| :--- | :--- | :--- |
| **Lớp 1** | Cloud Portal / AP22 (pre-auth) | Chỉ mở DNS/DHCP, `TCP 443` tới `<lab-ip>` và `Allowed Domains` (Walled Garden) tối thiểu; **tắt Fail-Open/Bypass**. |
| **Lớp 2** | Switch/Firewall/UFW sau AP | Guest VLAN **bị chặn** tới: mạng nội bộ, IP quản trị AP22, `<core-uplink>` (uplink nội bộ), SSH `22`, PostgreSQL `5432`, RADIUS `1812/1813`. Chỉ cho phép `1812/1813` giữa `<ap22-mgmt-ip>` ↔ `<lab-ip>`. |

> Mọi giá trị cụ thể là placeholder; không đưa IP/VLAN/hostname nội bộ thật vào repo.

### 5.2. Threat Model (Captive Portal)

| # | Mối đe dọa | Loại (STRIDE) | Biện pháp | Kiểm chứng |
| :-: | :--- | :-: | :--- | :--- |
| T1 | **Open Redirect** qua `url`/grant target | T, S | Allowlist `https` + `allowed_grant_hosts_json`; không echo `url` thô | `TC-CP2-08` |
| T2 | **Replay** `session_token` | T, R | Token ngẫu nhiên, lưu hash, TTL, `UPDATE ... WHERE status='RENDERED' AND expires_at>NOW()` nguyên tử | `TC-CP1-06` |
| T3 | **Spoofed Tenant/Location** | S, E | Resolve từ `access_points` binding phía server; bỏ qua mọi `tenant_id` client | `TC-CP2-09` |
| T4 | **Guest-to-LAN pivot** | E, I | Guest VLAN + ACL 2 lớp; kiểm tra chặn bằng probe | `TC-CP1-08` |
| T5 | **RADIUS spoofing/leak** | S, I | Shared secret mạnh ngoài repo; chỉ mở 1812/1813 từ `<ap22-mgmt-ip>`; SQL chỉ authorize phiên `GRANT_INITIATED` trong cửa sổ ngắn | `TC-CP1-07` |
| T6 | **PII leakage** (log, event, export) | I | Không PII thô trong log/event; mask; mã hóa at-rest; audit mọi export | `TC-CP2-05..07`, `TC-CP3-06` |
| T7 | **CSV Formula Injection** | T | Prefix `'` cho ô bắt đầu `= + - @`; test | `TC-CP3-07` |
| T8 | **Brute force/Enumeration** (form, login quản trị) | D, I | Rate limit; lỗi chung; MFA quản trị | `TC-CP2-09` |
| T9 | **XSS/CSRF** trên Portal & Admin | T | CSP, escape Jinja2, CSRF token, `SameSite` | `TC-CP2-08` |
| T10 | **Sai lệch đồng hồ** phá đối soát log | R | NTP `Etc/UTC`, lưu UTC, cảnh báo drift | `TC-CP1-12` |

### 5.3. Privacy-by-Design
- **Tách mục đích:** `ACCESS_TERMS` (bắt buộc để có mạng) ≠ `MARKETING` (mặc định **không chọn**; từ chối vẫn có WiFi).
- **Tối thiểu dữ liệu:** Chỉ thu field khai báo trong `portal_flow_config`; PII mã hóa at-rest; mask `09***123`; quyền `pii.view`/`pii.export` tách riêng; `consent_evidences` append-only.
- **Lab:** Chỉ dùng dữ liệu giả lập; không đưa SĐT/Email/MAC thật vào repo hoặc tài liệu.

---

## 6. Yêu cầu Phi chức năng (NFR)

> Giá trị định lượng là **mục tiêu Lab/Small Size**, sẽ chốt chính thức sau khi có số đo thực tế (xem [09](./09-risks-assumptions-and-open-items.md), `TBD-03`).

| Mã | Nhóm | Yêu cầu | Mục tiêu (Lab → Small Size) |
| :--- | :--- | :--- | :--- |
| **NFR-01** | Hiệu năng | Portal Entry → render (p95, nội mạng Lab) | ≤ `500 ms` (Lab), ≤ `800 ms` (Small Size) |
| **NFR-02** | Hiệu năng | Quyết định → Grant Action trả về (p95) | ≤ `500 ms` |
| **NFR-03** | Hiệu năng | Truy vấn Dashboard (bounded aggregate, p95) | ≤ `2 s` |
| **NFR-04** | Khả dụng | Portal + RADIUS (giờ vận hành) | ≥ `99.0%` Small Size (Lab: best-effort) |
| **NFR-05** | An toàn | Fail-Closed khi lỗi bất kỳ thành phần | `100%` ca kiểm thử chặn Internet |
| **NFR-06** | Cô lập | Tenant isolation, chống IDOR chéo tenant | `0` truy cập chéo trong test |
| **NFR-07** | Thời gian | NTP `Etc/UTC`, sai lệch đối soát | `±5 s` |
| **NFR-08** | Quan sát | JSON log có `request_id`, `correlation_id`, UTC; metric & healthcheck | Bắt buộc từ CP1 |
| **NFR-09** | Kiểm toán | `audit_logs` cho thao tác quản trị, export PII | Bắt buộc từ CP2/CP3 |
| **NFR-10** | Tương thích | CNA iOS/Android/Windows; Portal ≤ `150 KB` tải đầu, JS tối thiểu | Pass `3/3` OS |
| **NFR-11** | Khôi phục | `RTO`/`RPO` theo giai đoạn | Xem [07](./07-snapshot-rollback-and-recovery-strategy.md) §5 |
| **NFR-12** | Mở rộng | Thêm Adapter/flow mới không sửa lõi | Kiểm chứng `TC-CP2-10` |
