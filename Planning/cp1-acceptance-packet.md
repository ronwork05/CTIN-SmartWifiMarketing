# Hồ Sơ Nghiệm Thu Checkpoint 1 (CP1) — Trình PO Sign-off Gate

| Thuộc tính | Giá trị |
| :--- | :--- |
| **Mã tài liệu** | `SWM-CP1-ACCEPTANCE-PACKET` |
| **Trạng thái** | **`DRAFT — PENDING HARDWARE GATE (AP22 3/3 OS) & PO SIGN-OFF`** |
| **Ngày khởi tạo khung** | `2026-12-23` |
| **Nguồn chuẩn** | [06-lab-test-matrix-and-acceptance.md](./06-lab-test-matrix-and-acceptance.md) §6.1 · [checkpoint-1-execution-plan.md](./checkpoint-1-execution-plan.md) §5 · [07-snapshot-rollback-and-recovery-strategy.md](./07-snapshot-rollback-and-recovery-strategy.md) · [08-architecture-decision-records.md](./08-architecture-decision-records.md) (`ADR-007`) |
| **Người ký duyệt duy nhất** | **PO / Researcher** (tuyệt đối **không** tự đánh dấu ký thay PO trong `06`) |

> **Cổng dừng bắt buộc:** Tài liệu này hiện chỉ là **bản khung (DRAFT)** dựng sớm. Không được `merge` vào `main`, không gắn tag phát hành CP1, và không bắt đầu CP2 khi chưa có bằng chứng phần cứng thật `3/3` OS trên AP22 và chữ ký trực tiếp của PO tại [06-lab-test-matrix-and-acceptance.md](./06-lab-test-matrix-and-acceptance.md) §6.1.

---

## 1. Đối chiếu 5 Hạng mục Sign-off CP1 (`06 §6.1`) & `TC-CP1-01..12`

| Hạng mục DoD (`06 §6.1`) | Test Case liên quan | Bằng chứng / Đường dẫn (ngoài repo) | Trạng thái Kỹ thuật | PO ký |
| :--- | :--- | :--- | :---: | :---: |
| **1. Adapter sạch, `0` vendor branching, Tier 2 `UNSUPPORTED` trung thực** | `TC-CP1-10`, `TC-CP1-11` (`CP1-16`, `CP1-23`) | `evidence/cp1/tc-cp1-10-11-12a-reconcile-static.md`; `tests/integration/test_capability_truth_and_static_checks.py` | `Pending` *(chờ chạy `pytest`/`ruff`/`mypy` trên `VM_Lab`)* | ☐ Chờ PO |
| **2. `3/3` OS trên AP22 thật** | `TC-CP1-01` (iOS), `TC-CP1-02` (Android), `TC-CP1-03` (Windows) (`CP1-19..21`) | `evidence/cp1/tc-cp1-01-07-ios/`, `tc-cp1-02-04-06-android/`, `tc-cp1-03-08-windows/` | `Pending` *(chờ AP22 thật tại CTIN)* | ☐ Chờ PO |
| **3. Fail-Closed + cô lập Guest** | `TC-CP1-04..06`, `TC-CP1-08`, `TC-CP1-09` (`CP1-16`, `CP1-18`, `CP1-20..22`) | `tests/integration/test_portal_flow_fail_closed.py`; `infra/scripts/probe_guest_isolation.sh`; `evidence/cp1/tc-cp1-09-12b-failclosed-rollback.md` | `Pending` *(đã viết test & script; chờ live)* | ☐ Chờ PO |
| **4. RADIUS Auth/Acct; Control/Data separation** | `TC-CP1-07` (`CP1-19`) | `evidence/cp1/tc-cp1-01-07-ios/`; log FreeRADIUS & `accounting_events` | `Pending` *(chờ AP22 thật tại CTIN)* | ☐ Chờ PO |
| **5. Log `UTC ±5s` + Snapshot Rollback `< 15 phút`** | `TC-CP1-12a`, `TC-CP1-12b` (`CP1-22`, `CP1-23`, `CP1-26`) | `evidence/cp1/tc-cp1-10-11-12a-reconcile-static.md`; `infra/runbooks/emergency-rollback-runbook.md`; `Snapshot-Register` ngoài repo | `Pending` *(đã có runbook; chờ drill & `pg_restore` live)* | ☐ Chờ PO |

---

## 2. Xác nhận 5 Bất biến Kiến trúc (`INV-1..5`)

| Bất biến | Cơ chế bảo đảm chính | Trạng thái |
| :--- | :--- | :---: |
| **`INV-1` (Control/Data Separation)** | `GRANT_INITIATED` → `network_sessions = PENDING`; chỉ chuyển `ACTIVE` khi có `RADIUS Accounting Start` | `Pending` *(chờ `TC-CP1-07` live)* |
| **`INV-2` (Zero-Trust & Fail-Closed)** | Bỏ qua `tenant_id` từ client; validate `https` + `allowed_grant_hosts_json`; atomic `UPDATE ... rowcount=0`; lỗi `400/403/503` | `Pending` *(chờ `TC-CP1-04..06, -09` live)* |
| **`INV-3` (Capability Truth)** | `hpe_instant_on` khai báo `Tier 2 = UNSUPPORTED`, `fetch_telemetry = UNKNOWN`; raise `AdapterNotSupportedError` (`501`) | `Pending` *(chờ `TC-CP1-10` live)* |
| **`INV-4` (Privacy-by-Design)** | Băm MAC (`HMAC-SHA256`), không log PII/MAC/secret thô; redaction checklist `06 §5.2` | `Pending` *(chờ `CP1-25` cuối)* |
| **`INV-5` (Vendor-Agnostic Core)** | `0` nhánh hãng ngoài `backend/src/swm/adapters/` (kiểm bằng `check_zero_vendor_branching.py`) | `Pending` *(chờ xác nhận AST trên `VM_Lab`)* |

---

## 3. Vệ sinh Bảo mật & Redaction Gate (`06 §5.2`, `CP1-25`)

- **Báo cáo ngoài repo:** `evidence/cp1/redaction-audit-report.md`
- **Bản quét sớm repo Git:** `Pending` *(xác nhận lại bằng `python infra/scripts/check_redaction.py .` trên `VM_Lab` trước khi trình PO)*
- **Bản quét bằng chứng Nhóm 7–8 (`evidence/cp1/redacted/`):** `Pending` *(chờ thu thập bằng chứng AP22 thật)*

---

## 4. Hạng mục Mở / Ngoại lệ Chuyển tiếp Sang Giai đoạn Sau

1. **`A-LAB-01` (Tagged Guest VLAN `<guest-vlan-id>`):** PO đã duyệt `Closed — Deferred` ngày `2026-12-23` (CP1 Lab dùng `AP-NAT + Restricted + UFW`). Bắt buộc đánh giá & triển khai Tagged Guest VLAN **trước `Test Small Size`** ([09-risks-assumptions-and-open-items.md](./09-risks-assumptions-and-open-items.md) §2, §4).
2. **`A-LAB-05` (DHCP Reservation & UFW Lớp 2 + `DOCKER-USER`):** Chờ hoàn tất trên `VM_Lab` trước khi chạy `CP1-17` / `TC-CP1-08`.
3. **`A-LAB-06` (`Events -> Export`, `Interim-Update`, `HTML_FORM_POST`):** Chờ xác minh thực nghiệm trên AP22 thật tại `CP1-17` / Nhóm 7.
4. **Local Lab Root CA trên Windows (`CP1-15`):** `iOS` và `Android` đã cài (`2/3` OS); còn thao tác cài trên Windows (`certutil -addstore -f Root`).
5. **Ngoại lệ PO (`§7 bước 5`, `2026-12-23`):** Mở sớm `CP1-16` & `CP1-18` trong lúc `CP1-01`/`CP1-15` còn chờ phần cứng CTIN.

---

## 5. Xác nhận Cổng Dừng PO
- **Quyết định PO:** ☐ Phê duyệt CP1 (mở khóa CP2, cho phép `merge main`, gắn tag & Golden Snapshot) | ☐ Yêu cầu bổ sung
- **Ngày ký:** `<YYYY-MM-DD>`
- **Ghi chú PO:** `<chờ PO ghi nhận>`
