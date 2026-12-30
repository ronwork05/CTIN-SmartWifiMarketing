# Mẫu Snapshot Tài sản `S1..S4` & `Snapshot Register` — Checkpoint 1 (CP1)

| Thuộc tính | Giá trị |
| :--- | :--- |
| **Mã tài liệu** | `SWM-RUNBOOK-SNAP-TPL` |
| **Nguồn chuẩn** | [07-snapshot-rollback-and-recovery-strategy.md](../../Planning/07-snapshot-rollback-and-recovery-strategy.md) §1–2 · [06-lab-test-matrix-and-acceptance.md](../../Planning/06-lab-test-matrix-and-acceptance.md) §5.2 |
| **Mục tiêu** | Chuẩn hóa việc ghi nhận, tính checksum `SHA-256` và kiểm chứng khôi phục cho 4 nhóm tài sản `S1..S4` |

> **Nguyên tắc bảo mật & lưu trữ (`07` §1, `06` §5.2):**
> 1. Tệp này trong repo **chỉ là mẫu (template)** — chỉ dùng placeholder (`<lab-ip>`, `<guest-vlan-id>`, `<portal-domain>`, `<ap22-mgmt-ip>`, `<core-uplink>`, `A8:BA:25:XX:XX:XX`, `09***123`).
> 2. Bản điền giá trị thật, ảnh chụp màn hình chưa che, file dump DB (`S4`), `.env` và **Snapshot Register đang vận hành** phải lưu tại **kho lưu trữ mã hóa ngoài repo Git**.
> 3. Ảnh chụp bằng chứng đưa vào báo cáo phải qua 7 bước **Checklist Redaction** ([06](../../Planning/06-lab-test-matrix-and-acceptance.md) §5.2) trước khi lưu.

---

## 1. Quy ước Đặt tên & Thời điểm Bắt buộc (`07` §2.1–2.2)

### 1.1. Khi nào bắt buộc chụp Snapshot
1. Trước **mọi** thay đổi cấu hình mạng AP22 / Switch VLAN / Firewall ACL / FreeRADIUS.
2. Trước khi chạy migration Alembic mới (`m001` → `m002` → `m003`).
3. Trước khi bắt đầu mỗi Checkpoint và **ngay sau** khi PO ký nghiệm thu Checkpoint (tạo *Golden Snapshot* của mốc).
4. Trước khi nâng cấp firmware AP22, Docker, OS Lab VM, FreeRADIUS hoặc PostgreSQL.

### 1.2. Quy ước đặt tên
```text
swm-<asset>-<cp>-<YYYYMMDD>-<HHMM>Z-<nn>
```
- `<asset>`: `ap22` (`S1`) | `net` (`S2`) | `vm` (`S3`) | `db` (`S4`)
- `<cp>`: `cp1` | `cp2` | `cp3` | `pilot`
- Thời điểm: luôn theo **UTC** (`Z`).
- Ví dụ hợp lệ: `swm-db-cp1-20261217-0830Z-01`.

### 1.3. Quy trình tạo Golden Snapshot (5 bước bắt buộc, `07` §2.3)
1. **Dừng ghi:** Đặt cờ bảo trì; xác nhận không có phiên kiểm thử nào đang chạy.
2. **Chụp `S1` → `S4`:** Thu thập đủ ảnh/export/dump theo các mẫu ở Mục 2 bên dưới.
3. **Tính `SHA-256` & Ghi sổ:** Chạy `sha256sum` trên từng gói snapshot/dump và ghi vào **Snapshot Register** ngoài repo.
4. **Thử restore `S4` (bắt buộc cho Golden Checkpoint):** Thực hiện `pg_restore` vào DB tạm, kiểm tra `alembic current` và số lượng bảng/seed trước khi xóa DB tạm.
5. **Mở lại / Thực hiện thay đổi:** Chỉ tiến hành bước kế tiếp sau khi bước 1–4 đạt.

---

## 2. Bộ Template theo 4 Tài sản (`S1..S4`)

### 2.1. Template `S1` (`ap22`) — HPE Networking Instant On AP22 (Cloud Portal)

> Vì AP22 (`hpe_instant_on`) có `Tier 2 = UNSUPPORTED` (không có API `provision`/`readback`), snapshot `S1` thực hiện bằng **chụp ảnh toàn bộ màn hình cấu hình trên HPE Instant On Cloud Portal** kèm bảng giá trị chuẩn hóa dưới đây (lưu bản gốc ngoài repo; che tổ chức/MAC/Serial theo `06` §5.2 nếu chia sẻ).

- **Snapshot ID:** `swm-ap22-cp1-<YYYYMMDD>-<HHMM>Z-01`
- **Model / SKU / Firmware:** `APIN0505` / `R4W02A` (`AP22-RW`) / `3.4.2.0`
- **Thiết bị (đã che):** `Eth MAC: A8:BA:25:XX:XX:XX` | `S/N: <redacted>`
- **Thời điểm chụp (UTC):** `<YYYY-MM-DDTHH:MM:SSZ>`

| Hạng mục cấu hình trên Cloud Portal | Giá trị / Placeholder | Trạng thái ảnh chụp | Ghi chú |
| :--- | :--- | :---: | :--- |
| Guest SSID 1 (`DemoBasic`) | `#CTIN-Lab-DemoBasic` | ☐ | Gắn Guest VLAN `<guest-vlan-id>` |
| Guest SSID 2 (`DemoAdvanced`) | `#CTIN-Lab-DemoAdvanced` | ☐ | Dùng từ CP2 (hoặc cấu hình sẵn ở Lab) |
| Guest Portal Type | `External` | ☐ | Trỏ `https://<portal-domain>/portal` |
| Allowed Domains (Walled Garden) | `<portal-domain>`, `captive-2022.aio.cloudauth.net` (tối thiểu) | ☐ | Tắt mọi bypass/Fail-Open |
| External RADIUS Auth Server | `<lab-ip>` · `UDP 1812` · Secret ref: `<vault://radius-secret-cp1>` | ☐ | Không ghi shared secret thật |
| External RADIUS Accounting Server | `<lab-ip>` · `UDP 1813` · Interim interval | ☐ | Xác nhận đồng bộ `Etc/UTC` |
| Session Timeout / Idle Timeout | `Session-Timeout = 900s` (từ RADIUS) | ☐ | Khớp `04` §3.3 |
| Private Network Mode / Bypass | Tắt Fail-Open / Bypass | ☐ | Kiểm tra `A-LAB-06` |

```bash
# Đóng gói ảnh chụp S1 + bảng cấu hình (chạy trên máy lưu bằng chứng ngoài repo)
tar -czf swm-ap22-cp1-<YYYYMMDD>-<HHMM>Z-01.tar.gz ./s1-screenshots/ ./s1-ap22-config.md
sha256sum swm-ap22-cp1-<YYYYMMDD>-<HHMM>Z-01.tar.gz
```

---

### 2.2. Template `S2` (`net`) — Switch / Guest VLAN / Firewall ACL 2 Lớp

- **Snapshot ID:** `swm-net-cp1-<YYYYMMDD>-<HHMM>Z-01`
- **Thời điểm chụp (UTC):** `<YYYY-MM-DDTHH:MM:SSZ>`

| Lớp kiểm soát | Nội dung cần export / xác minh | Giá trị / Placeholder | Đạt |
| :--- | :--- | :--- | :---: |
| Switch Port / VLAN | Port nối AP22 tagged VLAN `<guest-vlan-id>`, native/mgmt tách biệt | `<guest-vlan-id>` | ☐ |
| ACL Lớp 1 (AP22 Pre-auth) | Chỉ mở DNS/DHCP, `TCP 443` tới `<lab-ip>`, Walled Garden tối thiểu | `02` §5.1 | ☐ |
| ACL Lớp 2 (Firewall / UFW sau AP) | Chặn Guest VLAN → LAN nội bộ, `<ap22-mgmt-ip>`, `<core-uplink>`, SSH `22`, PG `5432` | `02` §5.1 | ☐ |
| Cô lập RADIUS (`UDP 1812/1813`) | Chỉ mở `1812/1813` giữa `<ap22-mgmt-ip>` ↔ `<lab-ip>`; chặn từ Guest VLAN | `02` §5.1 | ☐ |

```bash
# Export cấu hình Firewall/UFW trên Lab VM (lưu ngoài repo)
mkdir -p /secure-backups/cp1/s2
sudo ufw status numbered > /secure-backups/cp1/s2/ufw-status.txt
sudo iptables-save > /secure-backups/cp1/s2/iptables-rules.v4
ip -br addr > /secure-backups/cp1/s2/ip-addr.txt
tar -czf /secure-backups/cp1/swm-net-cp1-<YYYYMMDD>-<HHMM>Z-01.tar.gz -C /secure-backups/cp1/s2 .
sha256sum /secure-backups/cp1/swm-net-cp1-<YYYYMMDD>-<HHMM>Z-01.tar.gz
```

---

### 2.3. Template `S3` (`vm`) — Lab VM & Container Stack

- **Snapshot ID:** `swm-vm-cp1-<YYYYMMDD>-<HHMM>Z-01`
- **Thời điểm chụp (UTC):** `<YYYY-MM-DDTHH:MM:SSZ>`
- **Hypervisor VM Snapshot Name/ID:** `<hypervisor-snapshot-ref>`
- **Git Commit & Tag:** `<git-commit-sha>`
- **Docker Images (pinned tags/digests):** `postgres:16` / `nginx:1.27-alpine` / `freeradius` / `swm-backend`

| Thành phần cần lưu bản sao có checksum | Nơi lưu | Ghi chú bảo mật | Đạt |
| :--- | :--- | :--- | :---: |
| VM Snapshot ở Hypervisor | Hypervisor storage | Tạo khi đã tạm dừng ghi (`07` §2.3) | ☐ |
| `infra/docker-compose.yml`, `infra/nginx/**`, `infra/freeradius/**` | Git + gói tar có checksum | Không chứa secret | ☐ |
| `.env` thực tế & TLS cert/key (`portal.crt`, `portal.key`, `lab-ca/`) | Kho backup mã hóa ngoài repo | Quyền `0600`, không đưa lên Git | ☐ |
| Trạng thái đồng hồ hệ thống | `timedatectl` | Xác nhận `Time zone: Etc/UTC` & NTP active | ☐ |

```bash
# Đóng gói cấu hình runtime S3 trên Lab VM (lưu ngoài repo, mã hóa trước khi lưu trữ lâu dài)
timedatectl status > /secure-backups/cp1/s3/timedatectl.txt
git rev-parse HEAD > /secure-backups/cp1/s3/git-commit.txt
docker compose -f infra/docker-compose.yml images > /secure-backups/cp1/s3/docker-images.txt
tar --exclude='infra/nginx/certs' -czf /secure-backups/cp1/swm-vm-cp1-<YYYYMMDD>-<HHMM>Z-01.tar.gz \
    infra/docker-compose.yml infra/nginx infra/freeradius \
    /secure-backups/cp1/s3/timedatectl.txt /secure-backups/cp1/s3/git-commit.txt /secure-backups/cp1/s3/docker-images.txt
sha256sum /secure-backups/cp1/swm-vm-cp1-<YYYYMMDD>-<HHMM>Z-01.tar.gz
```

---

### 2.4. Template `S4` (`db`) — PostgreSQL 16 (Schema + Seed + Data Lab)

- **Snapshot ID:** `swm-db-cp1-<YYYYMMDD>-<HHMM>Z-01`
- **Thời điểm chụp (UTC):** `<YYYY-MM-DDTHH:MM:SSZ>`
- **`alembic current`:** `<m001_cp1_foundation_rev>`

```bash
# 1. Ghi nhận revision Alembic hiện hành
docker compose -f infra/docker-compose.yml exec -T backend alembic current \
    > /secure-backups/cp1/swm-db-cp1-<YYYYMMDD>-<HHMM>Z-01.alembic.txt

# 2. Dump PostgreSQL (custom format, không in password ra CLI/log)
docker compose -f infra/docker-compose.yml exec -T postgres \
    sh -c 'pg_dump -U "$POSTGRES_USER" -d "$POSTGRES_DB" -Fc' \
    > /secure-backups/cp1/swm-db-cp1-<YYYYMMDD>-<HHMM>Z-01.dump

# 3. Tính checksum SHA-256
sha256sum /secure-backups/cp1/swm-db-cp1-<YYYYMMDD>-<HHMM>Z-01.dump \
    > /secure-backups/cp1/swm-db-cp1-<YYYYMMDD>-<HHMM>Z-01.sha256

# 4. Bắt buộc cho Golden Snapshot: thử pg_restore vào DB tạm và xác minh 10 bảng CP1
docker compose -f infra/docker-compose.yml exec -T postgres \
    sh -c 'createdb -U "$POSTGRES_USER" swm_restore_verify'
docker compose -f infra/docker-compose.yml exec -T postgres \
    sh -c 'pg_restore -U "$POSTGRES_USER" -d swm_restore_verify --no-owner --exit-on-error' \
    < /secure-backups/cp1/swm-db-cp1-<YYYYMMDD>-<HHMM>Z-01.dump
docker compose -f infra/docker-compose.yml exec -T postgres \
    sh -c 'psql -U "$POSTGRES_USER" -d swm_restore_verify -c "\dt"'
docker compose -f infra/docker-compose.yml exec -T postgres \
    sh -c 'dropdb -U "$POSTGRES_USER" swm_restore_verify'
```

---

## 3. Mẫu Bảng `Snapshot Register` (Lưu bản thật ngoài repo)

> Sao chép bảng này sang **Snapshot Register** ngoài repo (ví dụ trong kho lưu trữ vận hành mã hóa) để theo dõi mọi snapshot trong suốt vòng đời dự án. Các giá trị dưới đây là dòng mẫu minh họa bằng placeholder.

| Snapshot ID | Asset | Checkpoint | Thời điểm (UTC) | SHA-256 (rút gọn / đầy đủ ngoài repo) | Git Commit | Alembic Current | Firmware / Image Tag | Người tạo & Lý do | Thử Restore (`Y/N`) | Golden (`Y/N`) | Ghi chú |
| :--- | :---: | :---: | :---: | :--- | :--- | :--- | :--- | :--- | :---: | :---: | :--- |
| `swm-ap22-cp1-YYYYMMDD-HHMMZ-01` | `ap22` | `cp1` | `YYYY-MM-DDTHH:MM:00Z` | `<sha256>` | `<git-sha>` | `—` | `AP22 FW 3.4.2.0` | `<operator>` — Pre-Gate S1 | `N` (so khớp ảnh) | `N` | Chờ PO sign-off |
| `swm-net-cp1-YYYYMMDD-HHMMZ-01` | `net` | `cp1` | `YYYY-MM-DDTHH:MM:00Z` | `<sha256>` | `<git-sha>` | `—` | `UFW + Switch ACL` | `<operator>` — Pre-Gate S2 | `N` | `N` | Đã kiểm `TC-CP1-08` |
| `swm-vm-cp1-YYYYMMDD-HHMMZ-01` | `vm` | `cp1` | `YYYY-MM-DDTHH:MM:00Z` | `<sha256>` | `<git-sha>` | `m001` | `nginx:1.27-alpine` | `<operator>` — Pre-Gate S3 | `Y` (drill `RB-03`) | `N` | Kèm Hypervisor ref |
| `swm-db-cp1-YYYYMMDD-HHMMZ-01` | `db` | `cp1` | `YYYY-MM-DDTHH:MM:00Z` | `<sha256>` | `<git-sha>` | `m001` | `postgres:16` | `<operator>` — Pre-Gate S4 | `Y` (`pg_restore` OK) | `N` | Gắn `Y` sau PO ký |
