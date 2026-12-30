# 09 — Risks, Assumptions & Open Items — CTIN Smart WiFi Marketing (SWM)

| Thuộc tính | Giá trị |
| :--- | :--- |
| **Mã tài liệu** | `SWM-PLN-09` |
| **Đối tượng đọc chính** | PO, Architect, Network |
| **Trạng thái** | `Active Baseline v2.0` (lập `2026-12-16`) — tài liệu **sống**, cập nhật sau mỗi Checkpoint |
| **Liên quan** | [01](./01-enterprise-architecture-and-roadmap.md) · [02](./02-system-architecture.md) · [04](./04-hardware-abstraction-and-adapter-spec.md) · [06](./06-lab-test-matrix-and-acceptance.md) · [07](./07-snapshot-rollback-and-recovery-strategy.md) · [08](./08-architecture-decision-records.md) |

**Thang đánh giá:** Xác suất (`P`) và Tác động (`I`): `Thấp / Trung bình / Cao`. Mức độ = tổ hợp (`Cao` nếu có ít nhất một `Cao` và cái còn lại ≥ `Trung bình`).

---

## 1. Sổ theo dõi Rủi ro (`R-01..R-10`)

| ID | Rủi ro | P | I | Mức | Biện pháp giảm thiểu | Chủ sở hữu | Liên quan |
| :--- | :--- | :-: | :-: | :-: | :--- | :-: | :--- |
| **R-01** | **CNA khác biệt theo OS/phiên bản** (iOS/Android/Windows): CNA không bật, chặn JS/cookie, đóng cửa sổ sớm | Cao | Cao | **Cao** | Portal SSR + JS tối thiểu (`ADR-012`); fallback link mở trình duyệt; test `3/3` OS thật (`TC-CP1-01..03`); ghi `model/OS` trong Inventory. *(Thực nghiệm Android 16: WebView CNA chỉ tin System CA, cần chạm `CONTINUE ANYWAY VIA BROWSER` → Chrome khi dùng Local Lab Root CA; Production dùng CA công cộng)* | Dev | `06` |
| **R-02** | **AP22 là Cloud-Managed, không có API Tier 2**; thay đổi firmware/Cloud có thể đổi hành vi redirect/POST | Trung bình | Cao | **Cao** | Capability Truth (`ADR-003`); Runbook + Snapshot S1; khóa phiên bản firmware khi test; contract test sau mỗi nâng cấp | Dev/Network | `04`, `07` |
| **R-03** | **Đối tác hiểu nhầm "User mới/cũ"** (kỳ vọng đếm theo người) do MAC Randomization | Cao | Trung bình | **Cao** | Định danh 2 Tầng + nhãn UI "Ước lượng theo thiết bị" (`ADR-004`); tài liệu giải thích cho đối tác; đào tạo bán hàng | PO | `05` §3 |
| **R-04** | **Rủi ro pháp lý PII/Consent** (NĐ 13/2023, luật BVDLCN) khi chuyển từ Lab sang người dùng thật | Trung bình | Cao | **Cao** | Privacy-by-Design (`ADR-005`); consent tách mục đích; mã hóa/mask; audit; rà soát pháp lý trước `Test Small Size` (`TBD-05`) | PO | `05` §4 |
| **R-05** | **Tải đột biến sự kiện/CCU** (đông khách giờ cao điểm, sự kiện) vượt khả năng 1 VM | Trung bình | Trung bình | Trung bình | NFR đo p95; scale path `Redis`/`Streams`/`ClickHouse` (`ADR-011`); rate-limit; kiểm thử tải trước Small Size | Dev | `02` §6 |
| **R-06** | **Trượt phạm vi sang CRM/POS/Email-SMS automation** | Cao | Trung bình | **Cao** | Ranh giới In-Core vs Hooks (`ADR-006`); mọi yêu cầu mới qua ADR + PO duyệt | PO | `01` §3 |
| **R-07** | **Lệch đồng hồ** làm sai đối soát log (`±5s`) | Trung bình | Trung bình | Trung bình | NTP `Etc/UTC` cho VM; kiểm tra đầu mỗi phiên test; cảnh báo drift | Dev/Network | `06` §5 |
| **R-08** | **Sai ACL/VLAN làm hở mạng nội bộ** (Guest-to-LAN pivot) | Trung bình | Cao | **Cao** | ACL 2 lớp; probe `TC-CP1-08` sau mỗi thay đổi; Snapshot S2; Cố vấn Network rà soát | Network | `02` §5, `07` |
| **R-09** | **Nợ kỹ thuật từ Fast-Spike (CP2a)** nếu không chuẩn hóa sang 2b | Trung bình | Trung bình | Trung bình | Đánh dấu `# SPIKE-2A`, thư mục riêng; **xóa** khi `TC-CP2-03` đạt; review theo checklist CP2 | Dev | `03` §3, `ADR-008` |
| **R-10** | **Phụ thuộc 1 người** (Researcher/Dev đơn lẻ), thiếu dự phòng nhân sự | Cao | Trung bình | **Cao** | Tài liệu đầy đủ (`Planning/`); runbook; commit thường xuyên; tự động hóa kiểm thử; PO sắp xếp người dự phòng cho Pilot | PO | `01` §6 |

---

## 2. Giả định Hạ tầng Mạng Lab (`A-LAB-01..06`)

> Giá trị thật **không** đưa vào repo (chỉ lưu tại `infra/.env` cục bộ và bản sao của [lab-profile.template.md](../infra/lab-profile.template.md) **ngoài repo**). Toàn bộ `A-LAB-01..06` đã được **đóng cho phạm vi CP1 Lab**: `A-LAB-01` chuyển sang `Deferred` tới trước `Test Small Size` theo quyết định PO `2026-12-23` (CP1 Lab dùng `AP-NAT + Restricted`), và `A-LAB-02..06` đã hoàn tất/đóng tính đến `2026-12-24` (kèm kiểm chứng thực tế `TC-CP1-08` và `A-LAB-06` live trên AP22 FW `3.4.2.0`).

| ID | Hạng mục | Mô tả / Việc cần chốt | Trạng thái | Người chốt | Biến tham chiếu & Ghi chú `CP1-01` |
| :--- | :--- | :--- | :---: | :---: | :--- |
| **A-LAB-01** | `<guest-vlan-id>` | VLAN Guest tagged cho 2 SSID; cô lập khỏi LAN *(PO duyệt `2026-12-23`: CP1 Lab dùng **AP-NAT + Restricted** thay thế; Tagged VLAN dời sang trước `Test Small Size`)* | `Closed — Deferred (CP1 Lab: AP-NAT + Restricted; Tagged VLAN trước Small Size — 2026-12-23)` | PO | `GUEST_VLAN_ID=ap-nat` trong [infra/.env.example](../infra/.env.example); không dùng Tagged VLAN ở CP1 Lab, vẫn bắt buộc kiểm chứng cô lập bằng `TC-CP1-08` (`probe_guest_isolation.sh`) + UFW Lớp 2 |
| **A-LAB-02** | `<lab-ip>` | IP tĩnh Lab VM (Bridged Adapter, tách Guest VLAN) | `Closed (lưu ngoài repo — 2026-12-17)` | PO | `LAB_VM_IP` trong [infra/.env.example](../infra/.env.example); giá trị thật lưu ngoài repo |
| **A-LAB-03** | `<portal-domain>` | DNS nội bộ Lab (`A` → `<lab-ip>`) cho Portal; ảnh hưởng CNA/cert | `Closed (lưu ngoài repo — 2026-12-17)` | PO | `PORTAL_DOMAIN`, `PORTAL_BASE_URL` trong [infra/.env.example](../infra/.env.example); đã dựng DNS nội bộ (`dnsmasq`) trên Lab VM (`<lab-ip>:53`) và gán làm Static Primary DNS cho 2 SSID Lab |
| **A-LAB-04** | TLS | **Local Lab Root CA** (cài trên 3 OS) vs Let's Encrypt DNS-01 (tùy chọn); tác động tới CNA trên từng OS | `Closed (lưu ngoài repo — 2026-12-17)` | PO | Chọn `local-lab-ca`; `TLS_MODE`, `TLS_CERT_PATH`, `TLS_KEY_PATH` |
| **A-LAB-05** | Firewall ACL 2 lớp + `UDP 1812/1813` | Chỉ mở `TCP 443` tới `<lab-ip>`; chặn LAN/SSH/PG/IP quản trị; `1812/1813` chỉ giữa `<ap22-mgmt-ip>` ↔ `<lab-ip>` | `Closed (2026-12-24)` | PO + Cố vấn Network | `AP22_MGMT_IP`, `RADIUS_CLIENT_IP`; đã hoàn tất Cloud Portal Lớp 1, UFW Lớp 2, `DOCKER-USER` & DHCP Reservation; kiểm chứng **`TC-CP1-08` 18/18 PASS** |
| **A-LAB-06** | Hành vi/Log Cloud Portal | Định dạng + múi giờ log Cloud Portal; **Private Network Mode**; hỗ trợ CoA/Disconnect (`UNSUPPORTED` tại [04](./04-hardware-abstraction-and-adapter-spec.md)) | `Closed (2026-12-24)` | PO + Cố vấn Network | Đã xác minh live trên AP22 FW `3.4.2.0`: `HTML_FORM_POST` (`cmd=authenticate`, `user`/`password`), bắt buộc `Message-Authenticator` ở FreeRADIUS `post-auth`, `Session-Timeout=900 s`, Accounting `Start/Stop` (`Session-Timeout`, `Idle-Timeout`), không có Private Network Mode / CoA UI; đối soát `UTC ±5s` lấy FreeRADIUS + PostgreSQL UTC làm chuẩn |

---

## 3. Ánh xạ `TBD-01..TBD-07` của `WMP_SRS_v1.0`

| TBD | Nội dung (theo [SL_SRS-WMP](./docs/WMP_SRS_v1.0/20261208-SL_SRS-WMP-v1.0.xlsx)) | Cách xử lý trong bộ Planning | Trạng thái |
| :--- | :--- | :--- | :---: |
| **TBD-01** | Quy mô tải/tenant/AP | Mục tiêu Lab (1 tenant/1 AP); NFR `02` §6; chốt khi có số đo Small Size | Hoãn tới Pilot |
| **TBD-02** | Danh mục vendor/model/firmware/access method | AP22 đã quan sát (`04` §3); các hãng khác `UNKNOWN` (`04` §6) | Một phần |
| **TBD-03** | Latency/SLA/RPO/RTO | Đề xuất trong `02` §6 và `07` §5; chính thức sau đo thực tế | Đề xuất |
| **TBD-04** | Auth/OTP provider & domain/TLS | Domain/TLS Lab: `A-LAB-03/04`; OTP/Zalo: CP-ADV | Một phần |
| **TBD-05** | Consent/retention/legal | Thiết kế kỹ thuật ở `05` §4; **rà soát pháp lý** trước Small Size | Chờ pháp lý |
| **TBD-06** | Ưu tiên phase / role matrix / quota / rate limit | Phase = Checkpoint (`01` §4); RBAC cơ bản kích hoạt từ `CP2-0` (`m002_cp2_auth_rbac`), mở rộng đủ vai trò ở `CP3`; rate limit ở `03` §6 | Một phần |
| **TBD-07** | SDK runtime/signing/sandbox/schema vật lý | Schema vật lý: `05`; Adapter in-process (Python); signing/sandbox: CP-ADV | Một phần |

> Ghi chú đối chiếu: [WMP_SRS_v1.0](./docs/WMP_SRS_v1.0/WMP_SRS_v1.0_Structure_and_Summary.md) vẫn ở trạng thái *Draft for review*; bộ Planning này **không** coi nó là bất biến và chỉ kế thừa các nguyên tắc đã được xác nhận lại (Fail-Closed, Capability Truth, Consent tách mục đích, UTC, không đồng nhất MAC với con người).

---

## 4. Checklist Điều kiện sẵn sàng: `Test Lab` → `Test Small Size`

PO chỉ cho phép sang **Test Small Size** khi **tất cả** mục dưới đạt:

| # | Điều kiện | Nguồn kiểm chứng | Đạt |
| :-: | :--- | :--- | :-: |
| 1 | CP1, CP2, CP3 (Lab) đã được PO ký nghiệm thu | `06` §6 | ☐ |
| 2 | Không còn lỗi mức nghiêm trọng (Fail-Closed, cô lập VLAN, rò PII) | `06` | ☐ |
| 3 | Rà soát pháp lý PII/Consent hoàn tất; văn bản điều khoản được duyệt | `TBD-05`, `R-04` | ☐ |
| 4 | Chính sách retention & quy trình DSR/rút consent đã định nghĩa | `05` §4 | ☐ |
| 5 | Backup tự động + drill restore thành công; RPO/RTO chốt | `07` §5 | ☐ |
| 6 | Hạ tầng Small Size sẵn sàng (VM/server, TLS hợp lệ, DNS thật, ACL đã duyệt, kênh Admin HTTPS riêng & bật bắt buộc MFA quản trị `SWM_ADMIN_MFA_ENABLED=true`) | `A-LAB-01..06`, `03` §6 | ☐ |
| 7 | Kiểm thử tải cơ bản đạt NFR (p95, CCU dự kiến) | `02` §6 | ☐ |
| 8 | Thông báo tới khách hàng cửa hàng/biển báo thu thập dữ liệu đã chuẩn bị | `R-04` | ☐ |
| 9 | Kế hoạch dự phòng nhân sự/vận hành 24/7 cho Pilot | `R-10` | ☐ |
| 10 | Xóa toàn bộ Fast-Spike; không còn dữ liệu/secret thật trong repo | `R-09`, `06` §5.2 | ☐ |
