# Mục lục Tài liệu Dự án — CTIN Smart WiFi Marketing (SWM)

Thư mục `Planning/` là **nguồn chuẩn duy nhất (SSOT)** về định hướng, kiến trúc, mô hình dữ liệu và kiểm thử của dự án **CTIN Smart WiFi Marketing (SWM)** sau đợt **First-Principles Reset / Clean-Slate Rebuild** (`2026-12-16`). Bộ này thay thế hoàn toàn tài liệu PoC cũ (`01..05` phiên bản PoC 6–8 tuần).

| Thuộc tính | Giá trị |
| :--- | :--- |
| **Phiên bản bộ tài liệu** | `v2.0` — `Active Baseline` |
| **Quyền quyết định** | Project Owner / Researcher (PO) — Reviewer duy nhất |
| **Nguồn quyết định** | [00-brainstorm.md](./00-brainstorm.md) (10 quyết định `A1..A6`, `B1..B4`) + Stack Option 1 + Git Option B |
| **Phạm vi hiện tại** | Lab: `CP1` *(Done & PO Signed-off `2026-12-24`, tag `v0.1.0-cp1`)* → `CP2` *(In Progress `2026-12-30` — Pre-CP2 Snapshot `S1..S4` đã xác nhận ngoài repo; Batch 1–3 `CP2-01..09` Done, hoàn tất chặng `CP2-0` NMS `9/18`, `TC-CP2-11..13` PASS trên AP22 thật, `UTC` drift `0.000s`, chờ PO mở Batch 4 `CP2-10..12` / `CP2-a`)* → `CP3 (5 live + 3 schema-ready)` → `CP-ADV` (định hướng) |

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

## 3. Mục lục tài liệu (`Planning/` — Sync Drive #1)

| # | Tài liệu | Nội dung trọng tâm | Trạng thái | NotebookLM |
| :-: | :--- | :--- | :---: | :--- |
| Index | [00-index.md](./00-index.md) | Mục lục tổng (SSOT), bản đồ vai trò, Tiered Reading & quy ước | Active v2.0 | Cố định (1/7) |
| Guide | [00-workflow-guide.md](./00-workflow-guide.md) | Quy trình vận hành song song (Local → Drive → NotebookLM → Gemini) & cổng PO | Active v2.0 | Tham chiếu |
| 00 | [00-brainstorm.md](./00-brainstorm.md) | Kết quả phiên phản biện `/grill-me`: 10 quyết định kiến trúc (`A1..A6`, `B1..B4`) | Approved (Baseline) | Bật/tắt |
| 01 | [01-enterprise-architecture-and-roadmap.md](./01-enterprise-architecture-and-roadmap.md) | Bối cảnh, mô hình kinh doanh, Capability Map, lộ trình CP1→CP-ADV, RACI | Active v2.0 | Bật/tắt |
| 02 | [02-system-architecture.md](./02-system-architecture.md) | Kiến trúc 3 tầng, 5 bất biến (`INV-1..5`), 7 module, topology, Threat Model, NFR | Active v2.0 | Cố định (2/7) |
| 03 | [03-system-design-document.md](./03-system-design-document.md) | Tech Stack, state machine, CP2 Dual-Track + JSON Schema, CP3, API, bảo mật | Active v2.0 | Cố định (3/7) |
| 04 | [04-hardware-abstraction-and-adapter-spec.md](./04-hardware-abstraction-and-adapter-spec.md) | Adapter Tier 1/2, hồ sơ AP22, Mock, Gateway Proxy, đa hãng | Active v2.0 | Bật/tắt (Lab/HW) |
| 05 | [05-data-and-analytics-model.md](./05-data-and-analytics-model.md) | Canonical Model 18 bảng, định danh 2 tầng, PII/Consent, KPI | Active v2.0 | Bật/tắt (DB/CP2–3) |
| 06 | [06-lab-test-matrix-and-acceptance.md](./06-lab-test-matrix-and-acceptance.md) | Inventory, `TC-CP1/2/3`, đối soát log `UTC ±5s`, Redaction, Sign-off | Active v2.0 | Cố định (4/7) |
| 07 | [07-snapshot-rollback-and-recovery-strategy.md](./07-snapshot-rollback-and-recovery-strategy.md) | Snapshot `S1..S4`, Rollback `< 15 phút`, sự cố Fail-Closed, RPO/RTO | Active v2.0 | Bật/tắt (Ops/DR) |
| 08 | [08-architecture-decision-records.md](./08-architecture-decision-records.md) | Nhật ký quyết định kiến trúc `ADR-001..013` (toàn bộ `Accepted`) | Active v2.0 | Bật/tắt |
| 09 | [09-risks-assumptions-and-open-items.md](./09-risks-assumptions-and-open-items.md) | `R-01..10`, `A-LAB-01..06`, `TBD-01..07`, checklist Small Size | Active (sống) | Bật/tắt |

### 3.1. Checkpoints (`Planning/checkpoints/`)

| Checkpoint | Kế hoạch thực thi | Gói nghiệm thu | Trạng thái | NotebookLM |
| :--- | :--- | :--- | :--- | :--- |
| `CP1` | [checkpoint-1-execution-plan.md](./checkpoints/checkpoint-1-execution-plan.md) | [cp1-acceptance-packet.md](./checkpoints/cp1-acceptance-packet.md) | Completed & PO Signed-off (`2026-12-24`, tag `v0.1.0-cp1`) | Đã đóng (bật khi tra cứu) |
| `CP2` | [cp2-execution-plan.md](./checkpoints/cp2-execution-plan.md) | `cp2-acceptance-packet.md` *(chưa tạo)* | In Progress (`2026-12-30`, `ADR-013 Accepted`) — Pre-CP2 Snapshot `S1..S4` đã xác nhận ngoài repo; Batch 1–3 `CP2-01..09` Done (hoàn tất chặng `CP2-0` NMS `9/18`, `TC-CP2-11..13` PASS trên AP22 thật, `UTC` drift `0.000s`), chờ PO mở Batch 4 `CP2-10..12` (`CP2-a`) | Chỉ bật CP đang chạy |

### 3.2. Kho tài liệu tham khảo gốc (`Planning/docs/` — chỉ đọc, không phải baseline)

Các tệp tham khảo đồng bộ từ Google Drive được lưu nguyên trạng tại [docs/](./docs/) để đối chiếu lịch sử:

- [docs/Wifi Marketing solution for store_sent.pdf](./docs/Wifi%20Marketing%20solution%20for%20store_sent.pdf) — giải pháp thương mại tham khảo (*iWiFi Pro*).
- [docs/CTIN_SmartWiFi_V1_Kickoff_PoC.pptx](./docs/CTIN_SmartWiFi_V1_Kickoff_PoC.pptx) — đề cương PoC ban đầu.
- [docs/WMP_SRS_v1.0/](./docs/WMP_SRS_v1.0/) — bộ 16 đặc tả `.xlsx` (*Draft for review*) và bản tổng hợp [WMP_SRS_v1.0_Structure_and_Summary.md](./docs/WMP_SRS_v1.0/WMP_SRS_v1.0_Structure_and_Summary.md).

---

## 4. Trạng thái AI trong `_ai/live/` (Sync Drive #2)

| Tài liệu | Vai trò | Trạng thái | NotebookLM |
| :--- | :--- | :--- | :--- |
| [rules.md](../_ai/live/rules.md) | Luật vận hành AI, fail-fast, chỉ mục 16 persona skills (dưới `AGENTS.md`) | Active | Cố định (5/7) |
| [handoff.md](../_ai/live/handoff.md) | Trạng thái phiên mới nhất (ghi đè tại chỗ, `<60` dòng) | Evergreen | Cố định (6/7) |
| [active-task.md](../_ai/live/active-task.md) | Spec & checklist task đang chạy (ghi đè khi đổi task) | Evergreen | Cố định (7/7) |

### 4.1. Thứ tự đọc phân tầng (Tiered Reading)

1. **Bắt buộc đầu mỗi phiên (3 file):** `Planning/00-index.md` → `_ai/live/handoff.md` → `_ai/live/active-task.md` (cùng Hiến pháp `AGENTS.md` luôn nạp sẵn).
2. **Đọc theo nhu cầu:** Chỉ mở `00..09` hoặc file checkpoint đang hoạt động khi tác vụ liên quan trực tiếp.
3. **Vùng cấm tự đọc:** `_ai/archive/`, `_ai/sandbox/`, `Planning/docs/`, `references/`, và các lockfile (chỉ đọc khi người dùng yêu cầu rõ).

---

## 5. Quy ước, Vệ sinh bảo mật & Cổng dừng

### 5.1. Quy ước đặt tên & thuật ngữ

- Tài liệu: `NN-kebab-case.md` (tiếng Việt, thuật ngữ kỹ thuật giữ nguyên tiếng Anh).
- Mã: `SWM-PLN-NN`; ADR `ADR-NNN`; rủi ro `R-NN`; mở hạ tầng `A-LAB-NN`; test `TC-CPx-NN`.
- DB/Python: `snake_case`; Enum: `UPPER_SNAKE`; thời gian lưu **UTC**.
- Thuật ngữ cố định: `Data Plane`, `Control Plane`, `VendorAdapter` (Tier 1/Tier 2), `Capability Matrix`, `Canonical Domain Model`, `portal_attempts`, `network_sessions`, `Device Visits`, `Returning Lead`.

### 5.2. Vệ sinh bảo mật repo

- **Không** lưu: `.env`, mật khẩu, API key, shared secret RADIUS, token, khóa mã hóa, PII, MAC/Serial/IP/VLAN/hostname nội bộ thật.
- Dùng placeholder: `<lab-ip>`, `<guest-vlan-id>`, `<portal-domain>`, `<ap22-mgmt-ip>`, `A8:BA:25:XX:XX:XX`, `09***123`.
- Chạy checklist Redaction ([06](./06-lab-test-matrix-and-acceptance.md) §5.2) và `infra/scripts/check_redaction.py` trước mỗi commit chứa bằng chứng.

### 5.3. Cơ chế cổng dừng của PO

1. PO là **Reviewer duy nhất**; mọi thay đổi phạm vi, ADR, Adapter Tier 2, hay chuyển Checkpoint cần PO xác nhận.
2. Tại mỗi **cổng nghiệm thu** ([06](./06-lab-test-matrix-and-acceptance.md) §6) và trước khi `merge`/`tag`/`push`, agent/Dev **dừng và chờ PO**.
3. **Cố vấn Network** chỉ được tham vấn cho đặc thù hạ tầng (VLAN/DNS/ACL/log AP22); phần còn lại Dev chuẩn bị phương án để PO tự duyệt.
4. Thay đổi bộ tài liệu này sau `v2.0` phải đồng bộ **toàn bộ** file liên quan và ghi lại bằng ADR mới khi ảnh hưởng quyết định kiến trúc.
