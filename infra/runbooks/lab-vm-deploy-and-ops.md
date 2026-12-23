# Runbook Triển khai & Vận hành `VM_Lab` + Xác minh `HTML_FORM_POST` (CP1-17)

| Thuộc tính | Giá trị |
| :--- | :--- |
| **Mã tài liệu** | `SWM-RUNBOOK-LAB-DEPLOY` |
| **Trạng thái** | `Draft — Chờ triển khai live trên VM_Lab & xác minh HTML_FORM_POST trên AP22 thật` |
| **Cập nhật** | `2026-12-23` |
| **Nguồn chuẩn** | [03-system-design-document.md](../../Planning/03-system-design-document.md) §2.3 · [04-hardware-abstraction-and-adapter-spec.md](../../Planning/04-hardware-abstraction-and-adapter-spec.md) §3.3 · [07-snapshot-rollback-and-recovery-strategy.md](../../Planning/07-snapshot-rollback-and-recovery-strategy.md) §2 · [docker-compose.yml](../docker-compose.yml) |

> **Quy tắc bảo mật:** Chỉ dùng placeholder (`<lab-ip>`, `<ap22-mgmt-ip>`, `<portal-domain>`). Tuyệt đối không ghi nội dung `.env`, shared secret RADIUS, private key, IP/MAC/VLAN thật vào Git.

---

## 1. Checklist Tiền điều kiện trước khi Dựng Stack trên `VM_Lab`

- [ ] Đã lưu **Snapshot S3 nền sạch** của `VM_Lab` tại Hypervisor và ghi `Snapshot Register` ngoài repo.
- [ ] Đã sao chép `swm-lab-private/infra/.env` (đủ `46/46` biến `SWM_*`, `GUEST_VLAN_ID=ap-nat`, không còn placeholder `<...>`) vào `infra/.env` trên `VM_Lab` với quyền `chmod 600 infra/.env`.
- [ ] Khuyến nghị đặt `NGINX_BIND_ADDRESS=<lab-ip>` và `RADIUS_BIND_ADDRESS=<lab-ip>` trong `infra/.env` (phối hợp lọc `DOCKER-USER` trước khi mở lưu lượng thật).
- [ ] Đã đặt chứng chỉ TLS hợp lệ (`portal.crt` và `portal.key` quyền `0600`) vào `infra/nginx/certs/` trên `VM_Lab` (ngoài Git).
- [ ] Đã xác minh đồng hồ `VM_Lab` là `Etc/UTC` (`timedatectl status`) và NTP đồng bộ (`System clock synchronized: yes`).
- [ ] **Bảo toàn DNS nội bộ:** Không dừng `swm-lab-dns` (`dnsmasq` tại `<lab-ip>:53`) nếu đang chạy chung trên `VM_Lab`.
- [ ] **Dọn xung đột cổng `443`:** Kiểm tra và chỉ `docker stop` (không `rm -v` xóa volume dữ liệu) các container PoC cũ đang chiếm cổng `443` (ví dụ `ctin-nginx`, `ctin-fastapi-portal`, `ctin-postgres`).

---

## 2. Triển khai `infra/docker-compose.yml` & Chạy Migration `m001`

```bash
# 1. Kiểm tra Docker image cache local trước khi build/pull
docker images
docker ps -a

# 2. Xác minh cấu hình Compose (không in secret ra log/báo cáo)
docker compose -f infra/docker-compose.yml config --quiet

# 3. Dựng stack (postgres:16, backend, nginx:1.27-alpine, freeradius)
docker compose -f infra/docker-compose.yml up -d --build
docker compose -f infra/docker-compose.yml ps

# 4. Chạy Alembic migration m001_cp1_foundation + seed CP1 giả lập
docker compose -f infra/docker-compose.yml exec -T backend alembic upgrade head
docker compose -f infra/docker-compose.yml exec -T backend alembic current

# 5. Xác minh 10 bảng CP1 và dữ liệu seed (kỳ vọng: 1 tenant, 1 location, 1 AP22, 1 default campaign, 1 revision)
docker compose -f infra/docker-compose.yml exec -T postgres \
    psql -U "${POSTGRES_USER}" -d "${POSTGRES_DB}" -c "\dt"
docker compose -f infra/docker-compose.yml exec -T postgres \
    psql -U "${POSTGRES_USER}" -d "${POSTGRES_DB}" -c \
    "SELECT 'tenants' AS tbl, count(*) FROM tenants
     UNION ALL SELECT 'locations', count(*) FROM locations
     UNION ALL SELECT 'access_points', count(*) FROM access_points
     UNION ALL SELECT 'campaigns', count(*) FROM campaigns
     UNION ALL SELECT 'campaign_revisions', count(*) FROM campaign_revisions;"
```

---

## 3. Kiểm chứng Runtime (`verify_portal_url.sh`, `NTP`, `UDP 1812/1813`)

```bash
# 1. Kiểm tra NTP Etc/UTC trên host và trong container
timedatectl status
docker compose -f infra/docker-compose.yml exec -T backend date -u +%Y-%m-%dT%H:%M:%SZ
docker compose -f infra/docker-compose.yml exec -T postgres date -u +%Y-%m-%dT%H:%M:%SZ

# 2. Kiểm tra cổng lắng nghe (TCP 443, UDP 1812/1813) — không lộ TCP 5432 ra host
ss -tlnp | grep -E ':443|:5432' || true
ss -ulnp | grep -E ':1812|:1813' || true

# 3. Kiểm tra Edge Nginx, TLS, CSP, /healthz, /readyz, /internal/ (403)
bash infra/scripts/verify_portal_url.sh \
    --url "https://<portal-domain>" \
    --cacert infra/nginx/certs/lab-ca/swm-lab-root-ca.crt \
    --resolve "<portal-domain>:443:<lab-ip>"
```

---

## 4. Xác minh Thực nghiệm `HTML_FORM_POST` với AP22 thật (`03 §2.3`, `04 §3.3`)

> **Bắt buộc hoàn tất khi có AP22 thật tại CTIN trước khi chạy Nhóm 7.**

- [ ] Ghi lại chính xác danh sách **8 tham số redirect** từ AP22 (`cmd`, `mac`, `network`, `ip`, `apmac`, `site`, `post`, `url`) — che MAC/IP/site trước khi ghi tài liệu.
- [ ] Xác minh host `post` thực tế có khớp `captive-2022.aio.cloudauth.net` và path `/cgi-bin/login` hay không.
- [ ] Kiểm tra xem **Allowed Domains** trên HPE Cloud Portal có cần bổ sung `captive-2022.aio.cloudauth.net` cho bước `HTML_FORM_POST` pre-auth hay không.
- [ ] Ghi nhận tên trường form thực tế & định dạng credential một lần (giả định hiện tại trong `hpe_instant_on.py`: `cmd=authenticate`, `user=<attempt_ref>`, `password=<attempt_ref>`).
- [ ] Kiểm tra gói RADIUS `Access-Request` (`UDP 1812`) nhận từ Cloud Auth / AP22: `User-Name`, `NAS-IP-Address`, `Called-Station-Id`, `Message-Authenticator`, phản hồi `Access-Accept` kèm `Session-Timeout = 900`, và `Accounting Start/Interim-Update/Stop` (`UDP 1813`).
- **Quy tắc xử lý nếu khác giả định:** Cập nhật ngay `backend/src/swm/adapters/hpe_instant_on.py`, chạy lại toàn bộ `CP1-16` (`pytest`, `ruff`, `mypy`, `check_zero_vendor_branching.py = 0`) và `docker compose up -d --build backend` **trước khi** chuyển sang Nhóm 7.

---

## 5. Chụp Pre-Test Snapshot `S1..S4` Ngoài Repo (`07 §2`)

Thực hiện đủ mẫu tại [snapshot-s1-s4-templates.md](./snapshot-s1-s4-templates.md):
1. **`S1` (`ap22`):** Ảnh chụp cấu hình Cloud Portal (đã khóa để bắt đầu Nhóm 7).
2. **`S2` (`net`):** Xuất `sudo ufw status numbered`, `sudo iptables-save`, `ip -br addr`.
3. **`S3` (`vm`):** Lưu `timedatectl`, `git rev-parse HEAD`, `docker compose images`, và Hypervisor Snapshot.
4. **`S4` (`db`):** `pg_dump -Fc` + `sha256sum` + **thử `pg_restore` vào DB tạm `swm_restore_verify`** (kiểm `\dt` rồi `dropdb swm_restore_verify`).
5. Ghi đầy đủ `SHA-256`, `git commit`, `alembic current`, `restore=Y` vào `Snapshot Register` ngoài repo.

---

## 6. Trạng thái Hiện tại
- [x] Soạn nháp runbook triển khai & vận hành `VM_Lab` (placeholder 100%).
- [ ] Dựng `infra/docker-compose.yml` live trên `VM_Lab` (chờ kết nối SSH/thao tác trên `VM_Lab`).
- [ ] Xác minh thực nghiệm `HTML_FORM_POST` trên AP22 thật tại CTIN.
- [ ] Chụp & kiểm chứng Pre-Test Snapshot `S1..S4`.
