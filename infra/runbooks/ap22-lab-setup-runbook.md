# Runbook Thiết lập Hạ tầng Lab Thật — HPE Instant On AP22 (CP1-15)

| Thuộc tính | Giá trị |
| :--- | :--- |
| **Mã tài liệu** | `SWM-RUNBOOK-AP22-LAB` |
| **Trạng thái** | `Active — Placeholder Only (CP1-15 In Progress)` |
| **Cập nhật** | `2026-12-22` |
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
| **Lab VM** | Ubuntu (Docker Engine + Compose), Bridged NIC `<lab-ip>`, `NTP Etc/UTC`, DNS nội bộ `swm-lab-dns` (`dnsmasq` tại `<lab-ip>:53`) | Đã xác minh `NTP Etc/UTC` & `dnsmasq` |
| **2 SSID Lab** | `CTIN-Lab-DemoBasic`, `CTIN-Lab-DemoAdvanced` (`2.4/5 GHz`, `Wi-Fi Enhanced Open`, `Guest Portal = Checked`) | Dùng `AP-NAT + Restricted` cho CP1 Lab (PO duyệt `2026-12-23`; Tagged VLAN dời sang trước `Test Small Size`) |
| **Thiết bị iOS** | `<ios-device-profile>` (ghi `model`, `iOS version`, trạng thái Private Wi-Fi Address) | Chờ cài Local Lab Root CA (`A-LAB-04`) |
| **Thiết bị Android** | `<android-device-profile>` (ghi `model`, `Android version`, trạng thái Randomized MAC) | Chờ cài Local Lab Root CA (`A-LAB-04`) |
| **Thiết bị Windows** | `<windows-device-profile>` (ghi `OS build`, trạng thái Random Hardware Addresses) | Chờ cài Local Lab Root CA (`A-LAB-04`) |

---

## 2. Chuẩn bị Lab VM (`A-LAB-02`, `A-LAB-03`)

1. **Xác minh đồng hồ hệ thống (`Etc/UTC`, bắt buộc cho đối soát `UTC ±5s`):**
   ```bash
   timedatectl status
   # Kỳ vọng: Time zone: Etc/UTC, System clock synchronized: yes
   date -u +%Y-%m-%dT%H:%M:%SZ
   ```
2. **Xác minh DNS nội bộ (`dnsmasq` trên `<lab-ip>:53`):**
   - Container `swm-lab-dns` bind `<lab-ip>:53` (`TCP/UDP`), phân giải `A <portal-domain> -> <lab-ip>` và chuyển tiếp truy vấn ngoài tới upstream DNS công cộng.
   - Kiểm tra từ máy test / host:
     ```bash
     nslookup <portal-domain> <lab-ip>
     # Kỳ vọng: trả về đúng địa chỉ <lab-ip>
     ```
3. **Dọn xung đột cổng `443` trước khi triển khai (`CP1-17`):**
   - Dừng/gỡ các container PoC cũ nếu còn chiếm cổng `443` trên `<lab-ip>` (ví dụ `ctin-nginx`, `ctin-fastapi-portal`, `ctin-postgres`) để tránh xung đột khi chạy `infra/docker-compose.yml`.
4. **Chuẩn bị tệp biến môi trường cục bộ (`infra/.env`, không commit):**
   - Sao chép bản `swm-lab-private/infra/.env` (đã đồng bộ đủ `46/46` biến chuẩn `SWM_*` và `TLS_CERT_PATH`/`TLS_KEY_PATH` về `portal.crt`/`portal.key` theo `infra/.env.example`; `GUEST_VLAN_ID=ap-nat` theo quyết định PO `2026-12-23`) vào `infra/.env` trên Lab VM.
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
   - `CTIN-Lab-DemoBasic` & `CTIN-Lab-DemoAdvanced`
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

### 5.2. Quy tắc UFW Lớp 2 trên Lab VM (`<lab-ip>`)
> Chạy tương tác bằng `sudo` trên Lab VM sau khi xác nhận giao diện quản trị SSH (NAT/mgmt) không bị chặn.

```bash
# Mặc định chặn mọi kết nối đến (Fail-Closed)
sudo ufw default deny incoming
sudo ufw default allow outgoing

# Chỉ mở SSH 22 trên giao diện quản trị/NAT (tuyệt đối không mở từ Guest VLAN)
sudo ufw allow in on <mgmt-interface> to any port 22 proto tcp

# Cổng Portal TLS 443 & DNS nội bộ 53 (TCP/UDP) trên <lab-ip>
sudo ufw allow in to <lab-ip> port 443 proto tcp
sudo ufw allow in to <lab-ip> port 53 proto tcp
sudo ufw allow in to <lab-ip> port 53 proto udp

# Cổng RADIUS 1812/1813 CHỈ cho phép từ <ap22-mgmt-ip>
sudo ufw allow in from <ap22-mgmt-ip> to <lab-ip> port 1812 proto udp
sudo ufw allow in from <ap22-mgmt-ip> to <lab-ip> port 1813 proto udp

# Xác nhận KHÔNG publish PostgreSQL 5432 ra host (chỉ mạng Docker swm_internal)
sudo ufw enable
sudo ufw status numbered
```

---

## 6. Bảng Trạng thái Thực thi `CP1-15` (Không suy diễn phần chưa làm)

| Hạng mục `CP1-15` | Trạng thái | Ghi chú / Hành động còn lại |
| :--- | :---: | :--- |
| Lab VM `NTP Etc/UTC` (`timedatectl`) | **Đã xác minh** *(hồ sơ ngoài repo)* | Đồng bộ giờ UTC trên Lab VM |
| DNS nội bộ `dnsmasq` (`<portal-domain> → <lab-ip>`) | **Đã xác minh** *(hồ sơ ngoài repo)* | Đã kiểm thử `nslookup` và gán Primary DNS trên 2 SSID |
| AP22 Cloud Portal Lớp 1 (External Portal, RADIUS Profile, 2 SSID, Restricted) | **Đã xác minh** *(hồ sơ ngoài repo)* | Tắt Social Networks, bật `Message-Authenticator`, không Fail-Open |
| Đồng bộ `swm-lab-private/infra/.env` theo biến `SWM_*` & `portal.crt/.key` | **Hoàn tất** | Khớp `46/46` khóa với `infra/.env.example` (`GUEST_VLAN_ID=ap-nat`; không đưa `.env` vào Git) |
| Runbook `infra/runbooks/ap22-lab-setup-runbook.md` | **Hoàn tất** | 100% placeholder, vượt `check_redaction.py` (`0` cảnh báo) |
| Chạy `gen_lab_ca.sh` + cài Local Lab Root CA trên `iOS` / `Android` / `Windows` | **Chờ Windows (2/3 OS đã cài)** | `iOS` Full Trust & `Android` User CA đã có ảnh trong `cer/` (ngoài repo); còn cài trên **Windows** |
| Dừng container PoC cũ cổng `443` + áp UFW ACL Lớp 2 trên Lab VM | **Chờ thao tác vật lý** | Chặn Guest → SSH/PG/RADIUS/LAN; lưu `ufw status` vào Snapshot `S2` |
| DHCP Reservation `<ap22-mgmt-ip>` (`A-LAB-05`) | **Chờ PO / Network** | `A-LAB-01` (Tagged VLAN) đã được PO duyệt `Deferred` sang trước `Test Small Size` (`2026-12-23`) |
