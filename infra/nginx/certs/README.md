# Thư mục Chứng chỉ TLS cho Edge Nginx (`infra/nginx/certs/`)

Thư mục này là điểm mount `/etc/nginx/certs` cho container Nginx trên Lab VM:

- `lab-ca/swm-lab-root-ca.crt` — Chứng chỉ Local Lab Root CA để cài lên 3 thiết bị test (`iOS`, `Android`, `Windows`).
- `lab-ca/swm-lab-root-ca.key` — Khóa bí mật Root CA (chỉ lưu trên máy/VM tạo cert, quyền `0600`).
- `portal.crt` — Chứng chỉ TLS cho `<portal-domain>` (có `SAN=DNS:<portal-domain>`).
- `portal.key` — Khóa bí mật TLS server (`0600`).

> **Cảnh báo bảo mật:** Các đuôi `*.crt`, `*.key`, `*.pem` và thư mục `infra/nginx/certs/lab-ca/` đã được chặn bởi `.gitignore`. **Tuyệt đối không** commit private key hoặc chứng chỉ thật vào kho Git.
