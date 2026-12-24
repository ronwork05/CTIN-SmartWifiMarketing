# FreeRADIUS 3.x (`infra/freeradius/`) — CP1-06

Cấu hình `FreeRADIUS 3.x` + `rlm_sql` (PostgreSQL) + `rlm_rest` theo chế độ **Fail-Closed** ([04-hardware-abstraction-and-adapter-spec.md](../../Planning/04-hardware-abstraction-and-adapter-spec.md) §3.5, [02-system-architecture.md](../../Planning/02-system-architecture.md) §2, `TC-CP1-07`, `TC-CP1-09`).

## 1. Cấu trúc tệp

- `Dockerfile` — Image `debian:bookworm-slim` (`TZ=Etc/UTC`), cài `freeradius`, `freeradius-postgresql`, `freeradius-rest`, `freeradius-utils`; tắt các module xác thực dự phòng (`eap`, `files`, `unix`, `mschap`, `chap`, ...); chạy `entrypoint.sh --check-only` (`freeradius -XC`) ngay trong quá trình build và xóa toàn bộ file render tạm.
- `clients.conf.template` — Chỉ khai báo client `<ap22-mgmt-ip>` dùng placeholder `<replace-with-strong-radius-shared-secret>`, không có wildcard `0.0.0.0/0` (kiểm tra trong `entrypoint.sh`: cấm `*`, `0.0.0.0/0`, `::/0`, `/0`) và mặc định `RADIUS_REQUIRE_MESSAGE_AUTHENTICATOR=yes` (đồng bộ `A-LAB-05` và phòng chống Blast-RADIUS).
- `mods-available/sql.template` — Cấu hình `rlm_sql_postgresql`, `pool.start = 0` để server khởi động sạch và Fail-Closed (`Access-Reject`) khi PostgreSQL ngừng hoạt động (`TC-CP1-09`).
- `mods-config/sql/main/postgresql/queries.conf.template` —
  - `authorize_check_query`: chỉ cấp `Access-Accept` khi `portal_attempts.status = 'GRANT_INITIATED'` trong cửa sổ `SWM_GRANT_WINDOW_SECONDS` (mặc định `120` giây) và `network_sessions.lifecycle_state = 'PENDING'`, đối chiếu `User-Name` chuẩn UUID theo index PK (`pk_portal_attempts`) và kiểm tra token một lần qua `Password-With-Header` (`{sha256}` + `token_hash`).
  - `authorize_reply_query`: trả `Session-Timeout = 900` (hoặc override từ `campaign_revisions.policy_config->>'session_timeout_s'`) và `Idle-Timeout` nếu cấu hình.
  - `post-auth`: luôn ghi `pass = '[REDACTED]'` vào `radpostauth`, không lưu mật khẩu/credential thô.
  - `accounting`: ghi `Start` / `Interim-Update` / `Stop` vào `radacct` theo `acctsessionid` / `acctuniqueid` với timestamp UTC (`TIMESTAMPTZ`) phục vụ đối soát `UTC ±5s` (`TC-CP1-07`, `TC-CP1-12a`); `callingstationid`/`calledstationid` lưu dạng SHA-256 hex không thuận nghịch (`INV-4`) phục vụ đối soát RADIUS (phân biệt với `portal_attempts.client_mac_hash` dùng `HMAC-SHA256(tenant_salt, mac)` — khi đối soát liên kết qua `Acct-Session-Id` / `User-Name = attempt_id` / `correlation_key`).
- `mods-available/rest.template` — Gửi Accounting JSON tới nội bộ Docker backend (`/internal/aaa/accounting`) kèm header `X-Internal-AAA-Token`.
- `sites-available/default.template` — Bắt buộc `sql { fail = reject; invalid = reject; notfound = reject; noop = reject }` + kiểm tra `Password-With-Header` và `Auth-Type PAP`.
- `sites-available/status.template` — Loopback `Status-Server` (`127.0.0.1:18121`) dùng secret sinh ngẫu nhiên mỗi lần khởi động container cho `healthcheck.sh`.
- `entrypoint.sh` — Kiểm tra Fail-Closed các biến môi trường bắt buộc (từ chối placeholder/rỗng/ký tự injection `\n`, `\r`, `"`, `\`, `$`, `%`), kiểm tra `RADIUS_CLIENT_IP` cấm wildcard (`*`, `0.0.0.0`, `0.0.0.0/0`, `::/0`, `/0`), render template bằng thay thế chuỗi nguyên văn an toàn, và chạy `freeradius -C` ở runtime (chỉ nhánh `--check-only` dùng giá trị giả định chạy `freeradius -XC`, tránh rò rỉ secret ra stdout khi vận hành).
- `sql/001_freeradius_tables.sql` & `sql/002_freeradius_role.sh` — Khởi tạo bảng `radacct`, `radpostauth` (`TIMESTAMPTZ`) và thiết lập phân quyền tối thiểu (least-privilege) trên `postgres:16`: tạo role `NOLOGIN` `swm_radius_reader` chỉ được cấp `SELECT` trên 3 bảng cần cho AAA (`portal_attempts`, `network_sessions`, `campaign_revisions` — **không** cấp `SELECT ON ALL TABLES` hay `ALTER DEFAULT PRIVILEGES` để bảo vệ các bảng PII/auth ở CP2/CP3), gán cho `RADIUS_DB_USER`, và chỉ cấp quyền `SELECT, INSERT, UPDATE` trên `radacct` cùng `SELECT, INSERT` trên `radpostauth`.

## 2. Lệnh kiểm tra trên Lab VM (Ubuntu + Docker Engine)

```bash
# 1. Kiểm tra tính hợp lệ của Docker Compose (từ thư mục root repo)
docker compose -f infra/docker-compose.yml config >/dev/null && echo "compose config OK"

# 2. Build image FreeRADIUS (tự động chạy freeradius -XC trong Dockerfile)
docker compose -f infra/docker-compose.yml build freeradius

# 3. Kiểm tra lại cú pháp freeradius -XC và múi giờ TZ=Etc/UTC trong container
docker compose -f infra/docker-compose.yml run --rm --no-deps --entrypoint /usr/local/bin/entrypoint.sh freeradius --check-only
docker compose -f infra/docker-compose.yml run --rm --no-deps --entrypoint date freeradius +%Z
```
