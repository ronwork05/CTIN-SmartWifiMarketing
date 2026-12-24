# Planning — CTIN Smart WiFi Marketing (SWM)

Thư mục `Planning/` là **bộ tài liệu định hướng, kiến trúc và kiểm thử** của dự án **CTIN Smart WiFi Marketing (SWM)** sau đợt **First-Principles Reset / Clean-Slate Rebuild** (`2026-12-16`). Bộ này thay thế hoàn toàn tài liệu PoC cũ (`01..05` phiên bản PoC 6–8 tuần).

| Thuộc tính | Giá trị |
| :--- | :--- |
| **Phiên bản bộ tài liệu** | `v2.0` — `Active Baseline` |
| **Quyền quyết định** | Project Owner / Researcher (PO) — Reviewer duy nhất |
| **Nguồn quyết định** | [00-brainstorm.md](./00-brainstorm.md) (10 quyết định `A1..A6`, `B1..B4`) + Stack Option 1 + Git Option B |
| **Phạm vi hiện tại** | Lab: `CP1` *(Done & PO Signed-off `2026-12-24`)* → `CP2` *(Sẵn sàng)* → `CP3 (5 live + 3 schema-ready)` → `CP-ADV` (định hướng) |

---

## 1. Tổng quan First-Principles Reset & Nguồn đối chiếu

Mọi quyết định được xác lập lại từ đầu qua phiên phản biện `/grill-me`. Các nguồn dưới đây **chỉ để đối chiếu, không bất biến**:

| Nguồn | Vai trò đối chiếu |
| :--- | :--- |
| [00-brainstorm.md](./00-brainstorm.md) (đồng bộ từ `Brainstorm-SWM.md` trên Drive) | **Nguồn quyết định chính** (đã duyệt) của bộ Planning này |
| [Wifi Marketing solution for store_sent.pdf](./docs/Wifi%20Marketing%20solution%20for%20store_sent.pdf) | Tham khảo mô hình thương mại, 5 module, quy trình triển khai 5 bước |
| [CTIN_SmartWiFi_V1_Kickoff_PoC.pptx](./docs/CTIN_SmartWiFi_V1_Kickoff_PoC.pptx) | Tham khảo đề cương PoC cũ (đã được thay thế bởi lộ trình CP1→CP3) |
| [WMP_SRS_v1.0](./docs/WMP_SRS_v1.0/) (16 file `.xlsx` + [chỉ mục tóm tắt](./docs/WMP_SRS_v1.0/WMP_SRS_v1.0_Structure_and_Summary.md)) | Tham khảo chuẩn nghiệp vụ/NFR (*Draft for review*); kế thừa nguyên tắc đã xác nhận lại |

> Mã nguồn PoC cũ (`app/`, `tests/`, `nginx/`...) **không** là baseline của bộ tài liệu này.

---

## 2. Bản đồ đọc tài liệu theo vai trò

| Vai trò | Đọc trước | Sau đó |
| :--- | :--- | :--- |
| **PO / Lãnh đạo** | [00](./00-brainstorm.md) → [01](./01-enterprise-architecture-and-roadmap.md) → [08](./08-architecture-decision-records.md) | [09](./09-risks-assumptions-and-open-items.md), [06](./06-lab-test-matrix-and-acceptance.md) §6 |
| **Architect** | [00](./00-brainstorm.md) → [02](./02-system-architecture.md) → [08](./08-architecture-decision-records.md) | [04](./04-hardware-abstraction-and-adapter-spec.md), [05](./05-data-and-analytics-model.md) |
| **Dev** | [03](./03-system-design-document.md) → [05](./05-data-and-analytics-model.md) | [04](./04-hardware-abstraction-and-adapter-spec.md), [06](./06-lab-test-matrix-and-acceptance.md) |
| **Network** | [02](./02-system-architecture.md) §4–5 → [07](./07-snapshot-rollback-and-recovery-strategy.md) | [04](./04-hardware-abstraction-and-adapter-spec.md) §3, [09](./09-risks-assumptions-and-open-items.md) §2 |
| **QA** | [06](./06-lab-test-matrix-and-acceptance.md) | [03](./03-system-design-document.md), [05](./05-data-and-analytics-model.md) |

---

## 3. Mục lục tài liệu

| # | Tài liệu | Nội dung trọng tâm | Trạng thái |
| :-: | :--- | :--- | :---: |
| 00 | [00-brainstorm.md](./00-brainstorm.md) | Kết quả phiên phản biện `/grill-me`: 10 quyết định kiến trúc (`A1..A6`, `B1..B4`), kiến trúc logic & lộ trình nền tảng | Approved (Baseline) |
| 01 | [01-enterprise-architecture-and-roadmap.md](./01-enterprise-architecture-and-roadmap.md) | Bối cảnh, mô hình kinh doanh, Capability Map, lộ trình CP1→CP-ADV, quy trình 5 bước, RACI | Active v2.0 |
| 02 | [02-system-architecture.md](./02-system-architecture.md) | Kiến trúc 3 tầng, 5 bất biến, 7 module, topology, Threat Model, NFR | Active v2.0 |
| 03 | [03-system-design-document.md](./03-system-design-document.md) | Tech Stack, state machine, CP2 Dual-Track + JSON Schema, CP3, API, bảo mật ứng dụng | Active v2.0 |
| 04 | [04-hardware-abstraction-and-adapter-spec.md](./04-hardware-abstraction-and-adapter-spec.md) | Adapter Tier 1/2, hồ sơ AP22, Mock, Gateway Proxy, đa hãng | Active v2.0 |
| 05 | [05-data-and-analytics-model.md](./05-data-and-analytics-model.md) | Canonical Model 18 bảng, định danh 2 tầng, PII/Consent, KPI | Active v2.0 |
| 06 | [06-lab-test-matrix-and-acceptance.md](./06-lab-test-matrix-and-acceptance.md) | Inventory, `TC-CP1/2/3`, đối soát log, Redaction, Sign-off | Active v2.0 |
| 07 | [07-snapshot-rollback-and-recovery-strategy.md](./07-snapshot-rollback-and-recovery-strategy.md) | Snapshot, Rollback < 15 phút, sự cố Fail-Closed, RPO/RTO | Active v2.0 |
| 08 | [08-architecture-decision-records.md](./08-architecture-decision-records.md) | `ADR-001..012` | Active v2.0 |
| 09 | [09-risks-assumptions-and-open-items.md](./09-risks-assumptions-and-open-items.md) | `R-01..10`, `A-LAB-01..06`, `TBD-01..07`, checklist Small Size | Active (sống) |
| CP1 | [checkpoint-1-execution-plan.md](./checkpoint-1-execution-plan.md) | Kế hoạch triển khai thực thi Checkpoint 1 theo 9 nhóm (27 task), tracking & cổng duyệt PO | Completed & PO Signed-off (`2026-12-24`) |
| CP1-AP | [cp1-acceptance-packet.md](./cp1-acceptance-packet.md) | Hồ sơ nghiệm thu Checkpoint 1 (`12/12` TC PASS, `INV-1..5`, Redaction 7/7, Golden `S1..S4`) | Approved & PO Signed-off (`2026-12-24`) |

### 3.1. Kho tài liệu tham khảo gốc (`docs/` — chỉ đọc, không phải baseline)

Các tệp tham khảo đồng bộ từ Google Drive được lưu nguyên trạng tại [docs/](./docs/) để đối chiếu lịch sử:
- [docs/Wifi Marketing solution for store_sent.pdf](./docs/Wifi%20Marketing%20solution%20for%20store_sent.pdf) — giải pháp thương mại tham khảo (*iWiFi Pro*).
- [docs/CTIN_SmartWiFi_V1_Kickoff_PoC.pptx](./docs/CTIN_SmartWiFi_V1_Kickoff_PoC.pptx) — đề cương PoC ban đầu.
- [docs/WMP_SRS_v1.0/](./docs/WMP_SRS_v1.0/) — bộ 16 đặc tả `.xlsx` (*Draft for review*) và bản tổng hợp [WMP_SRS_v1.0_Structure_and_Summary.md](./docs/WMP_SRS_v1.0/WMP_SRS_v1.0_Structure_and_Summary.md).

---

## 4. Quy ước, Vệ sinh bảo mật & Cổng dừng

### 4.1. Quy ước đặt tên & thuật ngữ
- Tài liệu: `NN-kebab-case.md` (tiếng Việt, thuật ngữ kỹ thuật giữ nguyên tiếng Anh).
- Mã: `SWM-PLN-NN`; ADR `ADR-NNN`; rủi ro `R-NN`; mở hạ tầng `A-LAB-NN`; test `TC-CPx-NN`.
- DB/Python: `snake_case`; Enum: `UPPER_SNAKE`; thời gian lưu **UTC**.
- Thuật ngữ cố định: `Data Plane`, `Control Plane`, `VendorAdapter` (Tier 1/Tier 2), `Capability Matrix`, `Canonical Domain Model`, `portal_attempts`, `network_sessions`, `Device Visits`, `Returning Lead`.

### 4.2. Vệ sinh bảo mật repo
- **Không** lưu: `.env`, mật khẩu, API key, shared secret RADIUS, token, khóa mã hóa, PII, MAC/Serial/IP/VLAN/hostname nội bộ thật.
- Dùng placeholder: `<lab-ip>`, `<guest-vlan-id>`, `<portal-domain>`, `<ap22-mgmt-ip>`, `A8:BA:25:XX:XX:XX`, `09***123`.
- Chạy checklist Redaction ([06](./06-lab-test-matrix-and-acceptance.md) §5.2) trước mỗi commit chứa bằng chứng.

### 4.3. Cơ chế cổng dừng của PO
1. PO là **Reviewer duy nhất**; mọi thay đổi phạm vi, ADR, Adapter Tier 2, hay chuyển Checkpoint cần PO xác nhận.
2. Tại mỗi **cổng nghiệm thu** ([06](./06-lab-test-matrix-and-acceptance.md) §6) và trước khi `merge`/`tag`, agent/Dev **dừng và chờ PO**.
3. **Cố vấn Network** chỉ được tham vấn cho đặc thù hạ tầng (VLAN/DNS/ACL/log AP22); phần còn lại Dev chuẩn bị phương án để PO tự duyệt.
4. Thay đổi bộ tài liệu này sau `v2.0` phải đồng bộ **toàn bộ** file liên quan và ghi lại bằng ADR mới khi ảnh hưởng quyết định kiến trúc.
