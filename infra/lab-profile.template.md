# Mẫu Hồ sơ Cấu hình Hạ tầng Lab Thật — CTIN SWM (Lưu NGOÀI Repo)

> **CẢNH BÁO BẢO MẬT:** File này trong Git là **TEMPLATE CHỈ CHỨA PLACEHOLDER**. Khi điền thông số thật (IP tĩnh, VLAN ID, Domain nội bộ, MAC/Serial AP22, shared secret, quy tắc firewall cụ thể), **BẮT BUỘC lưu bản đã điền ở kho bảo mật NGOÀI repo** (ví dụ thư mục cá nhân có phân quyền chặt/mã hóa trên máy quản trị hoặc vault nội bộ) và chỉ điền `infra/.env` cục bộ trên Lab VM (đã được `.gitignore` chặn).

---

## 1. Hướng dẫn Lưu trữ & Kiểm tra An toàn

1. Sao chép file mẫu này ra ngoài thư mục Git repo (ví dụ: `~/swm-lab-private/lab-profile-cp1.md`).
2. Sao chép `infra/.env.example` thành `infra/.env` trên Lab VM và thay toàn bộ placeholder `<...>` bằng giá trị thật vừa chốt.
3. Không lưu file `.env`, chứng chỉ `.key`/`.pem` hoặc ảnh chụp Cloud Portal chưa che vào thư mục repo.
4. Trước mọi `git commit`, luôn kiểm tra `git status` để chắc chắn chỉ có template/placeholder được theo dõi.

---

## 2. Bảng Chốt 6 Quyết định `A-LAB-01..06` (CP1-01)

| ID | Hạng mục | Giá trị thật (Điền ở bản NGOÀI repo) | Tham chiếu `.env` | Người chốt | Ngày chốt |
| :--- | :--- | :--- | :--- | :---: | :---: |
| **A-LAB-01** | `<guest-vlan-id>` (CP1 Lab dùng `ap-nat` + `Restricted`; Tagged VLAN dời sang trước `Test Small Size`) | `ap-nat` (hoặc `<guest-vlan-id>` khi lên Small Size) | `GUEST_VLAN_ID` | PO | `YYYY-MM-DD` |
| **A-LAB-02** | `<lab-ip>` (IP tĩnh Lab VM Bridged, tách Guest VLAN) | `<lab-ip>` / subnet / gateway | `LAB_VM_IP` | PO | `YYYY-MM-DD` |
| **A-LAB-03** | `<portal-domain>` (DNS nội bộ `A` → `<lab-ip>`) | `<portal-domain>` + máy chủ DNS phục vụ Guest | `PORTAL_DOMAIN`, `PORTAL_BASE_URL` | PO | `YYYY-MM-DD` |
| **A-LAB-04** | TLS (`Local Lab Root CA` vs `Let's Encrypt DNS-01`) | `<local-lab-ca|letsencrypt-dns01>` + ghi chú hành vi CNA 3 OS | `TLS_MODE`, `TLS_CERT_PATH`, `TLS_KEY_PATH` | PO | `YYYY-MM-DD` |
| **A-LAB-05** | Firewall ACL 2 lớp + `UDP 1812/1813` (`<ap22-mgmt-ip>` ↔ `<lab-ip>`) | Chi tiết rule Lớp 1 (AP22) & Lớp 2 (Switch/Firewall/UFW), chặn `<core-uplink>`, LAN, SSH `22`, PG `5432` | `AP22_MGMT_IP`, `RADIUS_CLIENT_IP`, `RADIUS_AUTH_PORT`, `RADIUS_ACCT_PORT` | PO + Cố vấn Network | `YYYY-MM-DD` |
| **A-LAB-06** | Hành vi & Log Cloud Portal | Định dạng/múi giờ log Cloud Portal; trạng thái Private Network Mode; xác nhận CoA/Disconnect (`UNKNOWN` → xác minh thực nghiệm) | — (ghi chú vận hành) | PO + Cố vấn Network | `YYYY-MM-DD` |

---

## 3. Inventory Thiết bị Lab Thật (Điền ở bản NGOÀI repo — tham chiếu `Planning/06` §1)

| Thành phần | Thông số cần ghi (ngoài repo) | Giá trị mẫu / Placeholder |
| :--- | :--- | :--- |
| **AP22** | Model `APIN0505` / SKU `R4W02A`, Firmware `3.4.2.0`, `S/N`, `Eth MAC`, IP quản trị, SSID `#CTIN-Lab-DemoBasic` & `#CTIN-Lab-DemoAdvanced` | `S/N: <redacted>`, `MAC: A8:BA:25:XX:XX:XX`, `<ap22-mgmt-ip>` |
| **Lab VM** | OS Ubuntu LTS, Hypervisor, vCPU/RAM, IP tĩnh, NTP `Etc/UTC` (`timedatectl`) | `<lab-ip>` |
| **Thiết bị iOS** | Model, iOS version, trạng thái Private Wi-Fi Address (bật/tắt), cài Local CA (`Y/N`) | `<ios-device-profile>` |
| **Thiết bị Android** | Model, Android version, trạng thái Randomized MAC (bật/tắt), cài Local CA (`Y/N`) | `<android-device-profile>` |
| **Thiết bị Windows** | Model/OS build, trạng thái Random Hardware Addresses (bật/tắt), cài Local CA (`Y/N`) | `<windows-device-profile>` |

---

## 4. Checklist Redaction 7 Bước trước khi đưa Bằng chứng vào Tài liệu/Repo (`Planning/06` §5.2)

- [ ] Che 3 byte cuối MAC thiết bị/AP (`A8:BA:25:XX:XX:XX`) hoặc thay bằng hash.
- [ ] Thay mọi IP nội bộ/quản trị bằng placeholder (`<lab-ip>`, `<ap22-mgmt-ip>`, `<core-uplink>`).
- [ ] Che Serial, tài khoản quản trị, hostname nội bộ.
- [ ] Chỉ dùng dữ liệu giả lập cho SĐT/Email/Tên; mask nếu có (`09***123`).
- [ ] Xóa hoàn toàn token, password, shared secret RADIUS, cookie khỏi log/payload.
- [ ] Che tên tổ chức/site nhạy cảm trên ảnh chụp HPE Cloud Portal / Dashboard.
- [ ] Chạy rà soát tìm chuỗi nhạy cảm trước khi lưu bằng chứng hoặc commit.
