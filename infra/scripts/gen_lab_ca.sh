#!/usr/bin/env bash
set -euo pipefail
umask 077

# Generate a Local Lab Root CA and TLS server certificate for <portal-domain>.
# Security rules (Planning/README.md §4.2, 06 §5.2):
# - Never commit generated private keys (.key) or certificates (.crt/.pem).
# - Default domain is the literal placeholder <portal-domain>; real execution
#   requires an explicit non-placeholder domain (--domain).

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/../.." && pwd)"

DOMAIN="<portal-domain>"
OUT_DIR="${REPO_ROOT}/infra/nginx/certs"
CA_DAYS="825"
LEAF_DAYS="365"
DRY_RUN="false"
FORCE="false"

usage() {
    cat <<'EOF'
Usage: gen_lab_ca.sh [OPTIONS]

Generate Local Lab Root CA + TLS server certificate for SWM Captive Portal.

Options:
  --domain <host>      Portal FQDN (placeholder <portal-domain> allowed only with --dry-run)
  --out-dir <path>     Output directory (default: <repo-root>/infra/nginx/certs)
  --ca-days <days>     Root CA validity in days (default: 825)
  --leaf-days <days>   Leaf server cert validity in days (default: 365, max: 397 for iOS CNA)
  --dry-run            Validate arguments and print plan without creating files
  --force              Allow overwriting existing Root CA / server keypair
  -h, --help           Show this help message
EOF
}

while [[ $# -gt 0 ]]; do
    case "$1" in
        --domain)
            [[ $# -ge 2 ]] || { echo "ERROR: --domain requires a value" >&2; exit 1; }
            DOMAIN="$2"
            shift 2
            ;;
        --out-dir)
            [[ $# -ge 2 ]] || { echo "ERROR: --out-dir requires a value" >&2; exit 1; }
            OUT_DIR="$2"
            shift 2
            ;;
        --ca-days)
            [[ $# -ge 2 ]] || { echo "ERROR: --ca-days requires a value" >&2; exit 1; }
            CA_DAYS="$2"
            shift 2
            ;;
        --leaf-days)
            [[ $# -ge 2 ]] || { echo "ERROR: --leaf-days requires a value" >&2; exit 1; }
            LEAF_DAYS="$2"
            shift 2
            ;;
        --dry-run)
            DRY_RUN="true"
            shift
            ;;
        --force)
            FORCE="true"
            shift
            ;;
        -h|--help)
            usage
            exit 0
            ;;
        *)
            echo "ERROR: Unknown option: $1" >&2
            usage >&2
            exit 1
            ;;
    esac
done

# Validate integer lifetimes
if ! [[ "${CA_DAYS}" =~ ^[0-9]+$ ]] || [[ "${CA_DAYS}" -lt 1 ]]; then
    echo "ERROR: --ca-days must be a positive integer" >&2
    exit 1
fi
if ! [[ "${LEAF_DAYS}" =~ ^[0-9]+$ ]] || [[ "${LEAF_DAYS}" -lt 1 ]] || [[ "${LEAF_DAYS}" -gt 397 ]]; then
    echo "ERROR: --leaf-days must be between 1 and 397 (Apple iOS 13+ TLS requirement)" >&2
    exit 1
fi

# Validate domain
if [[ "${DOMAIN}" == "<portal-domain>" || -z "${DOMAIN}" ]]; then
    if [[ "${DRY_RUN}" != "true" ]]; then
        echo "ERROR: Replace placeholder <portal-domain> via --domain <fqdn> before generating real certs." >&2
        exit 1
    fi
else
    if [[ "${DOMAIN}" == *"://"* || "${DOMAIN}" == *"/"* || "${DOMAIN}" == *" "* ]]; then
        echo "ERROR: --domain must be a bare hostname/FQDN without scheme, path, or spaces." >&2
        exit 1
    fi
    if ! [[ "${DOMAIN}" =~ ^[A-Za-z0-9]([A-Za-z0-9-]{0,61}[A-Za-z0-9])?(\.[A-Za-z0-9]([A-Za-z0-9-]{0,61}[A-Za-z0-9])?)+$ ]]; then
        echo "ERROR: --domain '${DOMAIN}' is not a valid FQDN (example: portal.lab.example)." >&2
        exit 1
    fi
fi

if ! command -v openssl >/dev/null 2>&1; then
    echo "ERROR: openssl is required but not installed in PATH." >&2
    exit 1
fi

CA_DIR="${OUT_DIR}/lab-ca"
CA_KEY="${CA_DIR}/swm-lab-root-ca.key"
CA_CRT="${CA_DIR}/swm-lab-root-ca.crt"
LEAF_KEY="${OUT_DIR}/portal.key"
LEAF_CRT="${OUT_DIR}/portal.crt"
FULLCHAIN_CRT="${OUT_DIR}/portal-fullchain.crt"

if [[ "${DRY_RUN}" == "true" ]]; then
    cat <<EOF
[DRY-RUN] SWM Local Lab CA & TLS Certificate Plan
  OpenSSL       : $(openssl version)
  Domain (SAN)  : DNS:${DOMAIN}
  Output Dir    : ${OUT_DIR}
  Root CA Key   : ${CA_KEY} (RSA 4096, mode 0600)
  Root CA Cert  : ${CA_CRT} (X509v3 CA:TRUE, pathlen:0, ${CA_DAYS} days)
  Server Key    : ${LEAF_KEY} (RSA 2048, mode 0600)
  Server Cert   : ${LEAF_CRT} (X509v3 CA:FALSE, EKU: serverAuth, SAN=DNS:${DOMAIN}, ${LEAF_DAYS} days)
  Fullchain     : ${FULLCHAIN_CRT}
  Overwrite CA  : ${FORCE}
  Result        : No files created (dry-run mode).
EOF
    exit 0
fi

if [[ -e "${CA_KEY}" || -e "${CA_CRT}" ]] && [[ "${FORCE}" != "true" ]]; then
    echo "ERROR: Root CA already exists in ${CA_DIR}. Re-run with --force only if you intend to rotate the CA on all 3 test OS devices." >&2
    exit 1
fi

if [[ -e "${LEAF_KEY}" || -e "${LEAF_CRT}" ]] && [[ "${FORCE}" != "true" ]]; then
    echo "ERROR: Server cert/key already exists in ${OUT_DIR}. Pass --force to overwrite." >&2
    exit 1
fi

mkdir -p "${CA_DIR}"
chmod 700 "${CA_DIR}"

TMP_DIR="$(mktemp -d)"
cleanup() {
    rm -rf "${TMP_DIR}"
}
trap cleanup EXIT

CA_CONF="${TMP_DIR}/ca.cnf"
LEAF_CSR="${TMP_DIR}/portal.csr"
LEAF_EXT="${TMP_DIR}/portal.ext"

cat > "${CA_CONF}" <<'EOF'
[req]
distinguished_name = req_distinguished_name
x509_extensions = v3_ca
prompt = no

[req_distinguished_name]
C = VN
O = CTIN-SWM-Lab
CN = SWM-Lab-Root-CA

[v3_ca]
subjectKeyIdentifier = hash
authorityKeyIdentifier = keyid:always,issuer
basicConstraints = critical, CA:TRUE, pathlen:0
keyUsage = critical, digitalSignature, cRLSign, keyCertSign
EOF

cat > "${LEAF_EXT}" <<EOF
[v3_req]
subjectKeyIdentifier = hash
authorityKeyIdentifier = keyid,issuer
basicConstraints = critical, CA:FALSE
keyUsage = critical, digitalSignature, keyEncipherment
extendedKeyUsage = serverAuth
subjectAltName = @alt_names

[alt_names]
DNS.1 = ${DOMAIN}
EOF

echo "[1/4] Generating Local Lab Root CA (RSA 4096)..."
openssl genrsa -out "${CA_KEY}" 4096 >/dev/null 2>&1
chmod 600 "${CA_KEY}"

MSYS_NO_PATHCONV=1 openssl req -x509 -new -nodes \
    -key "${CA_KEY}" \
    -sha256 \
    -days "${CA_DAYS}" \
    -subj "/C=VN/O=CTIN-SWM-Lab/CN=SWM-Lab-Root-CA" \
    -config "${CA_CONF}" \
    -extensions v3_ca \
    -out "${CA_CRT}"
chmod 644 "${CA_CRT}"

echo "[2/4] Generating Portal Server Key & CSR (RSA 2048)..."
openssl genrsa -out "${LEAF_KEY}" 2048 >/dev/null 2>&1
chmod 600 "${LEAF_KEY}"

MSYS_NO_PATHCONV=1 openssl req -new \
    -key "${LEAF_KEY}" \
    -subj "/C=VN/O=CTIN-SWM-Lab/CN=${DOMAIN}" \
    -out "${LEAF_CSR}"

echo "[3/4] Signing Portal Server Certificate (SAN=DNS:${DOMAIN}, ${LEAF_DAYS} days)..."
openssl x509 -req \
    -in "${LEAF_CSR}" \
    -CA "${CA_CRT}" \
    -CAkey "${CA_KEY}" \
    -CAcreateserial \
    -CAserial "${TMP_DIR}/ca.srl" \
    -out "${LEAF_CRT}" \
    -days "${LEAF_DAYS}" \
    -sha256 \
    -extfile "${LEAF_EXT}" \
    -extensions v3_req >/dev/null 2>&1
chmod 644 "${LEAF_CRT}"

cat "${LEAF_CRT}" "${CA_CRT}" > "${FULLCHAIN_CRT}"
chmod 644 "${FULLCHAIN_CRT}"

echo "[4/4] Verifying certificate chain..."
openssl verify -CAfile "${CA_CRT}" "${LEAF_CRT}"

cat <<EOF

Done. Generated files (ignored by .gitignore; NEVER commit keys/certs):
  - Root CA (install on iOS / Android / Windows): ${CA_CRT}
  - Server Cert (Nginx ssl_certificate)        : ${LEAF_CRT}
  - Server Key  (Nginx ssl_certificate_key)    : ${LEAF_KEY}
  - Fullchain                                  : ${FULLCHAIN_CRT}

Next steps on test devices (A-LAB-04):
  - iOS     : Install ${CA_CRT} profile AND enable trust in Settings > General > About > Certificate Trust Settings.
  - Android : Install ${CA_CRT} via Settings > Security > Encryption & credentials > Install a certificate > CA certificate.
  - Windows : Import ${CA_CRT} into Local Machine > Trusted Root Certification Authorities.
EOF
