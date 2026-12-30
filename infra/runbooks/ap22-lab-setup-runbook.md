# Runbook Thiết lập Hạ tầng Lab Thật — HPE Instant On AP22 (CP1-15)

| Thuộc tính | Giá trị |
| :--- | :--- |
| **Mã tài liệu** | `SWM-RUNBOOK-AP22-LAB` |
| **Trạng thái** | `Active — Verified (CP1-15 Done, 2026-12-24)` |
| **Cập nhật** | `2026-12-24` |
| **Nguồn chuẩn** | [02-system-architecture.md](../../Planning/02-system-architecture.md) §5.1 · [04-hardware-abstraction-and-adapter-spec.md](../../Planning/04-hardware-abstraction-and-adapter-spec.md) §3 · [06-lab-test-matrix-and-acceptance.md](../../Planning/06-lab-test-matrix-and-acceptance.md) §1, §5.2 · [07-snapshot-rollback-and-recovery-strategy.md](../../Planning/07-snapshot-rollback-and-recovery-strategy.md) · [09-risks-assumptions-and-open-items.md](../../Planning/09-risks-assumptions-and-open-items.md) §2 |

> **Cảnh báo bảo mật & nguyên tắc Fail-Closed (`ADR-005`, `06` §5.2):**
> 1. Tệp này trong Git **chỉ sử dụng placeholder chuẩn** (`<lab-ip>`, `<ap22-mgmt-ip>`, `<portal-domain>`, `<guest-vlan-id>`, `<core-uplink>`, `A8:BA:25:XX:XX:XX`, `<redacted>`). Tuyệt đối không ghi IP thật, VLAN thật, MAC/Serial thật, UUID site, `.env` hay secret vào Git.
> 2. Mọi giá trị thật và file `.env` được lưu riêng **ngoài repo** tại `swm-lab-private/` (phân quyền chặt, đồng bộ cấu trúc biến theo `infra/.env.example`).
> 3. **Cấm tuyệt đối** bật *Fail-Open/Bypass*, mở rộng Walled Garden tùy ý, hoặc mở cổng PostgreSQL `5432` ra ngoài mạng Docker nội bộ.

---

## 1. Tổng quan Inventory Lab (Chỉ Placeholder)

| Thành phần | Thông số chuẩn / Placeholder | Ghi chú trạng thái |
| :--- | :--- | :--- |
| **HPE Instant On AP22** | Model `APIN0505` / SKU `R4W02A`, Firmware `3.4.2.0`, `Eth MAC: A8:BA:25:XX:XX:XX`, `S/N: <redacted>`, IP `<ap22-mgmt-ip>`, Uplink `<core-uplink>` | Quản trị qua HPE Instant On Cloud Portal (`Tier 2 = UNSUPPORTED`) |
| **Lab VM (`VM_Lab`)** | Ubuntu Server `26.04.1 LTS` (đã chụp `Snapshot S3` nền sạch ngoài repo), `Bridged Adapter` `<netplan-interface>` IP tĩnh `<lab-ip>`, `NTP Etc/UTC`, DNS nội bộ `swm-lab-dns` (`dnsmasq` tại `<lab-ip>:53`) | Chờ áp Netplan `<lab-ip>` + UFW Lớp 2 trước khi cài Docker Engine & `CP1-17` |
| **2 SSID Lab** | `#CTIN-Lab-DemoBasic`, `#CTIN-Lab-DemoAdvanced` (`2.4/5 GHz`, `Wi-Fi Enhanced Open`, `Guest Portal = Checked`) | Dùng `AP-NAT + Restricted` cho CP1 Lab (PO duyệt `2026-12-23`; Tagged VLAN dời sang trước `Test Small Size`) |
| **Thiết bị iOS** | `<ios-device-profile>` (ghi `model`, `iOS version`, trạng thái Private Wi-Fi Address) | Chờ cài Local Lab Root CA (`A-LAB-04`) |
| **Thiết bị Android** | `<android-device-profile>` (ghi `model`, `Android version`, trạng thái Randomized MAC) | Chờ cài Local Lab Root CA (`A-LAB-04`) |
| **Thiết bị Windows** | `<windows-device-profile>` (ghi `OS build`, trạng thái Random Hardware Addresses) | Chờ cài Local Lab Root CA (`A-LAB-04`) |

---

## 2. Chuẩn bị `VM_Lab`: Snapshot S3, Netplan IP tĩnh & NTP (`A-LAB-02`, `A-LAB-03`)

0. **Xác nhận tiền đề `Snapshot S3` nền sạch & ranh giới mạng (`07` §1–2):**
   - Xác nhận đã lưu `Snapshot S3` nền sạch của `VM_Lab` (`Ubuntu Server 26.04.1 LTS`) tại Hypervisor + ghi `Snapshot Register` **ngoài repo** (`swm-lab-private/`) để đảm bảo rollback `< 15 phút` nếu sai cấu hình mạng/tường lửa.
   - Xác nhận card mạng `Bridged Adapter` (`<netplan-interface>`) tách biệt Guest VLAN / AP-NAT khỏi LAN nội bộ và đã chuẩn bị **VirtualBox Console** dự phòng trước khi đổi Netplan hoặc bật UFW.

1. **Cấu hình IP tĩnh `<lab-ip>` bằng Netplan (mẫu `infra/host-network/01-swm-lab-netplan.yaml.template`):**
   - Điền giá trị thật vào bản sao **ngoài repo** tại `swm-lab-private/host-network/01-swm-lab-netplan.yaml` (`<netplan-interface>`, `<lab-ip>/<prefix-len>`, `<gateway-ip>`, `<upstream-dns-1/2>`).
   - Áp dụng an toàn trên `VM_Lab` bằng `netplan try` (tự rollback sau `120s` nếu mất kết nối SSH):
     ```bash
     sudo install -m 600 /path/to/01-swm-lab-netplan.yaml /etc/netplan/01-swm-lab-netplan.yaml
     sudo netplan generate
     sudo netplan try --timeout 120
     ip -4 addr show <netplan-interface>
     # Kỳ vọng: hiển thị đúng <lab-ip>/<prefix-len> tĩnh (không còn DHCP)
     ```

2. **Xác minh đồng hồ hệ thống (`Etc/UTC`, bắt buộc cho đối soát `UTC ±5s`):**
   ```bash
   sudo timedatectl set-timezone Etc/UTC
   timedatectl status
   # Kỳ vọng: Time zone: Etc/UTC, System clock synchronized: yes
   date -u +%Y-%m-%dT%H:%M:%SZ
   ```
3. **Xác minh DNS nội bộ (`dnsmasq` trên `<lab-ip>:53`):**
   - Container `swm-lab-dns` bind `<lab-ip>:53` (`TCP/UDP`), phân giải `A <portal-domain> -> <lab-ip>` và chuyển tiếp truy vấn ngoài tới upstream DNS công cộng.
   - Kiểm tra từ máy test / host:
     ```bash
     nslookup <portal-domain> <lab-ip>
     # Kỳ vọng: trả về đúng địa chỉ <lab-ip>
     ```
4. **Dọn xung đột cổng `443` trước khi triển khai (`CP1-17`):**
   - Dừng/gỡ các container PoC cũ nếu còn chiếm cổng `443` trên `<lab-ip>` (ví dụ `ctin-nginx`, `ctin-fastapi-portal`, `ctin-postgres`) để tránh xung đột khi chạy `infra/docker-compose.yml`.
5. **Chuẩn bị tệp biến môi trường cục bộ (`infra/.env`, không commit):**
   - Sao chép bản `swm-lab-private/infra/.env` (đã đồng bộ đủ `50/50` biến chuẩn `SWM_*` và `TLS_CERT_PATH`/`TLS_KEY_PATH` về `portal.crt`/`portal.key` theo `infra/.env.example`; `GUEST_VLAN_ID=ap-nat` theo quyết định PO `2026-12-23`; khuyến nghị đặt `NGINX_BIND_ADDRESS=<lab-ip>` và `RADIUS_BIND_ADDRESS=<lab-ip>`) vào `infra/.env` trên `VM_Lab`.
   - Phân quyền tối thiểu:
     ```bash
     chmod 600 infra/.env
     ```
   - Kiểm tra không còn placeholder `<...>` (trừ mục ghi chú chưa sử dụng) trước khi khởi chạy stack ở `CP1-17`.

---

## 3. Sinh Local Lab Root CA & Cài đặt Tin cậy `3/3` OS (`A-LAB-04`)

1. **Sinh Root CA và chứng chỉ TLS cho `<portal-domain>` trên Lab VM:**
   ```bash
   # Kiểm tra trước (không tạo tệp)
   bash infra/scripts/gen_lab_ca.sh --domain <portal-domain> --dry-run

   # Sinh thật (chỉ chạy trên Lab VM; thư mục infra/nginx/certs/ đã được .gitignore chặn)
   bash infra/scripts/gen_lab_ca.sh --domain <portal-domain>
   ```
   Đầu ra chuẩn (khớp `infra/nginx/templates/portal.conf.template` và `TLS_CERT_PATH`/`TLS_KEY_PATH`):
   - Root CA cài trên thiết bị test: `infra/nginx/certs/lab-ca/swm-lab-root-ca.crt`
   - Server Cert (Nginx `ssl_certificate`, hiệu lực `<= 397` ngày cho iOS 13+ CNA): `infra/nginx/certs/portal.crt` → mount `/etc/nginx/certs/portal.crt`
   - Server Key (Nginx `ssl_certificate_key`, mode `0600`): `infra/nginx/certs/portal.key` → mount `/etc/nginx/certs/portal.key`

2. **Cài đặt `swm-lab-root-ca.crt` lên 3 thiết bị test:**
   - **iOS:** Cài hồ sơ `swm-lab-root-ca.crt` → vào `Settings > General > About > Certificate Trust Settings` → bật **Full Trust** cho `SWM-Lab-Root-CA`.
   - **Android:** Vào `Settings > Security > Encryption & credentials > Install a certificate > CA certificate` → chọn `swm-lab-root-ca.crt`.
   - **Windows:** Import `swm-lab-root-ca.crt` vào `Local Machine > Trusted Root Certification Authorities`.

3. **Kiểm tra tin cậy TLS sau khi stack `CP1-17` chạy:**
   - Trên cả 3 OS, mở `https://<portal-domain>/healthz` → kỳ vọng chứng chỉ hợp lệ (không cảnh báo TLS) và phản hồi HTTP `200`.

---

## 4. Cấu hình HPE Instant On AP22 trên Cloud Portal (`A-LAB-05` Lớp 1, `A-LAB-06`)

1. **IP quản trị AP22 (`<ap22-mgmt-ip>`):**
   - Hiện giữ `Automatic (DHCP)`; khuyến nghị đặt **DHCP Reservation** trên gateway cho MAC `A8:BA:25:XX:XX:XX` → `<ap22-mgmt-ip>` để quy tắc RADIUS/UFW không bị lệch sau reboot.
2. **RADIUS Profile (`SWM-Lab-FreeRADIUS`):**
   - Primary Server: `<lab-ip>`
   - Auth Port: `UDP 1812`
   - Accounting: **Bật** (`UDP 1813`)
   - `Require RADIUS Message-Authenticator`: **Checked** (bắt buộc tương thích với cấu hình `RADIUS_REQUIRE_MESSAGE_AUTHENTICATOR=yes` của FreeRADIUS)
   - Timeout: `5s`, Retry: `3`
   - NAS ID / NAS IP: `Use Device IP Address (default)`
   - Shared Secret (lưu ngoài repo): đồng bộ với `RADIUS_SHARED_SECRET` trong `swm-lab-private/infra/.env` (không ghi secret vào tài liệu).
3. **Guest Portal (`Networks > Guest Portal`):**
   - `Type`: `External`
   - `Portal URL`: `https://<portal-domain>/portal`
   - `Authentication Options`: `Guest Authentication (default)`
   - `RADIUS Profile`: `SWM-Lab-FreeRADIUS`
   - `Allowed Domains`: `<portal-domain>` *(lưu ý tại `CP1-17`: kiểm tra thực nghiệm xem AP22 có cần bổ sung `captive-2022.aio.cloudauth.net` cho bước `HTML_FORM_POST` pre-auth hay không)*
   - Social Networks: **Tắt toàn bộ**; **không** bật chế độ Fail-Open/Bypass.
4. **2 Guest SSID Lab (Active, `2.4/5 GHz`, `Wi-Fi Enhanced Open`, `Guest Portal = Checked`):**
   - `#CTIN-Lab-DemoBasic` & `#CTIN-Lab-DemoAdvanced`
   - `DNS Servers`: `Static` (`Primary: <lab-ip>`, `Secondary: để trống`)
   - `Access Control`: `Network Destinations` (Restricted LAN — chỉ mở đích `<lab-ip>`)
5. **Giới hạn Cloud Portal đã khảo sát (`A-LAB-06`):**
   - UI hiển thị múi giờ site `(GMT+07:00)` định dạng `AM/PM` không có giây; không có Syslog (dùng `Health > Events > Actions > Export` tham chiếu, lấy **FreeRADIUS + PostgreSQL UTC** làm nguồn đối soát chuẩn `UTC ±5s`).
   - Không có nút chọn Private Network Mode riêng trên UI.
   - Wizard không có tùy chọn Interim Accounting, `Session-Timeout` UI, Fail-Open/Bypass UI hay **RADIUS CoA / RFC 5176 / UDP 3799** (khớp khai báo `Tier 2 = UNSUPPORTED`).

---

## 5. Cô lập Mạng: Chế độ AP-NAT (CP1 Lab) & Firewall ACL Lớp 2 (`A-LAB-01` Deferred, `A-LAB-05` Lớp 2)

### 5.1. Quyết định sử dụng AP-NAT + Restricted cho CP1 Lab (`A-LAB-01` — PO duyệt `2026-12-23`)
- **Phạm vi CP1 Lab (1 AP):** Không yêu cầu trunk Tagged Guest VLAN `<guest-vlan-id>`. 2 SSID Lab giữ chế độ `Specific to This Network` (AP-NAT riêng trên AP22) kết hợp `Access Control = Network Destinations` (`Restricted → <lab-ip>`).
- **Rào chắn bắt buộc:** Khi chạy `TC-CP1-08` (`probe_guest_isolation.sh`), phải chứng minh client Guest **bị chặn 100%** tới LAN nội bộ, `<core-uplink>`, `<ap22-mgmt-ip>`, SSH `22`, PostgreSQL `5432`, RADIUS `1812/1813`; chỉ mở `TCP 443` và `DNS 53` tới `<lab-ip>`.
- **Lộ trình `Test Small Size` / Pilot:** Đánh giá và triển khai Tagged Guest VLAN `<guest-vlan-id>` + ACL Lớp 2 trên `<core-uplink>` trước khi chuyển sang `Test Small Size` (`Planning/09` §4).

### 5.2. Quy tắc UFW Lớp 2 trên `VM_Lab` (`<lab-ip>`) — Mẫu `infra/host-network/ufw-lab-rules.sh.template`
> Chạy tương tác bằng `sudo` trên `VM_Lab` (từ bản sao đã điền giá trị thật ngoài repo tại `swm-lab-private/host-network/ufw-lab-rules.sh`) **sau khi** đã xác nhận `<mgmt-subnet>` / `<mgmt-interface>` cho SSH và mở sẵn VirtualBox Console dự phòng.

```bash
# 1. Chính sách mặc định Fail-Closed
sudo ufw --force reset
sudo ufw default deny incoming
sudo ufw default allow outgoing
sudo ufw default deny routed

# 2. Giữ quyền quản trị SSH 22 CHỈ từ subnet quản trị (tuyệt đối chặn từ Guest VLAN)
sudo ufw allow in from <mgmt-subnet> to <lab-ip> port 22 proto tcp comment "SWM-MGMT-SSH"
# (Hoặc nếu có card quản trị riêng: sudo ufw allow in on <mgmt-interface> from <mgmt-subnet> to any port 22 proto tcp comment "SWM-MGMT-SSH")

# 3. Cổng Portal TLS 443 & DNS nội bộ 53 (TCP/UDP) trên <lab-ip>
sudo ufw allow in to <lab-ip> port 443 proto tcp comment "SWM-PORTAL-HTTPS"
sudo ufw allow in to <lab-ip> port 53 proto tcp comment "SWM-LAB-DNS-TCP"
sudo ufw allow in to <lab-ip> port 53 proto udp comment "SWM-LAB-DNS-UDP"

# 4. Cổng RADIUS 1812/1813 CHỈ cho phép từ <ap22-mgmt-ip>
sudo ufw allow in from <ap22-mgmt-ip> to <lab-ip> port 1812 proto udp comment "SWM-RADIUS-AUTH"
sudo ufw allow in from <ap22-mgmt-ip> to <lab-ip> port 1813 proto udp comment "SWM-RADIUS-ACCT"

# 5. Chặn tường minh PostgreSQL 5432 trên host (defense-in-depth; PG chỉ nằm trong mạng Docker swm_internal)
sudo ufw deny in to any port 5432 proto tcp comment "SWM-DENY-PG-HOST"

# 6. Bật UFW và xác minh
sudo ufw --force enable
sudo ufw status numbered
```

> **Lưu ý Fail-Closed khi cài Docker Engine (`CP1-17`):** Docker chèn rule DNAT/FORWARD trong chain `DOCKER` có thể vượt qua chain `INPUT` của UFW với các cổng publish (`443/tcp`, `1812/udp`, `1813/udp`). Khi cài Docker Engine, bắt buộc đặt `NGINX_BIND_ADDRESS=<lab-ip>`, `RADIUS_BIND_ADDRESS=<lab-ip>` trong `infra/.env` (ngoài repo) và bổ sung rule lọc `DOCKER-USER` trong `/etc/ufw/after.rules` để chỉ cho phép `UDP 1812/1813` từ `<ap22-mgmt-ip>` tới container FreeRADIUS (drop mọi nguồn khác). Sau khi áp dụng, xuất `sudo ufw status numbered`, `ip -4 addr show`, `timedatectl status` lưu vào Snapshot `S2` ngoài repo.

---

## 6. Bảng Trạng thái Thực thi `CP1-15` (Không suy diễn phần chưa làm)

| Hạng mục `CP1-15` | Trạng thái | Ghi chú / Hành động còn lại |
| :--- | :---: | :--- |
| Lab VM `NTP Etc/UTC` (`timedatectl`) | **Đã xác minh** *(2026-12-24)* | Đồng bộ giờ UTC trên `VM_Lab` và các container (`Etc/UTC`) |
| DNS nội bộ `dnsmasq` (`<portal-domain> → <lab-ip>`) | **Đã xác minh** *(2026-12-24)* | Container `swm-lab-dns` (`--interface=eth0`) bind `<lab-ip>:53`; đã kiểm thử `nslookup` nội bộ & ngoài OK |
| AP22 Cloud Portal Lớp 1 (External Portal, RADIUS Profile, 2 SSID, Restricted) | **Đã xác minh** *(2026-12-24)* | Đã cập nhật toàn bộ về `<lab-ip>`, tải lại kiểm chứng không còn nút `Update`, lưu Pre-Test Snapshot `S1` ngoài repo |
| Đồng bộ `swm-lab-private/infra/.env` theo biến `SWM_*` & `portal.crt/.key` | **Hoàn tất** | Khớp `50/50` khóa với `infra/.env.example` (`GUEST_VLAN_ID=ap-nat`; không đưa `.env` vào Git) |
| Mẫu cấu hình Netplan & UFW (`infra/host-network/*.template`) + Runbook `ap22-lab-setup-runbook.md` | **Hoàn tất** | 100% placeholder, vượt `check_redaction.py` (`0` cảnh báo) |
| Chạy `gen_lab_ca.sh` + cài Local Lab Root CA trên `iOS` / `Android` / `Windows` | **Hoàn tất (`3/3` OS)** | `2026-12-24`: CA mới cài & xác nhận trên `iOS` (Full Trust ON), `Android` (User CA), `Windows` (`LocalMachine\Root` + `CurrentUser\Root`, `curl` TLS OK); ảnh bằng chứng lưu ngoài repo |
| Áp Netplan IP tĩnh `<lab-ip>` + UFW ACL Lớp 2 + `DOCKER-USER` trên `VM_Lab` | **Hoàn tất (`2026-12-24`)** | UFW default deny, SSH `22` chỉ từ subnet quản trị, `UDP 1812/1813` khóa `DOCKER-USER` chỉ cho `<ap22-mgmt-ip>`; đã lưu Pre-Test `S2` ngoài repo |
| DHCP Reservation `<ap22-mgmt-ip>` (`A-LAB-05`) | **Hoàn tất (`2026-12-24`)** | Giữ nguyên `<ap22-mgmt-ip>` đã chốt; `A-LAB-01` (Tagged VLAN) vẫn `Deferred` sang trước `Test Small Size` (`2026-12-23`) |
