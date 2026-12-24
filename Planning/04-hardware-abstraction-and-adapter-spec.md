# 04 — Hardware/Vendor Abstraction & Adapter Spec — CTIN Smart WiFi Marketing (SWM)

| Thuộc tính | Giá trị |
| :--- | :--- |
| **Mã tài liệu** | `SWM-PLN-04` |
| **Đối tượng đọc chính** | Architect, Dev, Network |
| **Trạng thái** | `Active Baseline v2.0` (lập `2026-12-16`) |
| **Quyết định nền** | `A2` → `ADR-003`; `B1` → `ADR-007` |
| **Liên quan** | [02](./02-system-architecture.md) · [03](./03-system-design-document.md) · [05](./05-data-and-analytics-model.md) · [06](./06-lab-test-matrix-and-acceptance.md) · [07](./07-snapshot-rollback-and-recovery-strategy.md) |

> **Nguyên tắc trung thực:** Các sự kiện về AP22 dưới đây là những gì **đã quan sát** trên thiết bị Lab (Firmware `3.4.2.0`). Mọi chi tiết chưa được xác minh được gắn nhãn `Unknown` và phải được kiểm chứng ở `TC-CP1-*` trước khi coi là `Supported`.

---

## 1. Triết lý Zero Vendor Branching & Tiered Capability-Driven Adapter Contract

- **Zero Vendor Branching (INV-5):** Lõi ứng dụng có `0` `if vendor == ...`. Chọn Adapter qua **registry** theo `access_points.vendor_code`; mọi khác biệt hãng (tham số redirect, cơ chế cấp quyền, định dạng log) ở trong Adapter.
- **Capability Truth (INV-3):** Mỗi Adapter công bố **Capability Matrix** (`SUPPORTED / UNSUPPORTED / UNKNOWN`). Lõi **không** gọi và **không** báo thành công cho thao tác không `SUPPORTED`.
- **Capability hiệu lực** = `catalog (Adapter khai báo)` ∩ `binding (cấu hình AP)` ∩ `bằng chứng runtime`. `UNKNOWN` được xử lý như `UNSUPPORTED` cho tới khi có bằng chứng.

| Tầng | Hàm bắt buộc/tùy chọn | Mục đích |
| :--- | :--- | :--- |
| **Tier 1 — Portal & AAA Runtime** (bắt buộc mọi hãng) | `capabilities()`, `parse_entry_request()`, `validate_grant_target()`, `build_grant_action()`, `build_decline_action()`, `extract_reconciliation_keys()` + giao thức **RADIUS Auth/Accounting** (RFC 2865/2866) | Vòng đời Captive Portal, cấp quyền, đối soát phiên |
| **Tier 2 — Active Control & NMS** (tùy năng lực hãng) | `discover()`, `provision()`, `readback()`, `disconnect_session()`, `apply_policy()`, `fetch_telemetry()` | Quản trị chủ động qua API/Controller |

---

## 2. Đặc tả Interface & DTO (Python)

```python
from enum import Enum
from typing import Protocol, Mapping
from pydantic import BaseModel, HttpUrl

class CapabilityState(str, Enum):
    SUPPORTED = "SUPPORTED"
    UNSUPPORTED = "UNSUPPORTED"
    UNKNOWN = "UNKNOWN"

class GrantMethod(str, Enum):
    HTML_FORM_POST = "HTML_FORM_POST"
    HTTP_REDIRECT = "HTTP_REDIRECT"
    RADIUS_AUTH = "RADIUS_AUTH"

class AdapterCapabilityMatrix(BaseModel):
    vendor_code: str
    adapter_version: str
    tier1: dict[str, CapabilityState]        # 6 hàm Tier 1 + radius_auth, radius_accounting
    tier2: dict[str, CapabilityState]        # 6 hàm Tier 2
    grant_methods: list[GrantMethod]
    notes: str = ""

class EntryContext(BaseModel):               # kết quả parse_entry_request()
    vendor_code: str
    ap_identifier: str                       # định danh AP/site theo vendor (đã xác minh)
    ssid: str | None
    client_mac: str                          # chỉ trong bộ nhớ; KHÔNG log; băm trước khi lưu
    client_ip: str | None
    vendor_context: Mapping[str, str]        # tham số gốc đã whitelist

class ValidatedGrantTarget(BaseModel):       # kết quả validate_grant_target()
    host: str
    url: HttpUrl                             # https, host ∈ allowed_grant_hosts

class GrantAction(BaseModel):                # kết quả build_grant_action()
    method: GrantMethod
    target: ValidatedGrantTarget
    fields: dict[str, str] = {}              # cho HTML_FORM_POST (credential một lần)
    radius_expected: bool = False

class DeclineAction(BaseModel):
    message_key: str
    retry_allowed: bool

class ReconciliationKeys(BaseModel):
    correlation_key: str
    client_mac_hash: str
    ap_mac_hash: str | None
    acct_session_id: str | None

class VendorAdapter(Protocol):
    # Tier 1 (bắt buộc)
    def capabilities(self) -> AdapterCapabilityMatrix: ...
    def parse_entry_request(self, query: Mapping[str, str], headers: Mapping[str, str]) -> EntryContext: ...
    def validate_grant_target(self, ctx: EntryContext, allowed_hosts: list[str]) -> ValidatedGrantTarget: ...
    def build_grant_action(self, ctx: EntryContext, target: ValidatedGrantTarget, attempt_ref: str) -> GrantAction: ...
    def build_decline_action(self, ctx: EntryContext) -> DeclineAction: ...
    def extract_reconciliation_keys(self, ctx: EntryContext) -> ReconciliationKeys: ...
    # Tier 2 (tùy chọn; mặc định raise AdapterNotSupportedError)
    def discover(self, profile_ref: str) -> list[dict]: ...
    def provision(self, ap_id: str, desired: dict, idempotency_key: str) -> dict: ...
    def readback(self, ap_id: str) -> dict: ...
    def disconnect_session(self, session_ref: str, idempotency_key: str) -> dict: ...
    def apply_policy(self, session_ref: str, policy: dict, idempotency_key: str) -> dict: ...
    def fetch_telemetry(self, ap_id: str) -> dict: ...
```

### 2.1. Taxonomy lỗi (Fail-Closed)

| Lỗi | HTTP | Ý nghĩa | Hành vi |
| :--- | :---: | :--- | :--- |
| `AdapterValidationError` | `400` | Entry sai/thiếu tham số | Từ chối, không tạo attempt hợp lệ |
| `InvalidGrantTargetError` | `403` | Host ∉ allowlist / không `https` | Từ chối, không redirect |
| `AdapterNotSupportedError` | `501`/`422` | Gọi hàm `UNSUPPORTED`/`UNKNOWN` | Chặn; hiển thị trạng thái "không hỗ trợ"; chuyển Runbook |
| `AdapterIntegrationError` | `503` | Lỗi tích hợp/timeout | Không cấp quyền; giữ `PENDING`/`ERROR` |
| `AdapterUnreachableError` | `503` | Không tới được vendor | Không cấp quyền; cảnh báo vận hành |

Quy tắc chung: `Unknown`/timeout **không** bao giờ được diễn giải là thành công; lõi chuyển sang đối soát.

---

## 3. Hồ sơ thực nghiệm `HPE Networking Instant On AP22` (`hpe_instant_on`)

### 3.1. Thông tin thiết bị (đã che dữ liệu nhạy cảm)

| Thuộc tính | Giá trị |
| :--- | :--- |
| Model / SKU | `APIN0505` / `R4W02A` (`AP22-RW`) |
| Firmware | `3.4.2.0` |
| Quản trị | HPE Instant On Cloud Portal (không có Public API cấu hình) |
| Nguồn | `PoE 802.3af Class 3` hoặc `12V === 1A` rời |
| MAC/Serial | Chỉ lưu dạng đã che (ví dụ `A8:BA:25:XX:XX:XX`); **không** lưu giá trị thật trong repo |
| Guest Portal | `Type: External` |

### 3.2. Bộ tham số redirect đã quan sát (`cmd=login`)

| Tham số | Ý nghĩa | Xử lý |
| :--- | :--- | :--- |
| `cmd` | Lệnh (`login`) | Whitelist |
| `mac` | MAC client | Chỉ trong bộ nhớ → băm `HMAC-SHA256(tenant_salt, mac)`; không log |
| `network` | Tên mạng/SSID | Dùng map `access_points`/SSID |
| `ip` | IP client | Dùng đối soát; không log thô lâu dài |
| `apmac` | MAC AP (che OUI trong log) | Băm khi đối soát |
| `site` | Site Instant On | Tham gia resolve binding |
| `post` | Host nhận POST xác thực (`captive-2022.aio.cloudauth.net`) | **Phải** ∈ `allowed_grant_hosts_json` |
| `url` | URL người dùng định truy cập | Không phản chiếu thô; chỉ dùng sau khi kiểm allowlist |

### 3.3. Hồ sơ Capability

| Năng lực | Trạng thái | Ghi chú / Bằng chứng |
| :--- | :---: | :--- |
| `parse_entry_request` | `SUPPORTED` | Đã bắt tham số thật |
| `validate_grant_target` | `SUPPORTED` | `https://captive-2022.aio.cloudauth.net/cgi-bin/login` |
| `build_grant_action` = `HTML_FORM_POST` | `SUPPORTED` | **Đã xác minh live (`2026-12-24`, AP22 FW `3.4.2.0`):** `cmd=authenticate`, trường `user` & `password` (đều là `<attempt_id>`) tới `https://captive-2022.aio.cloudauth.net/cgi-bin/login`; `Allowed Domains` trên Cloud Portal chỉ cần `<portal-domain>` |
| `build_decline_action` | `SUPPORTED` | Thuần phần mềm |
| `extract_reconciliation_keys` | `SUPPORTED` | `correlation_key`, hash MAC, `Acct-Session-Id` |
| RADIUS Auth `UDP 1812` | `SUPPORTED` | External RADIUS; `Session-Timeout = 900 s` đã xác minh live (`acctterminatecause = Session-Timeout`). **Lưu ý bắt buộc:** khi bật `Require RADIUS Message-Authenticator` trên Cloud Portal, FreeRADIUS phải gắn `&Message-Authenticator := 0x00` ở cả `post-auth` và `Post-Auth-Type REJECT` |
| RADIUS Accounting `UDP 1813` | `SUPPORTED` | **Đã xác minh live (`2026-12-24`):** `Start` & `Stop` (`Session-Timeout`, `Idle-Timeout`) chuyển trạng thái `PENDING → ACTIVE → ENDED` (`INV-1`) |
| `discover` | `UNSUPPORTED` | Không API |
| `provision` | `UNSUPPORTED` | Cấu hình qua Runbook ([07](./07-snapshot-rollback-and-recovery-strategy.md)) |
| `readback` | `UNSUPPORTED` | Xác minh thủ công có chụp bằng chứng |
| `disconnect_session` (CoA/API) | `UNSUPPORTED` | Phiên kết thúc theo `Session-Timeout`/Stop |
| `apply_policy` | `UNSUPPORTED` | Chính sách tĩnh theo cấu hình AP |
| `fetch_telemetry` | `UNKNOWN` | Chỉ Accounting; kiểm chứng sau |
| Chạy Private Network Mode / CoA | `UNSUPPORTED` | Đã xác minh UI/Wizard Cloud Portal (`2026-12-17`/`2026-12-24`, `A-LAB-06`): không có nút Private Network Mode riêng, không hỗ trợ RADIUS CoA/RFC 5176 (`UDP 3799`) |

> Hệ quả: với AP22, các thao tác Tier 2 **bị chặn ở lõi** (`AdapterNotSupportedError`); cấu hình AP22 là **thao tác vận hành thủ công có Runbook + Snapshot**, không giả lập tự động.

### 3.4. Sequence AP22 ↔ Portal ↔ FreeRADIUS

```mermaid
sequenceDiagram
    autonumber
    participant AP as AP22
    participant P as SWM Portal
    participant AD as hpe_instant_on Adapter
    participant CL as HPE Cloud Auth
    participant R as FreeRADIUS
    participant DB as PostgreSQL

    AP-->>P: Redirect: cmd, mac, network, ip, apmac, site, post, url
    P->>AD: parse_entry_request, validate_grant_target
    AD-->>P: EntryContext và target cloudauth
    P-->>AP: Portal, sau đồng ý: GrantAction HTML_FORM_POST
    AP->>CL: POST login
    CL->>R: Access-Request UDP 1812
    R->>DB: Kiểm tra attempt GRANT_INITIATED trong cửa sổ 120 giây
    DB-->>R: Hợp lệ hoặc không
    R-->>CL: Access-Accept kèm Session-Timeout 900, hoặc Access-Reject
    CL-->>AP: Cho phép hoặc chặn client
    AP->>R: Accounting Start, Interim-Update, Stop UDP 1813
    R->>DB: accounting_events và network_sessions
```

### 3.5. Quy tắc cấu hình `FreeRADIUS` (mức thiết kế)
- `rlm_sql` truy vấn `portal_attempts` + `network_sessions`; **chỉ** `Access-Accept` khi `status = 'GRANT_INITIATED'` và nằm trong cửa sổ ngắn (mặc định `120 s`) kể từ `GRANT_INITIATED`.
- Trả `Session-Timeout = 900` (có thể cấu hình theo `policy_config`).
- Mặc định **từ chối** (`Access-Reject`) nếu DB không truy cập được (Fail-Closed).
- Shared secret mạnh, ngoài repo; chỉ nhận từ `<ap22-mgmt-ip>`/Cloud Auth đã xác định; cô lập khỏi Guest VLAN.
- `radpostauth` **không** lưu mật khẩu/credential (lưu `[REDACTED]`).
- Ghi `acct_session_id` vào `accounting_events` để đối soát `UTC ±5s`.

---

## 4. Mock Adapter (`mock`) — Chỉ Dev/CI

| Hạng mục | Quy định |
| :--- | :--- |
| Mục đích | Chạy kiểm thử tự động/contract test; phát triển UI mà không cần AP |
| Phạm vi | Mô phỏng Tier 1; Tier 2 khai báo `UNSUPPORTED` |
| Giới hạn | **Bị chặn khởi động** ở môi trường không-dev (ứng dụng từ chối khi `ENV != dev/ci`) |
| Gate | Kết quả trên `mock` **không** tính vào Gate `3/3` OS hay bất kỳ nghiệm thu Checkpoint nào |
| Contract test | Mọi Adapter (kể cả `mock`) phải qua cùng bộ **contract tests** (`NFR-12`) |

---

## 5. Deployment Pattern dự phòng — Gateway / Soft-Controller Proxy (`Option B`)

Dùng khi điểm bán có **AP giá rẻ/router dân dụng** không hỗ trợ External Captive Portal hoặc RADIUS. **Không phải** kiến trúc lõi.

```mermaid
flowchart LR
    G["Thiết bị khách"] --> BAP["AP dân dụng: chế độ Bridge, Dumb AP"]
    BAP --> GW["Gateway hoặc Soft-Controller: MikroTik, OpenNDS, CoovaChilli"]
    GW -->|"Captive redirect và RADIUS"| SWM["SWM Control Plane"]
    SWM --> ADPG["Adapter Gateway Tier 1, Tier 2 nếu hỗ trợ"]
    GW --> NET["Internet"]
```

| Khía cạnh | Quy định |
| :--- | :--- |
| Điều kiện kích hoạt | AP hiện hữu không thể External Portal/RADIUS **và** PO phê duyệt triển khai thêm Gateway |
| Chi phí | Thêm thiết bị/Gateway tại điểm bán (không dùng cho Lab AP22) |
| Adapter | Một Adapter mới (ví dụ `mikrotik_hotspot`/`opennds`) tuân thủ cùng contract Tier 1/2 |
| Core | Không đổi (`INV-5`) |
| Rủi ro | Điểm hỏng đơn (Gateway); cần HA ở quy mô lớn; ghi nhận trong [09](./09-risks-assumptions-and-open-items.md) |

---

## 6. Blueprint mở rộng đa hãng & Ma trận Capability dự kiến

> **Cảnh báo:** Các ô dưới là **giả thuyết cần kiểm chứng** (`UNKNOWN` cho tới khi có test thật theo [CAT-BR-04](./docs/WMP_SRS_v1.0/WMP_SRS_v1.0_Structure_and_Summary.md): `SUPPORTED` bắt buộc có bằng chứng).

| Hãng / Nền tảng | Captive Portal ngoài | RADIUS Auth/Acct | API quản trị (Tier 2) | CoA/Disconnect | Ghi chú |
| :--- | :---: | :---: | :---: | :---: | :--- |
| HPE Instant On AP22 | `SUPPORTED` | `SUPPORTED` | `UNSUPPORTED` | `UNSUPPORTED` | Đã quan sát |
| Aruba Central AOS 10 | `UNKNOWN` | `UNKNOWN` | `UNKNOWN` | `UNKNOWN` | Cần Lab: External Captive Portal, Auth Text, RADIUS |
| Cisco Meraki MR | `UNKNOWN` | `UNKNOWN` | `UNKNOWN` | `UNKNOWN` | EXCAP Click-through; Dashboard API |
| Ubiquiti UniFi | `UNKNOWN` | `UNKNOWN` | `UNKNOWN` | `UNKNOWN` | Controller local/cloud |
| TP-Link Omada | `UNKNOWN` | `UNKNOWN` | `UNKNOWN` | `UNKNOWN` | Controller mềm |
| MikroTik | `UNKNOWN` | `UNKNOWN` | `UNKNOWN` | `UNKNOWN` | Hotspot; có thể làm Gateway Pattern |
| Ruckus | `UNKNOWN` | `UNKNOWN` | `UNKNOWN` | `UNKNOWN` | |

**Quy trình thêm hãng mới (không sửa lõi):** (1) viết Adapter + khai báo Capability; (2) chạy **contract tests**; (3) kiểm thử Lab trên thiết bị thật theo cùng khung `06`; (4) đăng ký vào registry; (5) cập nhật bảng trên với bằng chứng; (6) PO duyệt.
