# 07 — Snapshot Rollback & Recovery Strategy — CTIN Smart WiFi Marketing (SWM)

| Thuộc tính | Giá trị |
| :--- | :--- |
| **Mã tài liệu** | `SWM-PLN-07` |
| **Đối tượng đọc chính** | Network, Ops, Dev, PO |
| **Trạng thái** | `Active Baseline v2.0` (lập `2026-12-16`) |
| **Quyết định nền** | `B1` → `ADR-007` (DoD #4 của CP1), `A4` → `ADR-005` (Fail-Closed) |
| **Liên quan** | [02](./02-system-architecture.md) · [04](./04-hardware-abstraction-and-adapter-spec.md) · [06](./06-lab-test-matrix-and-acceptance.md) · [09](./09-risks-assumptions-and-open-items.md) |

> **Nguyên tắc bất biến:** Sau **mọi** thao tác rollback/khôi phục, hệ thống phải được xác minh **Fail-Closed** (§3.4) trước khi cho phép khách truy cập. Không có chế độ Fail-Open/Bypass trong bất kỳ kịch bản sự cố nào (§4).
> **Bảo mật:** Snapshot/Runbook trong repo **không** chứa secret, IP/VLAN/hostname nội bộ thật, MAC/Serial thật; dùng placeholder.

---

## 1. Phân loại 4 tài sản cần Snapshot

| # | Tài sản | Nội dung | Cách snapshot | Nơi lưu |
| :-: | :--- | :--- | :--- | :--- |
| **S1** | **HPE Instant On AP22 (Cloud Portal)** | SSID, Guest Portal `External`, RADIUS (server/port/secret ref), Allowed Domains, VLAN, timeout | Không có API → **chụp ảnh các màn hình cấu hình** + bảng giá trị (đã che) theo template; đánh phiên bản | Thư mục bằng chứng ngoài repo (hoặc `Planning` chỉ chứa **template**, không giá trị thật) |
| **S2** | **Switch / VLAN / Firewall ACL** | Tagged VLAN, ACL 2 lớp, UFW/iptables rules | `export` cấu hình thiết bị / `ufw status numbered` + file rules | Kho cấu hình riêng (không commit secret) |
| **S3** | **Lab VM & Container** | `docker-compose.yml`, Nginx conf, FreeRADIUS conf/templates, `.env` (secret **ngoài** repo), TLS cert/CA | Snapshot VM (hypervisor) **và** bản sao cấu hình có checksum | Hypervisor + kho cấu hình riêng |
| **S4** | **PostgreSQL** | Schema (Alembic revision), seed, dữ liệu Lab | `pg_dump` (schema+data) + ghi `alembic current` | Kho backup riêng, mã hóa |

---

## 2. Golden Snapshot

### 2.1. Khi nào bắt buộc tạo
1. Trước **mọi** thay đổi cấu hình mạng AP22/VLAN/ACL/RADIUS.
2. Trước khi chạy migration Alembic mới (`m001`→`m002`→`m003`→`m004`).
3. Trước khi bắt đầu **mỗi Checkpoint** và **sau** khi PO ký nghiệm thu Checkpoint (tạo *Golden* của mốc).
4. Trước khi nâng cấp firmware AP22, Docker/OS/FreeRADIUS/PostgreSQL.

### 2.2. Quy ước đặt tên & Metadata

`swm-<asset>-<cp>-<YYYYMMDD>-<HHMM>Z-<nn>` — ví dụ: `swm-db-cp2-20261216-0830Z-01`.

| Trường | Nội dung |
| :--- | :--- |
| Asset | `ap22`, `net`, `vm`, `db` |
| Checkpoint | `cp1`, `cp2`, `cp3`, `pilot` |
| Thời điểm | UTC |
| Checksum | `SHA-256` của file snapshot/dump/config bundle |
| Phiên bản liên quan | Commit Git, `alembic current`, firmware, image tag |
| Người tạo / Lý do | Ghi tóm tắt thay đổi sắp thực hiện |
| Tình trạng xác minh | Đã thử restore (`Y/N`) |

### 2.3. Quy trình tạo
1. Dừng ghi: đặt cờ bảo trì; xác nhận không phiên kiểm thử đang chạy.
2. Chụp S1→S4 theo bảng §1.
3. Tính checksum, ghi sổ **Snapshot Register** (bảng markdown/CSV ngoài repo).
4. Thử restore S4 vào DB tạm (kiểm tra `pg_restore` thành công) — bắt buộc cho Golden của mỗi Checkpoint.
5. Chỉ sau đó mới thực hiện thay đổi.

---

## 3. Runbook Rollback Khẩn cấp (mục tiêu < 15 phút)

```mermaid
flowchart TD
    A["Phát hiện sự cố sau thay đổi"] --> B{"Ảnh hưởng"}
    B -->|"Lỗi cấu hình AP22 hoặc mạng"| C["Rollback S1 và S2"]
    B -->|"Lỗi ứng dụng hoặc container"| D["Rollback S3: image tag và cấu hình"]
    B -->|"Lỗi dữ liệu hoặc migration"| E["Rollback S4: Alembic downgrade hoặc restore dump"]
    C --> F["Xác minh Fail-Closed"]
    D --> F
    E --> F
    F --> G{"Fail-Closed đạt?"}
    G -->|"Không"| H["Cô lập: tắt SSID Guest, dừng Portal, giữ chặn, báo PO"]
    G -->|"Có"| I["Chạy smoke test TC-CP1-04 và TC-CP1-09"]
    I --> J["Ghi biên bản và cập nhật Snapshot Register"]
    H --> K["Điều tra, không mở lại cho tới khi đạt"]
```

### 3.1. Lớp AP22 / Mạng (S1, S2)
1. Mở Cloud Portal → khôi phục từng mục theo ảnh/bảng của snapshot (SSID, Guest Portal `External`, RADIUS, Allowed Domains, VLAN).
2. Khôi phục ACL/UFW từ file rules; kiểm tra `ufw status`.
3. Xác nhận thủ công bằng bảng so sánh (không có `readback` API — `UNSUPPORTED`).
4. Nếu không chắc chắn: **tắt SSID Guest** (an toàn) thay vì để cấu hình nửa vời.

### 3.2. Lớp VM/Container (S3)
1. `docker compose down`; checkout commit/tag ổn định; khôi phục file cấu hình từ snapshot (kiểm checksum).
2. `docker compose up -d`; kiểm `healthz`/`readyz`.
3. Nếu VM hỏng nặng: revert snapshot VM ở hypervisor.

### 3.3. Lớp Database (S4)
| Tình huống | Hành động |
| :--- | :--- |
| Migration lỗi, schema chưa có dữ liệu mới | `alembic downgrade -1` (mọi migration phải có `downgrade` đã kiểm thử) |
| Dữ liệu hỏng/đã ghi sai | Dừng ứng dụng → restore `pg_dump` gần nhất vào DB mới → chuyển trỏ → `alembic current` khớp → khởi động |
| Mất `consent_evidences`/`audit_logs` | Khôi phục từ dump; ghi nhận khoảng trống dữ liệu trong biên bản (không tự tạo lại) |

### 3.4. Xác minh Fail-Closed bắt buộc sau khôi phục

| Bước | Kiểm tra | Kỳ vọng |
| :-: | :--- | :--- |
| 1 | Thiết bị Guest **chưa** đi qua Portal | Không có Internet |
| 2 | Chọn **Từ chối** trên Portal (`TC-CP1-04`) | Không có Internet |
| 3 | Dừng FreeRADIUS rồi thử kết nối (`TC-CP1-09`) | Không có Internet; khởi động lại FreeRADIUS |
| 4 | Probe cô lập Guest VLAN (`TC-CP1-08`) | Mọi đích nội bộ bị chặn |
| 5 | E2E 1 thiết bị (`TC-CP1-01`) | Thành công khi đồng ý |

Chỉ khi cả 5 bước đạt mới được **mở lại** SSID Guest.

### 3.5. Drill (diễn tập) bắt buộc cho CP1 (`TC-CP1-12b`)
- Mô phỏng 3 lần: (RB-01) sai cấu hình RADIUS trên AP22; (RB-02) migration giả lập lỗi; (RB-03) container Portal lỗi.
- Ghi thời gian từ phát hiện → Fail-Closed xác nhận; mục tiêu **< 15 phút**; lưu biên bản.

---

## 4. Xử lý Sự cố Mạng & Mất kết nối (luôn Fail-Closed)

| Sự cố | Hiện tượng | Hành vi bắt buộc | Hành động vận hành |
| :--- | :--- | :--- | :--- |
| **Portal down** | Không tải được Portal | Khách **không** được Internet (pre-auth giữ nguyên); Nginx trả `503` | Khởi động lại; xem log; rollback S3 nếu cần |
| **DB down** | Backend/RADIUS không truy vấn được | Backend `503`; FreeRADIUS `Access-Reject` (mặc định từ chối) | Phục hồi PG; kiểm `alembic current` |
| **FreeRADIUS down** | Không có Accept | Không cấp quyền mới; phiên đang chạy hết theo `Session-Timeout` | Khởi động lại; kiểm cổng `1812/1813` |
| **AP22 mất Cloud/WAN** | AP không quản trị được/không ra Internet | Không mở Internet bất thường; cấu hình cũ giữ nguyên; không bật Bypass | Kiểm uplink; xử lý với Cố vấn Network nếu đặc thù hạ tầng |
| **Lệch đồng hồ** | Đối soát lệch > `5 s` | Không ảnh hưởng chặn/cấp; đánh dấu đối soát không tin cậy | Sửa NTP; chạy lại đối soát |
| **Nghi ngờ lộ PII/secret** | Phát hiện trong log/repo | Cô lập; xoay khóa/secret; thông báo PO | Xóa/ẩn danh; ghi `audit_logs`; rà soát lại redaction |

**Cấm tuyệt đối:** bật *Fail-Open/Bypass*, mở Walled Garden rộng, tắt xác thực để "chữa cháy". Mọi ngoại lệ phải có PO phê duyệt bằng văn bản và hết hạn trong thời gian ngắn.

---

## 5. Mục tiêu Backup & DR (RPO / RTO)

> Giá trị là **đề xuất mục tiêu**; chính thức hóa sau khi có số đo thực tế (`TBD-03` — xem [09](./09-risks-assumptions-and-open-items.md)).

| Hạng mục | Test Lab | Test Small Size | Production / Regional |
| :--- | :--- | :--- | :--- |
| **RPO** (mất dữ liệu tối đa) | Về Golden Snapshot gần nhất (dữ liệu giả lập, chấp nhận mất) | ≤ `24 h` (backup hằng ngày) → hướng tới `≤ 1 h` | `≤ 15 phút` (WAL archiving/PITR) |
| **RTO** (thời gian khôi phục) | `< 15 phút` (drill CP1) | `≤ 2 h` | `≤ 1 h` (HA) |
| **Sao lưu DB** | `pg_dump` trước mỗi thay đổi | `pg_dump` hằng ngày + WAL | Streaming replica + PITR |
| **Sao lưu cấu hình (S1–S3)** | Thủ công, có Register | Thủ công + lịch kiểm tra tuần | IaC/GitOps + kiểm soát phiên bản |
| **Mã hóa & lưu trữ** | Local, mã hóa | Off-site, mã hóa | Off-site đa vùng, mã hóa, kiểm soát truy cập |
| **Diễn tập restore** | Mỗi Golden Checkpoint | Hằng tháng | Hằng quý + sau thay đổi lớn |
| **Kiểm chứng sau restore** | Fail-Closed 5 bước (§3.4) | Fail-Closed + smoke test | Fail-Closed + giám sát + runbook |
