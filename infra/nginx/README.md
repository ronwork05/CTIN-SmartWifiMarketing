# Edge Nginx Configuration (`infra/nginx/`)

Thư mục cấu hình Edge & Captive Entry (`TCP 443`, TLS Termination, Rate Limiting, `503` Fail-Closed) theo [02-system-architecture.md](../../Planning/02-system-architecture.md) §1, §5 và [03-system-design-document.md](../../Planning/03-system-design-document.md) §6.

## 1. Cấu trúc tệp

- `nginx.conf` — Cấu hình toàn cục, **JSON UTC access log không PII/query string** (`$uri`, `$request_id`, không ghi `$args`/`$request_uri`/`$remote_addr`), rate-limit & connection limit theo IP.
- `snippets/security-headers.conf` — CSP chặt (`script-src 'self'`, `style-src 'self'`, `form-action 'self'`; `/portal/decision` dùng CSP `form-action` động từ backend theo allowlist), `X-Frame-Options: DENY`, `Referrer-Policy: no-referrer`, `X-Request-ID`.
- `snippets/proxy-params.conf` — Header proxy (`X-Request-ID`, `X-Forwarded-For`, `X-Forwarded-Proto`), timeout ngắn và `proxy_next_upstream off` để Fail-Closed tất định.
- `templates/portal.conf.template` — Virtual host TLS `443` dùng biến `${PORTAL_DOMAIN}` (tương ứng placeholder `<portal-domain>` lắng nghe trên `<lab-ip>`), chặn SNI lạ (`ssl_reject_handshake on`), map `500/502/503/504` sang trang tĩnh `503` Fail-Closed, chặn `/internal/` (`403`) và default deny (`404`).
- `html/503-fail-closed.html` — Trang tĩnh `503` siêu nhẹ, không inline script/style, tuân thủ CSP `style-src 'self'`.
- `certs/README.md` — Quy ước mount chứng chỉ TLS ngoài Git.

## 2. Lưu ý biến môi trường & kiểm tra trên Lab VM

- Biến `PORTAL_DOMAIN` (giá trị thật của `<portal-domain>`) và múi giờ `TZ=Etc/UTC` được nạp từ `.env` ngoài repo khi chạy container `nginx` (`nginx:1.27-alpine` tự render `templates/*.template` vào `/etc/nginx/conf.d/`).
- Port lắng nghe trên host Lab VM chỉ gắn `TCP 443` trên `<lab-ip>` (không mở port `80` tránh bypass TLS/CNA).
- Lệnh kiểm tra cú pháp Nginx trực tiếp trên Lab VM (sau khi có cert giả lập hoặc cert Lab và đã render `PORTAL_DOMAIN`):

```bash
docker compose -f infra/docker-compose.yml run --rm --no-deps \
  -e PORTAL_DOMAIN=portal.lab.example \
  nginx sh -c 'envsubst "\$PORTAL_DOMAIN" < /etc/nginx/templates/portal.conf.template > /etc/nginx/conf.d/portal.conf && nginx -t'
```
