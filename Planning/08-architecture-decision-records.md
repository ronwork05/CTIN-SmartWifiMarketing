# 08 — Architecture Decision Records (ADR Log) — CTIN Smart WiFi Marketing (SWM)

| Thuộc tính | Giá trị |
| :--- | :--- |
| **Mã tài liệu** | `SWM-PLN-08` |
| **Đối tượng đọc chính** | Architect, Dev, PO |
| **Trạng thái** | `Active Baseline v2.0` (lập `2026-12-16`) |
| **Nguồn** | [00-brainstorm.md](./00-brainstorm.md) (10 quyết định `A1..A6`, `B1..B4` từ phiên `/grill-me`) + 2 quyết định giai đoạn Planning (Stack Option 1, Git Option B) |
| **Quy ước** | Mỗi ADR bất biến sau khi `Accepted`; thay đổi bằng ADR mới ghi `Supersedes` |

## Mục lục tổng hợp

| ADR | Tiêu đề | Gốc quyết định | Trạng thái | Ngày |
| :--- | :--- | :---: | :---: | :---: |
| [ADR-001](#adr-001) | Clean-Slate Rebuild & First-Principles Reset | — | Accepted | 2026-12-16 |
| [ADR-002](#adr-002) | Managed Service-First trên lõi Multi-Tenant | `A1` | Accepted | 2026-12-16 |
| [ADR-003](#adr-003) | Tiered Capability-Driven Adapter Contract + Gateway Proxy Fallback | `A2` | Accepted | 2026-12-16 |
| [ADR-004](#adr-004) | Định danh 2 Tầng giải quyết MAC Randomization | `A3` | Accepted | 2026-12-16 |
| [ADR-005](#adr-005) | Privacy-by-Design, Fail-Closed & Synthetic Data ở Lab | `A4` | Accepted | 2026-12-16 |
| [ADR-006](#adr-006) | WiFi Marketing Core + Integration Hooks (không All-in-One CRM) | `A6` | Accepted | 2026-12-16 |
| [ADR-007](#adr-007) | Full Real-Hardware Gate (`3/3` OS) cho Checkpoint 1 | `B1` | Accepted | 2026-12-16 |
| [ADR-008](#adr-008) | CP2 Dual-Track: Fast-Spike HTML → Config-Driven JSON Schema Engine | `B2` | Accepted | 2026-12-16 |
| [ADR-009](#adr-009) | CP3 Lab Scope: 5 Module Live + 3 Module Schema-Ready | `B3` | Accepted | 2026-12-16 |
| [ADR-010](#adr-010) | Canonical Domain Model thống nhất từ đầu | `B4` | Accepted | 2026-12-16 |
| [ADR-011](#adr-011) | Tech Stack Chính thức — Stack Option 1 | `A5` | Accepted | 2026-12-16 |
| [ADR-012](#adr-012) | SSR siêu nhẹ cho Captive Portal vs SPA/Next.js cho Admin | `A5` | Accepted | 2026-12-16 |
| [ADR-013](#adr-013) | Kéo Dashboard quản trị AP (NMS) & khung `admin-ui/` lên đầu Checkpoint 2 (`CP2-0`) | `Grill-Me CP2` | Accepted | 2026-12-30 |

---

<a id="adr-001"></a>
## ADR-001 — Clean-Slate Rebuild & First-Principles Reset

- **Status:** Accepted · **Date:** 2026-12-16
- **Context:** Bộ tài liệu và mã nguồn PoC cũ (6–8 tuần) được viết cho phạm vi hẹp (1 trang Đồng ý/Từ chối, không PII, không CMS/Analytics UI) với schema `projects`, `deployment_sites`, `portal_sessions`, `audit_events`. Mục tiêu mới (CP1→CP3→Advanced) khác về phạm vi, mô hình dữ liệu và kiến trúc. Ba tài liệu tham khảo ([PDF thương mại](./docs/Wifi%20Marketing%20solution%20for%20store_sent.pdf), [Kickoff PPTX](./docs/CTIN_SmartWiFi_V1_Kickoff_PoC.pptx), [WMP_SRS_v1.0](./docs/WMP_SRS_v1.0/WMP_SRS_v1.0_Structure_and_Summary.md)) mâu thuẫn nhau về mô hình kinh doanh và phạm vi.
- **Options:** (A) Mở rộng dần PoC cũ; (B) Xây mới từ đầu, dùng PoC như tham khảo; (C) Fork PoC rồi refactor mạnh.
- **Decision:** **(B)** — thiết kế lại từ nguyên lý gốc; tài liệu tham khảo chỉ để đối chiếu. Mã PoC cũ **không** là baseline; chỉ tái sử dụng có chọn lọc (ví dụ ý tưởng script TLS/CA, kịch bản kiểm thử) sau khi PO duyệt.
- **Consequences:** (+) Không nợ kỹ thuật từ schema/phạm vi cũ; thuật ngữ nhất quán. (−) Chi phí dựng lại; cần kỷ luật để không mất bài học thực nghiệm (đã ghi vào `04` §3).
- **Cross-refs:** [00](./00-brainstorm.md), [01](./01-enterprise-architecture-and-roadmap.md), [05](./05-data-and-analytics-model.md); thay thế tên bảng `projects`/`deployment_sites` bằng Canonical Model (`ADR-010`).

<a id="adr-002"></a>
## ADR-002 — Managed Service-First trên lõi Multi-Tenant (`A1`)

- **Status:** Accepted · **Date:** 2026-12-16
- **Context:** Ba mô hình xung đột: cho thuê theo dự án (Kickoff), SaaS tự phục vụ (`WMP_SRS`), Managed Service full (PDF).
- **Options:** (A) Managed Service trước, lõi Multi-Tenant sẵn sàng SaaS; (B) SaaS self-service ngay; (C) Single-tenant triển khai riêng từng hợp đồng.
- **Decision:** **(A)**. Cô lập `Tenant → Location → AP` từ ngày đầu; vận hành tập trung bởi CTIN.
- **Consequences:** (+) Khớp mô hình dịch vụ trọn gói; mở SaaS/White-label không đập lõi. (−) Phải làm `tenant_id` + kiểm tra phía server ngay từ CP1, dù Lab chỉ có 1 tenant.
- **Cross-refs:** [01](./01-enterprise-architecture-and-roadmap.md) §2, [02](./02-system-architecture.md) §5, [05](./05-data-and-analytics-model.md).

<a id="adr-003"></a>
## ADR-003 — Tiered Capability-Driven Adapter Contract + Gateway Proxy Fallback (`A2`)

- **Status:** Accepted · **Date:** 2026-12-16
- **Context:** AP22 (SMB Cloud-Managed) không có Public API provisioning/CoA; hãng khác có Controller/API đầy đủ. Ép 12 hàm SDK cho mọi hãng tạo stub giả.
- **Options:** (A) Hợp đồng 2 tầng + Capability Matrix; (B) Gateway/Soft-Controller chuẩn hóa mọi AP; (C) Ép đủ 12 hàm từ CP1.
- **Decision:** **(A)** làm lõi; **(B)** ghi nhận là **Deployment Pattern dự phòng** cho AP giá rẻ không hỗ trợ External Portal/RADIUS.
- **Consequences:** (+) Trung thực năng lực; không Gateway thêm ở Lab. (−) Cần Capability Matrix có bằng chứng và contract test cho mọi Adapter; AP22 Tier 2 `UNSUPPORTED` → vận hành bằng Runbook.
- **Cross-refs:** [04](./04-hardware-abstraction-and-adapter-spec.md), [07](./07-snapshot-rollback-and-recovery-strategy.md).

<a id="adr-004"></a>
## ADR-004 — Định danh 2 Tầng giải quyết MAC Randomization (`A3`)

- **Status:** Accepted · **Date:** 2026-12-16
- **Context:** iOS/Android/Windows xoay MAC; đếm user mới/cũ theo MAC gây sai chỉ số Retention.
- **Options:** (A) 2 tầng tường minh (`Device Visits` vs `Returning Lead`); (B) Dùng MAC hash cho tất cả; (C) Bắt buộc OTP/Zalo ngay CP2.
- **Decision:** **(A)**. Tầng 1: `client_mac_hash` (ước lượng thiết bị). Tầng 2: `identifier_hash` từ SĐT/Email/Zalo, nhãn `SELF_DECLARED`/`VERIFIED`. Cấm merge lead theo MAC.
- **Consequences:** (+) Dữ liệu trung thực, giải thích được gói Basic vs Advanced. (−) Dashboard phải hiển thị 2 chỉ số riêng và nhãn assurance; không có "một con số user duy nhất".
- **Cross-refs:** [05](./05-data-and-analytics-model.md) §3, §5.

<a id="adr-005"></a>
## ADR-005 — Privacy-by-Design, Fail-Closed & Synthetic Data ở Lab (`A4`)

- **Status:** Accepted · **Date:** 2026-12-16
- **Context:** CP2/CP3 bắt buộc thu PII, trái với quy tắc "không PII" của PoC; yêu cầu bảo vệ dữ liệu cá nhân (NĐ 13/2023).
- **Options:** (A) Thiết kế đúng ngay (tách consent, mã hóa, mask) + dữ liệu giả lập ở Lab; (B) Lưu tạm thô ở Lab, làm Compliance sau.
- **Decision:** **(A)**. `ACCESS_TERMS` ≠ `MARKETING` (mặc định bỏ chọn); PII mã hóa at-rest; mask mặc định; `analytics_events`/log không PII; Fail-Closed + cô lập Guest VLAN; Lab chỉ dùng dữ liệu giả lập.
- **Consequences:** (+) Không phải đập DB khi vào Pilot; lợi thế khi bán cho khách chuỗi lớn/ngân hàng/bệnh viện. (−) Thêm chi phí thiết kế/kiểm thử (`TC-CP2-04..07`). Đánh giá pháp lý chi tiết thuộc `TBD-05`.
- **Cross-refs:** [02](./02-system-architecture.md) §2, §5; [05](./05-data-and-analytics-model.md) §4; [06](./06-lab-test-matrix-and-acceptance.md).

<a id="adr-006"></a>
## ADR-006 — WiFi Marketing Core + Integration Hooks (`A6`)

- **Status:** Accepted · **Date:** 2026-12-16
- **Context:** PDF thương mại gộp CRM, remarketing, POS; `WMP_SRS` loại CRM automation/Commerce khỏi phạm vi.
- **Options:** (A) Core + Hooks (`source_channel`, Webhook, Export); (B) All-in-One suite.
- **Decision:** **(A)**. In-Core: Portal, Delivery, Lead/Consent, Analytics, e-Voucher cơ bản. Ngoài lõi nối qua Hook.
- **Consequences:** (+) Lõi gọn, ra thị trường nhanh. (−) Phụ thuộc hệ thống đối tác cho remarketing/POS; cần hợp đồng Webhook ổn định.
- **Cross-refs:** [01](./01-enterprise-architecture-and-roadmap.md) §3, [03](./03-system-design-document.md) §4.2.

<a id="adr-007"></a>
## ADR-007 — Full Real-Hardware Gate (`3/3` OS) cho CP1 (`B1`)

- **Status:** Accepted · **Date:** 2026-12-16
- **Context:** Rủi ro lớn nhất là CNA/AP behavior khác nhau theo OS và firmware; mock không phản ánh.
- **Options:** (A) 4 tiêu chí đầy đủ (Adapter sạch, `3/3` OS thật, Fail-Closed + cô lập VLAN, log `±5s` + Rollback); (B) Chỉ 1 điện thoại ra Internet.
- **Decision:** **(A)**. Gate chỉ tính trên AP22 thật.
- **Consequences:** (+) Móng vững cho CP2–CP3. (−) CP1 lâu hơn; phụ thuộc thiết bị/OS và Cố vấn Network cho đặc thù hạ tầng.
- **Cross-refs:** [06](./06-lab-test-matrix-and-acceptance.md) §2, §6.1; [07](./07-snapshot-rollback-and-recovery-strategy.md).

<a id="adr-008"></a>
## ADR-008 — CP2 Dual-Track: Fast-Spike HTML → Config-Driven JSON Schema Engine (`B2`)

- **Status:** Accepted · **Date:** 2026-12-16
- **Context:** Cần test nhanh UX trên AP22 nhưng không để nợ kỹ thuật khi thêm Survey/Video/Event/OTP.
- **Options:** (A) Engine JSON Schema; (B) Hardcode 2 template; (C) Page Builder kéo-thả ngay.
- **Decision:** **Hybrid B → A.** Nhịp 2a Fast-Spike (2 template tách biệt, đánh dấu `# SPIKE-2A`) → Nhịp 2b Config-Driven Engine; **xóa** Spike khi `TC-CP2-03` đạt. Page Builder để CP-ADV.
- **Consequences:** (+) Phản hồi nhanh + mở rộng không sửa lõi. (−) Rủi ro Spike tồn tại quá hạn (`R-09`) → bắt buộc kỷ luật xóa.
- **Cross-refs:** [03](./03-system-design-document.md) §3, [06](./06-lab-test-matrix-and-acceptance.md) §3.

<a id="adr-009"></a>
## ADR-009 — CP3 Lab Scope: 5 Module Live + 3 Schema-Ready (`B3`)

- **Status:** Accepted · **Date:** 2026-12-16
- **Context:** Lab chỉ có 1 AP22; bản đồ nhiều tỉnh, nguồn Email/SMS, đơn hàng không có nguồn dữ liệu thật.
- **Options:** (A) 5 live (#1–#5) + 3 schema/API-ready; (B) Chỉ read-only analytics; (C) Đủ 8/8 bằng dữ liệu giả.
- **Decision:** **(A)**.
- **Consequences:** (+) Không "diễn" số liệu; vẫn chứng minh vòng lặp khép kín. (−) Hạng mục #6–#8 chờ Pilot/Regional để có UI và dữ liệu thật.
- **Cross-refs:** [01](./01-enterprise-architecture-and-roadmap.md) §4.3, [03](./03-system-design-document.md) §4, [05](./05-data-and-analytics-model.md) §6.

<a id="adr-010"></a>
## ADR-010 — Canonical Domain Model thống nhất từ đầu (`B4`)

- **Status:** Accepted · **Date:** 2026-12-16
- **Context:** PoC cũ dùng 4 bảng (`projects`, `deployment_sites`, `portal_sessions`, `audit_events`); `WMP_SRS` dùng `Tenant/Location/AP/PortalAttempt/Session/Lead`.
- **Options:** (A) Canonical Model ngay từ CP1; (B) Giữ 4 bảng PoC rồi migrate lớn ở CP2–CP3.
- **Decision:** **(A)** — 18 bảng / 6 nhóm miền; kích hoạt dần bằng Alembic (`m001..m003`); chỉ thêm, không đổi tên/đập bảng. Tên PoC cũ bị loại.
- **Consequences:** (+) Không migration phá vỡ. (−) Phải thiết kế kỹ trước; vài bảng chưa dùng ở CP1.
- **Cross-refs:** [05](./05-data-and-analytics-model.md).

<a id="adr-011"></a>
## ADR-011 — Tech Stack Chính thức: Stack Option 1 (`A5`)

- **Status:** Accepted · **Date:** 2026-12-16
- **Context:** `A5-Option C` hoãn chốt stack tới Giai đoạn SDD; PO muốn xây mới từ đầu.
- **Options:** (1) Python/FastAPI + SSR Portal + Next.js Admin + PostgreSQL + FreeRADIUS; (2) Full-stack TypeScript (NestJS/Next.js); (3) Golang + Vue.js (tham khảo PDF).
- **Decision:** **Option 1:** `Python 3.12+`, `FastAPI`, `Pydantic v2`, `SQLAlchemy 2.0 async`, `Alembic`; Portal `Jinja2 + HTMX`; Admin `TypeScript + Next.js + Tailwind`; `PostgreSQL 16+`; `FreeRADIUS 3.x`; `Nginx`; `Docker Compose`. Scale path: `Redis`, `Redis Streams/Kafka`, `ClickHouse`, `Kubernetes`.
- **Consequences:** (+) Tốc độ cho 1 Researcher; liền mạch AI/ML (CP-ADV); PostgreSQL giữ ACID cho consent/RADIUS. (−) Hai hệ sinh thái (Python + TypeScript); concurrency cực cao cần scale path.
- **Cross-refs:** [03](./03-system-design-document.md) §1.

<a id="adr-012"></a>
## ADR-012 — SSR siêu nhẹ cho Captive Portal vs SPA/Next.js cho Admin (`A5`)

- **Status:** Accepted · **Date:** 2026-12-16
- **Context:** CNA (iOS/Android/Windows) là WebView hạn chế; JS nặng/SPA dễ lỗi, tải chậm.
- **Options:** (A) Portal SSR (Jinja2 + HTMX) + Admin Next.js; (B) SPA cho cả hai; (C) SSR cho cả hai.
- **Decision:** **(A)**. Portal ≤ `150 KB` tải đầu, JS tối thiểu, CSP chặt; Admin dùng Next.js (không chạy trong CNA).
- **Consequences:** (+) `3/3` OS ổn định, nhanh. (−) Hai cách render; đồng bộ design token giữa Portal và Admin.
- **Cross-refs:** [02](./02-system-architecture.md) NFR-10, [03](./03-system-design-document.md) §1.

<a id="adr-013"></a>
## ADR-013 — Kéo Dashboard quản trị AP (NMS) & khung `admin-ui/` lên đầu Checkpoint 2 (`CP2-0`)

- **Status:** Accepted · **Date:** 2026-12-30
- **Context:** Theo kế hoạch gốc (`ADR-008..012`), toàn bộ `admin-ui/` và bảng `users/roles/memberships` (`m003_cp3_admin_analytics`) được dời sang CP3. Tuy nhiên, ngay ở đầu CP2, việc quản lý danh mục Location/AP, theo dõi trạng thái quan sát RADIUS trung thực, kiểm soát Capability Matrix (AP22 Tier 2 `UNSUPPORTED`) và thay đổi `redirect_after_connect` từ xa an toàn (có audit + nhắc Snapshot `S1`/`S4`) giúp giảm thao tác DB/thủ công khi kiểm thử `CP2-a/2b` trên AP22 thật.
- **Options:** (A) Kéo module NMS gọn & khung `admin-ui/` lên đầu CP2 (`CP2-0`, tách migration `m002_cp2_auth_rbac`, loại bỏ toàn bộ biểu đồ Analytics/KPI & CMS builder của CP3); (B) Giữ nguyên toàn bộ `admin-ui/` ở CP3; (C) Viết script/auth tạm thời ở CP2 rồi đập bỏ ở CP3.
- **Decision:** **(A)** *(bổ sung trình tự thực thi, **không** thay thế/supersede `ADR-008..012`; PO đã ký duyệt ngày `2026-12-30`)* — chốt 8 quyết định từ phiên `Grill-Me` ngày `2026-12-30`:
  1. (`Q1-A`) Chuỗi migration additive: `m001_cp1_foundation` → `m002_cp2_auth_rbac` (`users`, `roles`, `memberships`) → `m003_cp2_lead_consent` (`leads`, `lead_submissions`, `consent_evidences`) → `m004_cp3_admin_analytics` (`vouchers`, `integration_outbox`, materialized views).
  2. (`Q2-Default`) Phiên Admin bằng cookie `HttpOnly + Secure + SameSite=Strict` + CSRF double-submit header + kiểm `auth_version` + Argon2id + login rate limit; RBAC tối thiểu (`nms.view`, `nms.manage`, `campaign.manage`, `audit.view`); MFA TOTP sau cờ `SWM_ADMIN_MFA_ENABLED` (tắt ở Lab CP2, bắt buộc trước `Test Small Size`).
  3. (`Q3-Default`) Soft CRUD có `row_version` (`409 CONFLICT`), cấm xóa cứng; tách bạch `ap.health_state` (`UNKNOWN` trên AP22) + `ap.last_observed_at` với `network_sessions` (`lifecycle_state` vs `observation_state`, `SWM_SESSION_STALE_SECONDS=960`).
  4. (`Q4-Default`) Sửa từ xa `redirect_after_connect` publish `campaign_revision` mới bất biến qua `cms`; tách 2 allowlist `https://`: `allowed_grant_hosts_json` (Auth Grant) vs `allowed_redirect_hosts` (Landing).
  5. (`Q5-Default`) Modal nhắc Snapshot `S1`/`S4` + `snapshot_ref` (tùy chọn) ghi `audit_logs.detail`; khóa/ẩn nút Tier 2 theo `capability_profile_json` (`0` vendor branching) kèm drawer Runbook.
  6. (`Q6-Default`) Tách kênh Nginx Admin (`admin.conf.template`, ngoài Walled Garden AP22) + IP allowlist (`allow <admin-lan-cidr>; deny <ap22-mgmt-ip>; deny all;`) + UFW để cô lập hoàn toàn khỏi Guest SSID trong chế độ `A-LAB-01` (`AP-NAT + Restricted`).
  7. (`Q7-Default`) Container `admin-ui/` dùng `Node 22 LTS` + `npm` + Next.js `output: 'standalone'` (`512m` RAM, `swm_internal` only, `TZ=Etc/UTC`) kèm CI tĩnh (`eslint`, `tsc --noEmit`, `next build`, quét `INV-5`).
  8. (`Q8-Default`) Tổ chức CP2 thành `CP2-0 → CP2-a → CP2-b`; giữ nguyên `TC-CP2-01..10`, bổ sung `TC-CP2-11..13` tại [06](./06-lab-test-matrix-and-acceptance.md).
- **Consequences:** (+) Có sẵn nền `admin-ui/` + Auth/RBAC sạch để CP3 tập trung Analytics/Lead/Campaign; bảo toàn 100% `INV-1..5`; không tạo nợ kỹ thuật auth tạm. (−) Tăng phạm vi kiểm thử đầu CP2 (thêm 3 ca `TC-CP2-11..13` và 1 container `admin-ui` trên Lab VM).
- **Cross-refs:** [01](./01-enterprise-architecture-and-roadmap.md) §4, [02](./02-system-architecture.md) §3–4, [03](./03-system-design-document.md) §1/§3.0/§5.2/§6, [05](./05-data-and-analytics-model.md) §1/§2.2/§2.8, [06](./06-lab-test-matrix-and-acceptance.md) §3/§6.2, [07](./07-snapshot-rollback-and-recovery-strategy.md) §2.1, [cp2-execution-plan.md](./checkpoints/cp2-execution-plan.md).
