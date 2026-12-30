# 01 — Enterprise Architecture & Lộ trình (EA & Roadmap) — CTIN Smart WiFi Marketing (SWM)

| Thuộc tính | Giá trị |
| :--- | :--- |
| **Mã tài liệu** | `SWM-PLN-01` |
| **Đối tượng đọc chính** | PO / Lãnh đạo, PM, BA, Architect |
| **Trạng thái** | `Active Baseline v2.0 — Clean-Slate Rebuild` (lập ngày `2026-12-16`) |
| **Nguồn quyết định** | [00-brainstorm.md](./00-brainstorm.md) (`A1..A6`, `B1..B4`), đã được PO duyệt |
| **Tài liệu liên quan** | [00](./00-brainstorm.md) · [02](./02-system-architecture.md) · [03](./03-system-design-document.md) · [04](./04-hardware-abstraction-and-adapter-spec.md) · [05](./05-data-and-analytics-model.md) · [06](./06-lab-test-matrix-and-acceptance.md) · [08](./08-architecture-decision-records.md) · [09](./09-risks-assumptions-and-open-items.md) |

---

## 1. Bối cảnh kinh doanh, Pain Points & Value Proposition

### 1.1. Bối cảnh
Mạng Free WiFi tại điểm bán là **điểm chạm (touchpoint) vật lý mạnh nhất** để nhận diện và giữ chân khách hàng: khách hàng chủ động kết nối, ở lại đủ lâu và sẵn sàng đổi thông tin lấy quyền truy cập Internet. SWM biến điểm chạm này thành kênh **quảng cáo + thu thập dữ liệu + đo lường retention** cho doanh nghiệp.

### 1.2. Đối tác mục tiêu
Chuỗi cửa hàng bán lẻ, F&B, bệnh viện/phòng khám, trung tâm thương mại, bến xe/nhà ga, tổ chức sự kiện và các điểm kinh doanh công cộng.

### 1.3. Pain Points → Giá trị mang lại

| # | Nỗi đau của đối tác | Giá trị SWM mang lại | Năng lực nền tảng tương ứng |
| :-: | :--- | :--- | :--- |
| 1 | Mất khách tiềm năng mỗi ngày, không biết khách là ai | Nhận diện & thu thập lead có Consent tại điểm chạm WiFi | `Delivery` + `Lead & Consent` |
| 2 | Không có SĐT/Email để remarketing | Form dữ liệu, sau này OTP/Zalo/Social; xuất dữ liệu qua Hook | `Lead & Consent` + `Integration Hooks` |
| 3 | Không đo được tỷ lệ khách quay lại | `Device Visits` (ước lượng) và `Returning Lead` (định danh thật) tách bạch | `Analytics` (định danh 2 tầng, xem `05`) |
| 4 | Chi phí Facebook/TikTok Ads tăng cao | Kênh quảng cáo sở hữu, chi phí biên thấp, đo CTR trực tiếp | `CMS` + `Delivery` + `Analytics` |
| 5 | Thiếu Loyalty CRM gắn điểm chạm vật lý | Lead + e-Voucher cơ bản + Webhook/Export nối CRM/POS | `Integration Hooks` |

---

## 2. Mô hình kinh doanh & Phạm vi CTIN (`A1`, `ADR-002`)

### 2.1. Mô hình: Managed Service trước — Multi-Tenant Core sẵn sàng SaaS
- **Giai đoạn khởi đầu:** CTIN vận hành tập trung theo hợp đồng dự án/thuê bao: cung cấp **thiết bị/phần cứng**, **phần mềm**, **đường truyền Internet** và **dịch vụ vận hành** (vận hành quảng cáo + vận hành mạng).
- **Lõi nền tảng:** Multi-Tenant ngay từ ngày đầu, cô lập theo `Tenant → Location → Access Point`. Mọi bảng nghiệp vụ mang `tenant_id`; mọi truy vấn kiểm tra tenant phía server.
- **Đường tiến hóa không đập lõi:** `Managed Service (CTIN vận hành)` → `License theo AP` → `White-label` → `Self-Service SaaS`. Chuyển pha chỉ bật thêm UI/RBAC tự phục vụ và quota tenant, không đổi schema hay Adapter.

### 2.2. Phạm vi CTIN cung cấp

| Hạng mục | Nội dung | Ghi chú |
| :--- | :--- | :--- |
| Phần cứng | AP (khởi đầu `HPE Networking Instant On AP22`), switch, gateway tùy mô hình | Đa hãng qua Adapter ([04](./04-hardware-abstraction-and-adapter-spec.md)) |
| Phần mềm | 7 module SWM (xem [02](./02-system-architecture.md)) | Tech Stack: [03](./03-system-design-document.md) |
| Đường truyền | Internet cho điểm bán | Ngoài phạm vi phần mềm Lab |
| Dịch vụ vận hành | Vận hành quảng cáo, vận hành mạng, giám sát | Runbook: [07](./07-snapshot-rollback-and-recovery-strategy.md) |

---

## 3. Business Capability Map (`A6`, `ADR-006`)

Lõi sản phẩm **gọn và ổn định**; nghiệp vụ ngoài lõi nối qua **Integration Hooks**, không xây All-in-One CRM/E-commerce.

```mermaid
flowchart TB
    subgraph CORE["In-Core SWM"]
        C1["Captive Portal & Cấp quyền mạng Fail-Closed"]
        C2["Ad Delivery: Banner, Video, HTML, Survey, Event"]
        C3["Lead & Consent Capture"]
        C4["Analytics & KPI: Impression, Click, CTR, Traffic, New vs Returning"]
        C5["Campaign Management & Template Engine"]
        C6["e-Voucher cơ bản: phát mã và ghi nhận redeem"]
        C7["Network & AP Inventory, RADIUS AAA"]
    end

    subgraph HOOKS["Integration Hooks (ngoài lõi)"]
        H1["Webhook và Event Outbox"]
        H2["Export API CSV/Excel"]
        H3["Attribution: source_channel / UTM"]
    end

    subgraph EXT["Hệ thống bên ngoài của đối tác"]
        E1["CRM / Loyalty"]
        E2["POS / Đơn hàng"]
        E3["Zalo OA / ZNS"]
        E4["Email / SMS Remarketing"]
    end

    C3 --> H1
    C3 --> H2
    C4 --> H3
    C6 --> H1
    H1 --> E1
    H1 --> E2
    H2 --> E1
    H1 --> E3
    H3 --> E4
```

| Nhóm | Năng lực | Trạng thái trong Lab (CP1–CP3) |
| :--- | :--- | :--- |
| **In-Core** | Captive Portal, Ad Delivery, Lead & Consent, Analytics/KPI, Campaign, AAA, Inventory | Làm thật (CP1–CP3, xem §4) |
| **In-Core (cơ bản)** | e-Voucher: phát mã, ghi nhận redeem | Chỉ thiết kế Schema/API (`#8` của CP3) |
| **Hooks** | Webhook, Export, `source_channel` | `source_channel` + Outbox: schema-ready; Export CSV Lead: làm thật (`#4`) |
| **Ngoài lõi** | CRM automation, POS/đơn hàng, gửi Email/SMS hàng loạt | Không xây; nối qua Hook |

---

## 4. Lộ trình 4 mốc: CP1 → CP2 → CP3 (Lab 5+3) → CP-ADV

```mermaid
flowchart LR
    CP1["CP1<br/>Hardware-First và Vendor Abstraction<br/>AP22, RADIUS, Fail-Closed"] --> CP2["CP2<br/>Core Software và Extensible Portal<br/>2a Fast-Spike, 2b JSON Schema Engine"]
    CP2 --> CP3["CP3 Lab Scope<br/>Connect Marketing<br/>5 Live + 3 Schema-Ready"]
    CP3 --> ADV["CP-ADV<br/>AI, No-Code Builder,<br/>Multi-Vendor NMS, HA/DR"]
```

### 4.1. Bảng tổng quan Checkpoint

| Mốc | Mục tiêu | Phạm vi chính | Quyết định | Tài liệu chi tiết |
| :--- | :--- | :--- | :---: | :--- |
| **CP1** *(Done & PO Signed-off `2026-12-24`)* | Hardware-First & Multi-Vendor Foundation | Khung `VendorAdapter` Tier 1; E2E thật trên AP22; Guest VLAN; RADIUS; Snapshot Rollback | `B1`, `A2` | [04](./04-hardware-abstraction-and-adapter-spec.md), [06](./06-lab-test-matrix-and-acceptance.md), [07](./07-snapshot-rollback-and-recovery-strategy.md) |
| **CP2** | Core Software & Extensible Portal | `CP2-0` (Dashboard AP NMS + khung `admin-ui/` + Auth/RBAC); `CP2-a/2b` (`SWM-DemoBasic`, `SWM-DemoAdvanced`, Dual-Track 2a → 2b) | `B2`, `ADR-013` *(Proposed)* | [03](./03-system-design-document.md), [cp2-execution-plan.md](./checkpoints/cp2-execution-plan.md) |
| **CP3 (Lab)** | Connect Marketing — Quản trị & Phân tích | 5 hạng mục live (`#1–#5`) + 3 schema/API-ready (`#6–#8`) | `B3` | [03](./03-system-design-document.md), [05](./05-data-and-analytics-model.md) |
| **CP-ADV** | Nâng cấp dài hạn | AI Smart Targeting, No-Code Builder, Multi-Vendor NMS Tier 2, HA/DR | — | [08](./08-architecture-decision-records.md) |

### 4.2. Definition of Done (DoD) từng mốc

**CP1 — 4 tiêu chí bắt buộc (`ADR-007`):**
1. Lõi có `0` rẽ nhánh `if vendor == ...`; `VendorAdapter` Tier 1 + Capability Matrix; AP22 khai báo trung thực `Tier 2 = UNSUPPORTED`.
2. E2E thật trên **AP22**: `3/3` OS (`iOS`, `Android`, `Windows`) bật CNA, đồng ý và ra Internet.
3. Fail-Closed (từ chối/hết hạn token/tắt Portal/tắt RADIUS đều chặn) + cô lập Guest VLAN.
4. Đối chiếu log `UTC ±5s` (`analytics_events`/`network_sessions` ↔ RADIUS Accounting/Cloud Portal) + Snapshot Rollback chạy thử thành công.

**CP2:**
1. Chặng **`CP2-0` (Dashboard AP NMS — 3 đợt ngắn):** khung `admin-ui/` tách biệt Guest SSID; Auth/RBAC (`m002_cp2_auth_rbac`); CRUD mềm Location/AP (`row_version` `409`); Capability Truth AP22 Tier 2 `UNSUPPORTED` + Runbook (`0` vendor branching ở backend/frontend); tách `lifecycle_state` vs `observation_state` từ RADIUS; sửa từ xa `redirect_after_connect` qua revision bất biến + tách 2 allowlist `https://` + `audit_logs` + nhắc Snapshot `S1`/`S4` (`TC-CP2-11..13`).
2. Nhịp **2a**: `SWM-DemoBasic` và `SWM-DemoAdvanced` chạy thật trên AP22 (Fast-Spike HTML, `B2 — Option B`).
3. Nhịp **2b**: Hợp nhất vào **Config-Driven Template Engine** đọc `campaign_revisions.portal_flow_config` (`B2 — Option A`); thêm 1 flow mẫu mới (`video_gate` hoặc `survey`) **không sửa lõi Portal**.
4. Lead + Consent ghi đúng (`ACCESS_TERMS` tách `MARKETING`); không PII thô trong log/`analytics_events`.
5. Submit form khi chưa có xác nhận từ Data Plane **không** đánh dấu phiên `ACTIVE`.

**CP3 (Lab) — vòng lặp khép kín:** Admin *(trên nền `admin-ui/` và Auth/RBAC đã dựng từ `CP2-0`)* sửa Campaign → khách kết nối AP22 thấy ngay nội dung mới → Dashboard cập nhật `Impression/Click/CTR`, Traffic giờ/ngày, `New vs Returning` (2 tầng) → xuất Lead đã mask. Hạng mục `#6–#8` có Schema + API contract nhưng **chưa** dựng UI đầy đủ.

**CP-ADV:** Định nghĩa khi vào giai đoạn (đánh giá lại sau CP3 và Pilot).

### 4.3. Phạm vi CP3 trong Lab (`B3`, `ADR-009`)

| # | Hạng mục | Mức làm trong Lab |
| :-: | :--- | :--- |
| 1 | Hiệu quả Ads (`Impression`, `Click`, `CTR`) | **Live** (dữ liệu AP22) |
| 2 | Traffic (ngày, giờ, Top Traffic) | **Live** |
| 3 | User mới vs. User cũ (2 tầng định danh) | **Live** |
| 4 | Quản lý dữ liệu khách hàng (Lead, mask PII, export) | **Live** |
| 5 | Quản lý Campaign & KPI cơ bản | **Live** |
| 6 | Thống kê địa lý (Location/City/Map) | Schema/API-ready |
| 7 | Thống kê theo `source_channel` (WiFi/Email/SMS...) | Schema/API-ready |
| 8 | e-Voucher / Đơn hàng | Schema/API-ready |

---

## 5. Ánh xạ Quy trình Triển khai 5 bước

| Bước | Tên | Checkpoint tương ứng | Trọng tâm | Điều kiện qua cổng |
| :-: | :--- | :--- | :--- | :--- |
| 1 | `Brief` | Trước CP1 | Khảo sát AP, băng thông, topology, concept chiến dịch | Hồ sơ Brief được PO xác nhận |
| 2 | `Test Lab` | CP1 → CP2 → CP3 (Lab) | 1 AP22 thật, dữ liệu giả lập, `3/3` OS, Fail-Closed | Checklist ký duyệt `06` |
| 3 | `Test Small Size` | Pilot sau CP3 | Onsite 1 cửa hàng, người dùng thật; bật Consent/PII pháp lý đầy đủ | Checklist `09` §4 |
| 4 | `Test Regional Size` | Scale | 1 khu vực/thành phố; bản đồ địa lý (`#6`), đa tenant, tải cao | Đạt NFR scale (`02` §6) |
| 5 | `Connection` | Vận hành | Đấu nối toàn bộ AP đa hãng (Tier 1/2 hoặc Gateway Proxy) | SLA vận hành 24/7 |

---

## 6. Vai trò & Trách nhiệm (RACI)

**Quy ước:** `R` = Thực hiện · `A` = Chịu trách nhiệm/phê duyệt cuối · `C` = Tham vấn · `I` = Được thông báo.

| Hoạt động | PO / Researcher | Dev (Researcher thực hiện) | Cố vấn Network | Ghi chú |
| :--- | :-: | :-: | :-: | :--- |
| Chốt phạm vi, ADR, Roadmap | **A/R** | C | I | PO toàn quyền quyết định |
| Thiết kế kiến trúc & SDD | **A** | R | C | |
| Cấu hình AP22, VLAN, ACL, DNS, TLS Lab | **A** | R | **C** | Cố vấn chỉ tham vấn đặc thù hạ tầng |
| Hiện thực phần mềm CP1–CP3 | **A** | R | I | |
| Kiểm thử Lab (`06`) & thu bằng chứng | **A** | R | C | |
| Snapshot/Rollback (`07`) | **A** | R | C | |
| Nghiệm thu từng Checkpoint | **A/R** | C | I | Cổng dừng bắt buộc |
| Merge vào `main`, gắn tag phát hành | **A/R** | R | I | Chỉ khi PO phê duyệt |

**Nguyên tắc quản trị:** PO là Reviewer duy nhất. Tại mọi cổng nghiệm thu Checkpoint, Dev/agent **dừng và chờ xác nhận trực tiếp của PO** trước khi sang mốc kế tiếp. Cố vấn Network chỉ được hỏi khi gặp đặc thù hạ tầng mạng không thể tự quyết; phần còn lại Dev chuẩn bị phương án để PO tự duyệt.
