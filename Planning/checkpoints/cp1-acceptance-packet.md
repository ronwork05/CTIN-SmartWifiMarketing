# Hồ Sơ Nghiệm Thu Checkpoint 1 (CP1) — Trình PO Sign-off Gate

| Thuộc tính | Giá trị |
| :--- | :--- |
| **Mã tài liệu** | `SWM-CP1-ACCEPTANCE-PACKET` |
| **Trạng thái** | **`APPROVED & SIGNED OFF BY PO (2026-12-24) — CP1 COMPLETED`** |
| **Ngày hoàn tất gói nghiệm thu** | `2026-12-24` |
| **Nhánh Git / Base Commit** | `feat/cp1-group-5` → `main` *(base `95b4972` → merge `127e84f` / `1cc99aa`; gắn tag `v0.1.0-cp1` tại `3336d07` ngày `2026-12-30` sau gói post-CP1 hygiene & chuẩn hóa cấu trúc (PR #19))* |
| **Nguồn chuẩn** | [06-lab-test-matrix-and-acceptance.md](../06-lab-test-matrix-and-acceptance.md) §6.1 · [checkpoint-1-execution-plan.md](./checkpoint-1-execution-plan.md) · [07-snapshot-rollback-and-recovery-strategy.md](../07-snapshot-rollback-and-recovery-strategy.md) · [08-architecture-decision-records.md](../08-architecture-decision-records.md) (`ADR-007`) |
| **Người ký duyệt duy nhất** | **PO / Researcher** (tuyệt đối **không** tự đánh dấu ký thay PO trong `06`) |

> **Xác nhận hoàn tất CP1 (`PO Signed-off 2026-12-24`):** Toàn bộ **27/27 task CP1** và **12/12 Test Cases (`TC-CP1-01..12`)** trên phần cứng thật **HPE Instant On AP22 (FW `3.4.2.0`)** đã được PO rà soát và ký duyệt tại [06-lab-test-matrix-and-acceptance.md](../06-lab-test-matrix-and-acceptance.md) §6.1. PO phê duyệt `commit`, `push`, `merge main` và nâng Pre-Sign-off `S1..S4` lên **`Golden = Y`** *(đã gắn tag `v0.1.0-cp1` tại `3336d07` ngày `2026-12-30` sau gói post-CP1 hygiene & chuẩn hóa cấu trúc (PR #19))*.

---

## 1. Bảng Kết quả 12/12 Test Cases (`TC-CP1-01..12`) & Ánh xạ `06 §6.1`

| ID | Nội dung kiểm thử | Hạng mục DoD (`06 §6.1`) | Bằng chứng ngoài repo (đã che tại `evidence/cp1/redacted/`) | Kết quả Kỹ thuật | PO ký |
| :--- | :--- | :--- | :--- | :---: | :---: |
| **`TC-CP1-01`** | E2E phần cứng thật AP22 — **iOS** (`iPhone 16 Pro / iOS 27.2.1`) | `3/3` OS trên AP22 thật | `evidence/cp1/tc-cp1-01-07-ios/` (8 ảnh + `cp1-19-ios-result.md`); `redacted/cp1-19-ios-result.md` | **PASS** | ☑ `2026-12-24` |
| **`TC-CP1-02`** | E2E phần cứng thật AP22 — **Android** (`Android 16 / HyperOS 3.0.303.0`) | `3/3` OS trên AP22 thật | `evidence/cp1/tc-cp1-02-04-06-android/` (14 ảnh + `cp1-20-android-result.md`); `redacted/cp1-20-android-result.md` | **PASS** | ☑ `2026-12-24` |
| **`TC-CP1-03`** | E2E phần cứng thật AP22 — **Windows** (`Windows 11 24H2`) | `3/3` OS trên AP22 thật | `evidence/cp1/tc-cp1-03-08-windows/` (5 ảnh + `cp1-21-windows-result.md`); `redacted/cp1-21-windows-result.md` | **PASS** | ☑ `2026-12-24` |
| **`TC-CP1-04`** | Từ chối điều khoản (`DECLINED`, `0` session, chặn Internet) | Fail-Closed + cô lập Guest | `evidence/cp1/tc-cp1-02-04-06-android/` (`07..08`); `redacted/cp1-20-android-result.md` | **PASS** | ☑ `2026-12-24` |
| **`TC-CP1-05`** | Token hết hạn (`EXPIRED`, `HTTP 403 TOKEN_EXPIRED`, `0` session) | Fail-Closed + cô lập Guest | `evidence/cp1/tc-cp1-02-04-06-android/` (`09..10`); `redacted/cp1-20-android-result.md` | **PASS** | ☑ `2026-12-24` |
| **`TC-CP1-06`** | Replay token (`HTTP 403 TOKEN_EXPIRED`, `session_count=1`, `rowcount=0`) | Fail-Closed + cô lập Guest | `evidence/cp1/tc-cp1-02-04-06-android/` (`14`); `redacted/cp1-20-android-result.md` | **PASS** | ☑ `2026-12-24` |
| **`TC-CP1-07`** | RADIUS Auth/Acct + `INV-1` (`PENDING → ACTIVE/FRESH` sau `Start`, `Session-Timeout=900`) | RADIUS Auth/Acct; Control/Data | `evidence/cp1/tc-cp1-01-07-ios/cp1-19-ios-result.md`; `redacted/cp1-19-ios-result.md` | **PASS** | ☑ `2026-12-24` |
| **`TC-CP1-08`** | Cô lập Guest (`18/18` checks PASS: `16/16` script + `2/2` UDP `1812/1813`) | Fail-Closed + cô lập Guest | `evidence/cp1/tc-cp1-03-08-windows/tc-cp1-08-probe-raw.txt`; `redacted/tc-cp1-08-probe-raw.txt` | **PASS** | ☑ `2026-12-24` |
| **`TC-CP1-09`** | Dừng từng dịch vụ Fail-Closed (`backend`, `postgres`, `freeradius` trên iOS & Android) | Fail-Closed + cô lập Guest | `evidence/cp1/tc-cp1-09-12b-failclosed-rollback.md` + `tc-cp1-09-12b-shots/` (6 ảnh); `redacted/tc-cp1-09-12b-failclosed-rollback.md` | **PASS** | ☑ `2026-12-24` |
| **`TC-CP1-10`** | Capability Truth (`Tier 2 = UNSUPPORTED`, `AdapterNotSupportedError`) | Adapter sạch, `0` vendor branching | `evidence/cp1/tc-cp1-10-11-12a-reconcile-static.md`; `CP1-16` (`pytest` `376/376`) | **PASS** | ☑ `2026-12-24` |
| **`TC-CP1-11`** | Zero Vendor Branching (`check_zero_vendor_branching.py`: `50` files, `0` findings) | Adapter sạch, `0` vendor branching | `evidence/cp1/tc-cp1-10-11-12a-reconcile-static.md`; `redacted/tc-cp1-10-11-12a-reconcile-static.md` | **PASS** | ☑ `2026-12-24` |
| **`TC-CP1-12`** | `(a)` Đối soát log `UTC ±5s` (`6/6` phiên thật, `max_drift=0.0s`) · `(b)` Rollback Drill `RB-01..03` (`10s`/`17s`/`16s`) + Golden `S1..S4` (`pg_restore=Y`, `Golden = Y`) | Log `UTC ±5s` + Snapshot Rollback | `evidence/cp1/reconcile-live-20261224/`, `tc-cp1-09-12b-failclosed-rollback.md`, `snapshots-rehearsal/Snapshot-Register-rehearsal.md` | **PASS** | ☑ `2026-12-24` |

---

## 2. Xác nhận 5 Bất biến Kiến trúc (`INV-1..5`)

| Bất biến | Cơ chế bảo đảm đã kiểm chứng | Trạng thái |
| :--- | :--- | :---: |
| **`INV-1` (Control/Data Separation)** | `GRANT_INITIATED` → `network_sessions = PENDING`; chỉ chuyển `ACTIVE (FRESH)` sau `RADIUS Accounting Start`. Đã kiểm chứng cả lượt pre-fix không có `Start` vẫn giữ `PENDING/UNKNOWN` (`TC-CP1-07`) | **PASS** |
| **`INV-2` (Zero-Trust & Fail-Closed)** | Bỏ qua `tenant_id` từ client; validate `https` + `allowed_grant_hosts_json`; atomic `UPDATE ... rowcount=0`; lỗi trả `400/403/503`; dừng `backend`/`postgres`/`freeradius` đều chặn Internet (`TC-CP1-04..06, -08, -09`) | **PASS** |
| **`INV-3` (Capability Truth)** | `hpe_instant_on` khai báo `Tier 2 = UNSUPPORTED`, `fetch_telemetry = UNKNOWN`; raise `AdapterNotSupportedError` (`501`) (`TC-CP1-10`, `CP1-16`) | **PASS** |
| **`INV-4` (Privacy-by-Design)** | Băm MAC (`HMAC-SHA256`), không ghi PII/MAC/secret thô; kiểm toán Redaction 7/7 (`check_redaction.py` trên `evidence/cp1/redacted/`: `11` files, `0` findings, `exit=0`) (`CP1-25`) | **PASS** |
| **`INV-5` (Vendor-Agnostic Core)** | `check_zero_vendor_branching.py backend/src/swm` → `PASS` (`50` files, `0` findings) (`TC-CP1-11`) | **PASS** |

---

## 3. Tóm tắt Kiểm chứng Kỹ thuật & Snapshot Pre-Sign-off (`CP1-16`, `CP1-22..26`)

- **Kiểm thử tự động & tĩnh (`CP1-16`):** `pytest` **376/376 passed** (`0` failed, `0` skipped, gồm live PostgreSQL 16); `ruff check` & `ruff format --check` (`77` files) **PASS**; `mypy --strict` (`56` source files) **0 lỗi**; `check_zero_vendor_branching.py` **PASS (`50` files, `0` findings)**.
- **Đối soát log live `UTC ±5s` (`CP1-23`):** `reconcile_logs.py` trên `6/6` phiên phần cứng thật Nhóm 7 → `matched_count=6`, **`max_drift_seconds=0.0`**, `tolerance_seconds=5.0`, `violation_count=0`; `VM_Lab` chạy `Etc/UTC`, NTP `active / synchronized: yes`.
- **Diễn tập Rollback `< 15 phút` (`CP1-22`):** **`RB-01 = 10s`**, **`RB-02 = 17s`** (restore `S4` + `downgrade base → upgrade head` `13` bảng), **`RB-03 = 16s`**; đủ `5/5` bước xác minh Fail-Closed `07 §3.4` + smoke `TC-CP1-04` (`DECLINED`, `0` session) & `TC-CP1-09` (`HTTP 503`).
- **Kiểm định Redaction 7/7 (`CP1-25`):** `evidence/cp1/redaction-audit-report.md` — `check_redaction.py` trên `evidence/cp1/redacted/` **`PASS` (`11/11` files, `0` findings, `exit=0`)**; quét repo `Planning infra` (`48` files, `4` false-positive cú pháp shell/placeholder) và repo excluding `tests/` (`120` files, `0` bí mật/MAC/IP thật); `0` file `.env` hay ảnh chụp trong Git repo (`37` ảnh bằng chứng + `8` ảnh Pre-Test `S1` + `7` ảnh Pre-Sign-off `S1` lưu riêng ngoài Git).
- **Golden CP1 Snapshot `S1..S4` (`CP1-26`, `Golden = Y` sau khi PO ký duyệt `2026-12-24`):**
  - `S1`: `swm-ap22-cp1-20261224-0839Z-01` (`snapshots-rehearsal/pre-signoff-s1/`, `7` ảnh `1920x1080`, `SHA256SUMS.txt`, chỉ đọc, Shared Secret không lộ)
  - `S2`: `swm-net-cp1-20261224-0838Z-01` (`SHA-256: 4d1ccd1af95c7f92046f02fc017c7824d73fa4ff5d02e3d9ce5114ea4975564e`)
  - `S3`: `swm-vm-cp1-20261224-0838Z-01` (`SHA-256: 05ad760a1b6959e35e87962c729ce573d511508884c80b47682e5df1fee79620`)
  - `S4`: `swm-db-cp1-20261224-0838Z-01` (`SHA-256: 589080b208e51beb405e32b2eefee3d59d6182de91927bada8be47e9d8825d59`) — **`pg_restore=Y`** (`13` bảng, `alembic=m001_cp1_foundation`, `network_sessions=10`, `radacct=6`, `analytics_events=84`, `accounting_events=12`, `portal_attempts=49`, `radpostauth=678`, đã `DROP DATABASE swm_restore_verify`).

---

## 4. Hạng mục Mở / Ngoại lệ Chuyển tiếp Sang Giai đoạn Sau

1. **`A-LAB-01` (Tagged Guest VLAN `<guest-vlan-id>`):** PO đã duyệt `Closed — Deferred` ngày `2026-12-23` (CP1 Lab dùng `AP-NAT + Restricted + UFW + DOCKER-USER`). Bắt buộc đánh giá & triển khai Tagged Guest VLAN **trước `Test Small Size`** ([09-risks-assumptions-and-open-items.md](../09-risks-assumptions-and-open-items.md) §2, §4).
2. **`R-01` (Android 16 CNA WebView):** WebView CNA mặc định trên Android 16 chỉ tin System CA; khi dùng Local Lab Root CA cần chạm `CONTINUE ANYWAY VIA BROWSER` → Chrome. Môi trường Production dùng CA công cộng sẽ không gặp bước này.
3. **`A-LAB-05` & `A-LAB-06`:** Đã **`Closed`** ngày `2026-12-24` sau xác minh thực nghiệm AP22 FW `3.4.2.0` (`TC-CP1-08` `18/18` PASS, `HTML_FORM_POST`, `Message-Authenticator`, `Session-Timeout=900`, `Start/Stop`, Private Network Mode/CoA `UNSUPPORTED`).
4. **Local Lab Root CA (`3/3` OS):** Đã hoàn tất cài đặt & xác minh trên Windows, iOS, Android (`evidence/cp1/2026-12-24-ca-3os/`).
5. **Ảnh chụp màn hình gốc ngoài Git:** Nếu cần chia sẻ ảnh trong `evidence/cp1/` hoặc `snapshots-rehearsal/` ra ngoài kho nội bộ, cần che thủ công vùng tên tổ chức/site/MAC/Serial.

---

## 5. Xác nhận Cổng Dừng PO (ĐÃ KÝ DUYỆT)

- **Quyết định PO:** ☑ Phê duyệt CP1 (mở khóa CP2, cho phép `merge main` & nâng `S1..S4` lên `Golden = Y`; đã gắn tag `v0.1.0-cp1` ngày `2026-12-29`) | ☐ Yêu cầu bổ sung
- **Ngày ký:** `2026-12-24`
- **Ghi chú PO:** `PO đã rà soát & ký duyệt CP1 ngày 2026-12-24; cho phép commit, push, merge main và nâng snapshot lên Golden = Y (chưa gắn tag CP1). Cập nhật hậu-CP1 (2026-12-29): PO đã hoàn tất gói CI/hygiene (PR #14/#15/#17/#18) và gắn tag v0.1.0-cp1 tại main @ 3336d07 (cập nhật 2026-12-30 sau PR #19).`
