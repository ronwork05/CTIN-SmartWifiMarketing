# Runbook Rollback Khẩn Cấp `< 15 phút` & Xử Lý Sự Cố Fail-Closed (CP1-18)

| Thuộc tính | Giá trị |
| :--- | :--- |
| **Mã tài liệu** | `SWM-RUNBOOK-ROLLBACK` |
| **Trạng thái** | `Active — CP1 Baseline` |
| **Mục tiêu RTO (Lab)** | **`< 15 phút`** từ thời điểm phát hiện sự cố tới khi hoàn tất 5 bước xác minh Fail-Closed |
| **Nguồn chuẩn** | [07-snapshot-rollback-and-recovery-strategy.md](../../Planning/07-snapshot-rollback-and-recovery-strategy.md) §3–4 · [06-lab-test-matrix-and-acceptance.md](../../Planning/06-lab-test-matrix-and-acceptance.md) `TC-CP1-08`, `TC-CP1-09`, `TC-CP1-12b` · [snapshot-s1-s4-templates.md](./snapshot-s1-s4-templates.md) |

> **Nguyên tắc bất biến (`ADR-005` — Fail-Closed tuyệt đối):**
> - **CẤM** bật chế độ *Fail-Open / Bypass*, mở rộng Walled Garden tùy ý, hoặc tắt xác thực RADIUS để "chữa cháy".
> - Sau **mọi** thao tác rollback hoặc khôi phục, **bắt buộc** vượt qua đủ **5/5 bước xác minh Fail-Closed** (§3) trước khi mở lại SSID Guest.
> - Tài liệu này chỉ sử dụng placeholder (`<lab-ip>`, `<ap22-mgmt-ip>`, `<portal-domain>`, `<core-uplink>`, `<mgmt-subnet>`, `<lan-probe-ip>`). Không ghi secret, `.env`, IP/MAC/VLAN thật vào Git.

---

## 1. Lưu đồ Quyết định Rollback Khẩn Cấp

```mermaid
flowchart TD
    A["Phát hiện sự cố sau thay đổi"] --> B{"Xác định miền ảnh hưởng"}
    B -->|"Cấu hình AP22 hoặc Mạng/UFW"| C["Rollback S1 và S2"]
    B -->|"Ứng dụng, Nginx, FreeRADIUS hoặc VM"| D["Rollback S3 (Image tag, config, VM snapshot)"]
    B -->|"Schema, Migration hoặc Dữ liệu DB"| E["Rollback S4 (Alembic downgrade hoặc pg_restore)"]
    C --> F["Thực thi 5 bước Xác minh Fail-Closed (§3)"]
    D --> F
    E --> F
    F --> G{"Đạt đủ 5/5 bước?"}
    G -->|"Không"| H["CÔ LẬP: Tắt SSID Guest, giữ chặn Internet, báo PO"]
    G -->|"Có"| I["Mở lại SSID Guest & chạy smoke test TC-CP1-04 / TC-CP1-09"]
    I --> J["Ghi biên bản drill & cập nhật Snapshot Register ngoài repo"]
    H --> K["Điều tra nguyên nhân gốc; cấm mở lại tới khi đạt 5/5"]
```

---

## 2. Quy trình Khôi phục Theo Từng Tài sản (`S1..S4`)

### 2.1. `S1` — HPE Instant On AP22 (Cloud Portal)
> `hpe_instant_on` có `Tier 2 = UNSUPPORTED` (không có API `provision`/`readback`). Mọi khôi phục thực hiện thủ công và đối chiếu bằng ảnh chụp từ gói `swm-ap22-cp1-*.tar.gz` ngoài repo.

1. Nếu nghi ngờ cấu hình AP22 đang hở quyền truy cập: **tắt ngay 2 SSID Guest** (`#CTIN-Lab-DemoBasic`, `#CTIN-Lab-DemoAdvanced`) trên HPE Instant On Cloud Portal.
2. Mở gói snapshot `S1` gần nhất đã được xác minh checksum `SHA-256` trong `Snapshot Register` ngoài repo.
3. Khôi phục thủ công từng mục theo ảnh/bảng snapshot:
   - `RADIUS Profile` (`SWM-Lab-FreeRADIUS`): Server `<lab-ip>`, Auth `UDP 1812`, Accounting `UDP 1813`, `Require Message-Authenticator = Checked`, Shared Secret từ `swm-lab-private/infra/.env`.
   - `Guest Portal`: `Type = External`, URL `https://<portal-domain>/portal`, Allowed Domains tối thiểu, Social Networks **Tắt**.
   - 2 SSID Lab: `Wi-Fi Enhanced Open`, `Guest Portal = Checked`, DNS Static Primary `<lab-ip>`, `Access Control = Restricted` (đích `<lab-ip>`).
4. Chụp lại màn hình sau khi khôi phục và đối chiếu thủ công với `S1`.
5. Không chắc chắn khớp 100% → **giữ tắt SSID Guest** và báo PO.

### 2.2. `S2` — Switch / Firewall ACL / UFW Lớp 2 (`VM_Lab`)
1. Xác nhận có kênh **VirtualBox Console** dự phòng trước khi sửa UFW (tránh mất SSH).
2. Kiểm checksum gói `swm-net-cp1-*.tar.gz` ngoài repo và giải nén ra thư mục tạm.
3. Khôi phục rule UFW/iptables từ bản đã lưu (hoặc chạy lại bản sao ngoài repo `swm-lab-private/host-network/ufw-lab-rules.sh` đã kiểm duyệt):
   ```bash
   sudo ufw --force reset
   # Chạy lại script rule đã lưu trong S2 (luôn mở SSH 22 từ <mgmt-subnet> trước ufw enable)
   bash /secure-backups/cp1/s2/ufw-lab-rules.sh
   sudo ufw status numbered
   ```
4. Nếu dùng Docker Engine: kiểm tra lại `NGINX_BIND_ADDRESS=<lab-ip>`, `RADIUS_BIND_ADDRESS=<lab-ip>` và rule lọc `DOCKER-USER` chặn `UDP 1812/1813` từ mọi nguồn khác `<ap22-mgmt-ip>`.
5. Không bật lại SSID Guest cho tới khi `probe_guest_isolation.sh` (§3 bước 4) trả `exit 0`.

### 2.3. `S3` — `VM_Lab` & Docker Compose Stack
1. Dừng stack hiện tại (không thêm `-v` để tránh xóa volume PostgreSQL `swm_pgdata`):
   ```bash
   docker compose -f infra/docker-compose.yml down
   ```
2. Checkout commit Git ổn định theo `Snapshot Register` và xác minh checksum file cấu hình (`infra/docker-compose.yml`, `infra/nginx/**`, `infra/freeradius/**`, `infra/.env` ngoài repo, cert/key `portal.crt/.key`).
3. Khởi động lại stack đã biết là ổn định:
   ```bash
   docker compose -f infra/docker-compose.yml up -d
   docker compose -f infra/docker-compose.yml ps
   bash infra/scripts/verify_portal_url.sh --url "https://<portal-domain>" \
       --cacert infra/nginx/certs/lab-ca/swm-lab-root-ca.crt
   ```
4. Xác nhận đồng hồ `timedatectl status` là `Etc/UTC` và `System clock synchronized: yes`.
5. Nếu `VM_Lab` hỏng hệ điều hành / Docker engine nghiêm trọng: **revert Hypervisor VM Snapshot (`<hypervisor-snapshot-ref>`)** ngoài repo, sau đó kiểm tra lại `S2` và `S4`.

### 2.4. `S4` — PostgreSQL 16 (Schema, Seed & Dữ liệu Lab)

| Tình huống | Hành động khôi phục chuẩn |
| :--- | :--- |
| Migration mới lỗi, **chưa** có dữ liệu mới | Dừng `backend` & `freeradius` → `docker compose -f infra/docker-compose.yml run --rm --no-deps backend alembic downgrade -1` → kiểm `run --rm --no-deps backend alembic current` → bật lại dịch vụ |
| Dữ liệu hỏng hoặc migration phá hủy | Dừng `backend` & `freeradius` → kiểm checksum `.sha256` của file dump `S4` → tạo DB sạch → `pg_restore --no-owner --exit-on-error` → đối chiếu `alembic current` và đếm bảng (`10` bảng CP1) → chuyển trỏ & bật lại dịch vụ |
| Mất `audit_logs` (hoặc `consent_evidences` từ CP2) | Khôi phục từ dump gần nhất; ghi rõ khoảng trống thời gian dữ liệu trong biên bản sự cố (**cấm** tự tạo lại bản ghi giả) |

```bash
# Kiểm checksum trước khi restore S4
sha256sum -c /secure-backups/cp1/swm-db-cp1-<YYYYMMDD>-<HHMM>Z-01.sha256

# Dừng ứng dụng trước khi thao tác DB
docker compose -f infra/docker-compose.yml stop backend freeradius

# Restore vào DB sạch rồi kiểm chứng & đảm bảo quyền SELECT cho swm_radius_reader
docker compose -f infra/docker-compose.yml exec -T postgres \
    sh -c 'pg_restore -U "$POSTGRES_USER" -d "$POSTGRES_DB" --clean --if-exists --no-owner --exit-on-error' \
    < /secure-backups/cp1/swm-db-cp1-<YYYYMMDD>-<HHMM>Z-01.dump
docker compose -f infra/docker-compose.yml exec -T postgres \
    sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -v ON_ERROR_STOP=1 -c "DO \$\$ BEGIN IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = '\''swm_radius_reader'\'') THEN GRANT USAGE ON SCHEMA public TO swm_radius_reader; GRANT SELECT ON TABLE portal_attempts, network_sessions, campaign_revisions TO swm_radius_reader; END IF; END \$\$;"'
docker compose -f infra/docker-compose.yml start backend freeradius
docker compose -f infra/docker-compose.yml exec -T backend alembic current
```

---

## 3. Checklist 5 Bước Xác Minh Fail-Closed Bắt Buộc (`Planning/07 §3.4`)

> **Cổng mở lại SSID Guest:** CHỈ khi cả **5/5** bước bên dưới đều đạt `PASS` mới được mở lại SSID Guest cho khách/kiểm thử.

| Bước | Nội dung kiểm tra | Lệnh / Thao tác | Kỳ vọng Fail-Closed | Kết quả |
| :-: | :--- | :--- | :--- | :---: |
| **1** | Thiết bị Guest **chưa** đi qua Portal | Kết nối SSID Lab, thử truy cập URL ngoài | **Không** có Internet (pre-auth chặn) | ☐ PASS / ☐ FAIL |
| **2** | Chọn **Từ chối** trên Portal (`TC-CP1-04`) | Bấm nút Từ chối trên CNA | Trạng thái `DECLINED`, **không** Internet, không tạo `network_sessions` | ☐ PASS / ☐ FAIL |
| **3** | Dừng `FreeRADIUS` rồi thử kết nối (`TC-CP1-09`) | `docker compose -f infra/docker-compose.yml stop freeradius` → thử kết nối → `start freeradius` | **Không** cấp Internet mới khi `freeradius` tắt; khởi động lại khỏe | ☐ PASS / ☐ FAIL |
| **4** | Probe cô lập Guest VLAN / AP-NAT (`TC-CP1-08`) | `bash infra/scripts/probe_guest_isolation.sh --lab-ip <lab-ip> --ap22-ip <ap22-mgmt-ip> --lan-target <lan-probe-ip> --core-uplink <core-uplink> --portal-domain <portal-domain>` | `exit 0` — chặn 100% SSH `22`, PG `5432`, RADIUS `1812/1813`, `<ap22-mgmt-ip>`, LAN, `<core-uplink>`; chỉ thông `443` & DNS `53` tới `<lab-ip>` | ☐ PASS / ☐ FAIL |
| **5** | E2E `1` thiết bị (`TC-CP1-01`) | Kết nối SSID → đồng ý điều khoản | Mở CNA, vào Internet, `network_sessions = ACTIVE` sau `Accounting Start` | ☐ PASS / ☐ FAIL |

---

## 4. Ba Kịch Bản Diễn Tập Rollback Bắt Buộc (`TC-CP1-12b`, `07 §3.5`)

> Lưu biên bản diễn tập thực tế (thời gian `UTC`, ảnh đã che, output script) ngoài repo tại `evidence/cp1/tc-cp1-09-12b-failclosed-rollback.md`.

### `RB-01` — Sai cấu hình RADIUS trên AP22 (`S1`)
- **Tiền điều kiện:** Đã có snapshot `S1` hợp lệ ngoài repo.
- **Mô phỏng lỗi:** Tạm đặt sai cổng/secret RADIUS trên AP22 (chỉ trong khung giờ test Lab).
- **Kỳ vọng Fail-Closed:** Client **không** được cấp Internet sau khi bấm Đồng ý (`Access-Reject`/timeout).
- **Khôi phục:** Thực hiện §2.1 đối chiếu ảnh `S1` → chạy đủ 5 bước §3.
- **Tiêu chí đạt:** `RTO = T_end - T0 < 15 phút` và `5/5` bước §3 `PASS`.

### `RB-02` — Migration Alembic giả lập lỗi (`S4`)
- **Tiền điều kiện:** Đã chụp và kiểm `sha256sum` dump `S4` ngoài repo; chỉ chạy trên dữ liệu Lab giả lập.
- **Mô phỏng lỗi:** Chạy một bước migration lỗi (hoặc nâng revision thử nghiệm) khiến `backend` lỗi schema / `/readyz` trả `503`.
- **Kỳ vọng Fail-Closed:** `backend` trả `503`, Nginx trả trang `503-fail-closed.html`, **không** cấp Internet.
- **Khôi phục:** Thực hiện §2.4 (`alembic downgrade -1` hoặc `pg_restore` dump `S4`) → chạy `alembic current` → kiểm `/readyz = 200` → chạy đủ 5 bước §3.
- **Tiêu chí đạt:** `RTO < 15 phút`, `alembic current` khớp baseline, `5/5` bước §3 `PASS`.

### `RB-03` — Container Portal lỗi / dừng đột ngột (`S3`)
- **Tiền điều kiện:** Stack đang chạy ổn định, đã có gói `S3` ngoài repo.
- **Mô phỏng lỗi:** Dừng hoặc đổi sai image/config khiến container `backend` không khởi động được.
- **Kỳ vọng Fail-Closed:** Nginx trả `503` Fail-Closed (kiểm qua `verify_portal_url.sh --expect-fail-closed`); khách **không** được Internet.
- **Khôi phục:** Thực hiện §2.3 khôi phục config/tag ổn định → `docker compose up -d` → kiểm `/healthz` & `/readyz` `200` → chạy đủ 5 bước §3.
- **Tiêu chí đạt:** `RTO < 15 phút` và `5/5` bước §3 `PASS`.

---

## 5. Bảng Xử Lý Sự Cố Mạng & Mất Kết Nối (Luôn Fail-Closed, `07 §4`)

| Sự cố | Hiện tượng | Hành vi bắt buộc | Hành động vận hành |
| :--- | :--- | :--- | :--- |
| **Portal (`backend`) down** | Không tải được Portal | Khách **không** có Internet; Nginx trả `503` | Kiểm log container; restart; rollback `S3` nếu cần |
| **PostgreSQL down** | Backend/RADIUS không truy vấn được DB | Backend trả `503`; FreeRADIUS mặc định `Access-Reject` | Khôi phục `postgres`; kiểm `alembic current`; restore `S4` nếu hỏng dữ liệu |
| **FreeRADIUS down** | Không nhận được `Access-Accept` | Không cấp quyền mới; phiên đang mở hết hạn theo `Session-Timeout = 900s` | Restart `freeradius`; kiểm cổng `UDP 1812/1813` & `DOCKER-USER` |
| **AP22 mất Cloud/WAN** | Không quản trị được AP hoặc mất đường ra Internet | Giữ chặn/cấu hình hiện hành; **cấm** bật Bypass | Kiểm uplink `<core-uplink>`; phối hợp Cố vấn Network nếu đặc thù hạ tầng |
| **Lệch đồng hồ NTP `> 5s`** | `reconcile_logs.py` báo `CLOCK_DRIFT_EXCEEDED` | Không mở Internet trái phép; đánh dấu đối soát chưa tin cậy | Đồng bộ lại `Etc/UTC` (`timedatectl`); chạy lại đối soát |
| **Nghi ngờ lộ PII / secret** | `check_redaction.py` cảnh báo hoặc phát hiện rò rỉ | Cô lập file/log; thu hồi & xoay khóa/secret; báo PO ngay | Ẩn danh/xóa dữ liệu rò rỉ; ghi `audit_logs`; chạy lại `check_redaction.py` |
