#!/usr/bin/env bash
set -euo pipefail

# Verify Portal URL, TLS/CSP security headers, health endpoints, internal route blocking,
# and Fail-Closed 503 behavior (CP1-14 / INV-2 / TC-CP1-09).
#
# Modes:
#   - Live check: probes https://<portal-domain> endpoints via curl.
#   - --dry-run : validates URL scheme, host allowlist, and options without network calls.
#   - --fixture-dir <dir>: offline replay reading healthz.http, readyz.http, portal.http,
#     and internal.http raw HTTP response header dumps (no curl required).

PORTAL_URL="https://<portal-domain>"
PORTAL_QUERY=""
ALLOWED_HOSTS=""
CACERT_PATH=""
RESOLVE_ENTRY=""
EXPECT_FAIL_CLOSED="false"
DRY_RUN="false"
FIXTURE_DIR=""
TIMEOUT_SECONDS="10"

usage() {
    cat <<'EOF'
Usage: verify_portal_url.sh [OPTIONS]

Verify SWM Captive Portal URL, security headers, health checks, and Fail-Closed behavior.

Options:
  --url <https://host>       Base Portal URL (default: https://<portal-domain>;
                             literal <portal-domain> allowed only with --dry-run or --fixture-dir)
  --portal-query <query>     Optional query string appended to /portal (requires HTTP 200;
                             without it, bare /portal accepts 200 or Fail-Closed 400)
  --allowed-hosts <h1,h2>    Comma-separated allowed FQDNs (exact case-insensitive match)
  --cacert <path>            Path to Local Lab Root CA certificate for curl --cacert
  --resolve <host:443:ip>    Optional curl --resolve mapping for internal Lab DNS
  --timeout <seconds>        Request timeout in seconds (default: 10)
  --expect-fail-closed       Expect HTTP 503 on /portal (and allow 503 on /healthz, /readyz)
  --dry-run                  Validate arguments and print check plan without network calls
  --fixture-dir <dir>        Offline replay mode reading healthz.http, readyz.http,
                             portal.http, and internal.http header dumps
  -h, --help                 Show this help message
EOF
}

trim() {
    local value="$1"
    value="${value#"${value%%[![:space:]]*}"}"
    value="${value%"${value##*[![:space:]]}"}"
    printf '%s' "${value}"
}

lower() {
    printf '%s' "$1" | tr '[:upper:]' '[:lower:]'
}

is_ipv4() {
    local candidate="$1"
    [[ "${candidate}" =~ ^([0-9]{1,3}\.){3}[0-9]{1,3}$ ]] || return 1
    local IFS='.'
    local o1 o2 o3 o4
    read -r o1 o2 o3 o4 <<< "${candidate}"
    local oct
    for oct in "${o1}" "${o2}" "${o3}" "${o4}"; do
        (( 10#${oct} >= 0 && 10#${oct} <= 255 )) || return 1
    done
    return 0
}

is_ip_literal() {
    local host="$1"
    if [[ "${host}" == \[*\] || "${host}" == *:* ]]; then
        return 0
    fi
    is_ipv4 "${host}"
}

fail() {
    printf 'FAIL: %s\n' "$1" >&2
    exit 1
}

PASS_COUNT=0
FAIL_COUNT=0

record_pass() {
    PASS_COUNT=$((PASS_COUNT + 1))
    printf '[PASS] %s\n' "$1"
}

record_fail() {
    FAIL_COUNT=$((FAIL_COUNT + 1))
    printf '[FAIL] %s\n' "$1" >&2
}

while [[ $# -gt 0 ]]; do
    case "$1" in
        --url)
            [[ $# -ge 2 ]] || fail "--url requires a value"
            PORTAL_URL="$2"
            shift 2
            ;;
        --portal-query)
            [[ $# -ge 2 ]] || fail "--portal-query requires a value"
            PORTAL_QUERY="$2"
            shift 2
            ;;
        --allowed-hosts)
            [[ $# -ge 2 ]] || fail "--allowed-hosts requires a value"
            ALLOWED_HOSTS="$2"
            shift 2
            ;;
        --cacert)
            [[ $# -ge 2 ]] || fail "--cacert requires a value"
            CACERT_PATH="$2"
            shift 2
            ;;
        --resolve)
            [[ $# -ge 2 ]] || fail "--resolve requires a value"
            RESOLVE_ENTRY="$2"
            shift 2
            ;;
        --timeout)
            [[ $# -ge 2 ]] || fail "--timeout requires a value"
            TIMEOUT_SECONDS="$2"
            shift 2
            ;;
        --expect-fail-closed)
            EXPECT_FAIL_CLOSED="true"
            shift
            ;;
        --dry-run)
            DRY_RUN="true"
            shift
            ;;
        --fixture-dir)
            [[ $# -ge 2 ]] || fail "--fixture-dir requires a value"
            FIXTURE_DIR="$2"
            shift 2
            ;;
        -h|--help)
            usage
            exit 0
            ;;
        *)
            fail "Unknown option: $1"
            ;;
    esac
done

if ! [[ "${TIMEOUT_SECONDS}" =~ ^[0-9]+$ ]] || [[ "${TIMEOUT_SECONDS}" -lt 1 ]]; then
    fail "--timeout must be a positive integer"
fi

# Strip trailing slash for consistent endpoint joining.
PORTAL_URL="${PORTAL_URL%/}"

# Strict HTTPS-only check (INV-2: Fail-Closed).
if [[ "${PORTAL_URL}" != https://* ]]; then
    fail "Portal URL must use https:// scheme (Fail-Closed)."
fi

WITHOUT_SCHEME="${PORTAL_URL#https://}"
# Reject embedded userinfo, query string, or fragment in base URL.
if [[ "${WITHOUT_SCHEME}" == *"@"* || "${WITHOUT_SCHEME}" == *"?"* || "${WITHOUT_SCHEME}" == *"#"* ]]; then
    fail "Portal URL must not contain userinfo, query parameters, or fragments."
fi

AUTHORITY="${WITHOUT_SCHEME%%/*}"
HOST="${AUTHORITY%%:*}"
HOST_LOWER="$(lower "${HOST}")"

if [[ -z "${HOST}" ]]; then
    fail "Portal URL is missing a hostname."
fi

IS_PLACEHOLDER="false"
if [[ "${HOST}" == "<portal-domain>" ]]; then
    IS_PLACEHOLDER="true"
    if [[ "${DRY_RUN}" != "true" && -z "${FIXTURE_DIR}" ]]; then
        fail "Placeholder <portal-domain> is only allowed with --dry-run or --fixture-dir."
    fi
else
    if is_ip_literal "${HOST}"; then
        fail "Portal URL host must be an FQDN, not a raw IP address (Fail-Closed)."
    fi
    if ! [[ "${HOST}" =~ ^[A-Za-z0-9]([A-Za-z0-9-]{0,61}[A-Za-z0-9])?(\.[A-Za-z0-9]([A-Za-z0-9-]{0,61}[A-Za-z0-9])?)+$ ]]; then
        fail "Portal URL host '${HOST}' is not a valid FQDN."
    fi
fi

# Enforce exact case-insensitive allowlist match when provided.
if [[ -n "${ALLOWED_HOSTS}" ]]; then
    HOST_ALLOWED="false"
    IFS=',' read -r -a ALLOW_ARR <<< "${ALLOWED_HOSTS}"
    for raw_entry in "${ALLOW_ARR[@]}"; do
        entry="$(lower "$(trim "${raw_entry}")")"
        [[ -n "${entry}" ]] || continue
        if [[ "${entry}" == "${HOST_LOWER}" ]]; then
            HOST_ALLOWED="true"
            break
        fi
    done
    if [[ "${HOST_ALLOWED}" != "true" ]]; then
        fail "Host '${HOST}' is not in --allowed-hosts allowlist (Fail-Closed)."
    fi
fi

if [[ -n "${CACERT_PATH}" && ! -r "${CACERT_PATH}" ]]; then
    fail "--cacert file not readable: ${CACERT_PATH}"
fi

if [[ "${DRY_RUN}" == "true" ]]; then
    cat <<EOF
[DRY-RUN] SWM Portal URL Verification Plan
  Base URL           : ${PORTAL_URL}
  Allowed Hosts      : ${ALLOWED_HOSTS:-<not specified>}
  Expect Fail-Closed : ${EXPECT_FAIL_CLOSED}
  Timeout (s)        : ${TIMEOUT_SECONDS}
  CA Cert            : ${CACERT_PATH:-<system default>}
  DNS Resolve        : ${RESOLVE_ENTRY:-<system DNS>}
  Fixture Dir        : ${FIXTURE_DIR:-<none>}
  Checks             : /healthz, /readyz, /portal (CSP & security headers), /internal/ (403)
  Result             : Argument and allowlist validation passed (no network calls).
EOF
    exit 0
fi

TMP_DIR=""
cleanup() {
    if [[ -n "${TMP_DIR}" && -d "${TMP_DIR}" ]]; then
        rm -rf "${TMP_DIR}"
    fi
}
trap cleanup EXIT

fetch_headers() {
    local name="$1"
    local path="$2"
    local out_file="$3"

    if [[ -n "${FIXTURE_DIR}" ]]; then
        local src="${FIXTURE_DIR}/${name}.http"
        if [[ ! -r "${src}" ]]; then
            return 2
        fi
        tr -d '\r' < "${src}" > "${out_file}"
        return 0
    fi

    if ! command -v curl >/dev/null 2>&1; then
        fail "curl is required for live checks (or use --fixture-dir for offline replay)."
    fi

    local -a curl_args=(
        --silent
        --show-error
        --dump-header "${out_file}"
        --output /dev/null
        --max-time "${TIMEOUT_SECONDS}"
        --proto '=https'
        --tlsv1.2
    )
    if [[ -n "${CACERT_PATH}" ]]; then
        curl_args+=(--cacert "${CACERT_PATH}")
    fi
    if [[ -n "${RESOLVE_ENTRY}" ]]; then
        curl_args+=(--resolve "${RESOLVE_ENTRY}")
    fi

    curl "${curl_args[@]}" "${PORTAL_URL}${path}" || return 1
    tr -d '\r' < "${out_file}" > "${out_file}.norm"
    mv "${out_file}.norm" "${out_file}"
    return 0
}

parse_status_code() {
    local header_file="$1"
    local status=""
    local line
    while IFS= read -r line; do
        if [[ "${line}" =~ ^HTTP/[0-9.]+[[:space:]]+([0-9]{3})([[:space:]]|$) ]]; then
            status="${BASH_REMATCH[1]}"
        fi
    done < "${header_file}"
    printf '%s' "${status}"
}

get_header_value() {
    local header_file="$1"
    local target_lower
    target_lower="$(lower "$2")"
    local value=""
    local line key val
    while IFS= read -r line; do
        if [[ "${line}" =~ ^HTTP/[0-9.]+ ]]; then
            value=""
            continue
        fi
        [[ "${line}" == *:* ]] || continue
        key="$(lower "$(trim "${line%%:*}")")"
        if [[ "${key}" == "${target_lower}" ]]; then
            val="$(trim "${line#*:}")"
            value="${val}"
        fi
    done < "${header_file}"
    printf '%s' "${value}"
}

check_status() {
    local label="$1"
    local actual="$2"
    shift 2
    local expected
    for expected in "$@"; do
        if [[ "${actual}" == "${expected}" ]]; then
            record_pass "${label} returned HTTP ${actual}"
            return 0
        fi
    done
    record_fail "${label} returned HTTP '${actual:-<none>}' (expected: $*)"
    return 1
}

if [[ -n "${FIXTURE_DIR}" && ! -d "${FIXTURE_DIR}" ]]; then
    fail "--fixture-dir does not exist: ${FIXTURE_DIR}"
fi

TMP_DIR="$(mktemp -d)"

# 1. /healthz
HEALTHZ_HDR="${TMP_DIR}/healthz.hdr"
if fetch_headers "healthz" "/healthz" "${HEALTHZ_HDR}"; then
    HEALTHZ_STATUS="$(parse_status_code "${HEALTHZ_HDR}")"
    if [[ "${EXPECT_FAIL_CLOSED}" == "true" ]]; then
        check_status "/healthz" "${HEALTHZ_STATUS}" "200" "503" || true
    else
        check_status "/healthz" "${HEALTHZ_STATUS}" "200" || true
    fi
else
    record_fail "/healthz could not be read or reached"
fi

# 2. /readyz
READYZ_HDR="${TMP_DIR}/readyz.hdr"
if fetch_headers "readyz" "/readyz" "${READYZ_HDR}"; then
    READYZ_STATUS="$(parse_status_code "${READYZ_HDR}")"
    if [[ "${EXPECT_FAIL_CLOSED}" == "true" ]]; then
        check_status "/readyz" "${READYZ_STATUS}" "200" "503" || true
    else
        check_status "/readyz" "${READYZ_STATUS}" "200" || true
    fi
else
    record_fail "/readyz could not be read or reached"
fi

# 3. /portal + security headers
PORTAL_HDR="${TMP_DIR}/portal.hdr"
PORTAL_PATH="/portal"
if [[ -n "${PORTAL_QUERY}" ]]; then
    PORTAL_PATH="/portal?${PORTAL_QUERY#\?}"
fi
if fetch_headers "portal" "${PORTAL_PATH}" "${PORTAL_HDR}"; then
    PORTAL_STATUS="$(parse_status_code "${PORTAL_HDR}")"
    if [[ "${EXPECT_FAIL_CLOSED}" == "true" ]]; then
        check_status "/portal (fail-closed)" "${PORTAL_STATUS}" "503" || true
    elif [[ -n "${PORTAL_QUERY}" ]]; then
        check_status "/portal" "${PORTAL_STATUS}" "200" || true
    else
        check_status "/portal" "${PORTAL_STATUS}" "200" "400" || true
    fi

    CSP="$(get_header_value "${PORTAL_HDR}" "Content-Security-Policy")"
    CSP_LOWER="$(lower "${CSP}")"
    if [[ -z "${CSP}" ]]; then
        record_fail "/portal missing Content-Security-Policy header"
    else
        CSP_OK="true"
        for req_directive in "default-src 'self'" "script-src 'self'" "frame-ancestors 'none'" "object-src 'none'"; do
            if [[ "${CSP_LOWER}" != *"${req_directive}"* ]]; then
                record_fail "/portal CSP missing required directive: ${req_directive}"
                CSP_OK="false"
            fi
        done
        for forbidden_token in "'unsafe-inline'" "'unsafe-eval'"; do
            if [[ "${CSP_LOWER}" == *"${forbidden_token}"* ]]; then
                record_fail "/portal CSP contains forbidden token: ${forbidden_token}"
                CSP_OK="false"
            fi
        done
        if [[ "${CSP_OK}" == "true" ]]; then
            record_pass "/portal Content-Security-Policy directives valid"
        fi
    fi

    XCTO="$(lower "$(get_header_value "${PORTAL_HDR}" "X-Content-Type-Options")")"
    if [[ "${XCTO}" == "nosniff" ]]; then
        record_pass "/portal X-Content-Type-Options is nosniff"
    else
        record_fail "/portal X-Content-Type-Options is '${XCTO:-<missing>}' (expected: nosniff)"
    fi

    XFO="$(lower "$(get_header_value "${PORTAL_HDR}" "X-Frame-Options")")"
    if [[ "${XFO}" == "deny" ]]; then
        record_pass "/portal X-Frame-Options is DENY"
    else
        record_fail "/portal X-Frame-Options is '${XFO:-<missing>}' (expected: DENY)"
    fi

    RP="$(lower "$(get_header_value "${PORTAL_HDR}" "Referrer-Policy")")"
    if [[ "${RP}" == "no-referrer" ]]; then
        record_pass "/portal Referrer-Policy is no-referrer"
    else
        record_fail "/portal Referrer-Policy is '${RP:-<missing>}' (expected: no-referrer)"
    fi

    REQ_ID="$(get_header_value "${PORTAL_HDR}" "X-Request-ID")"
    if [[ -n "${REQ_ID}" ]]; then
        record_pass "/portal X-Request-ID is present"
    else
        record_fail "/portal X-Request-ID header is missing or empty"
    fi
else
    record_fail "/portal could not be read or reached"
fi

# 4. /internal/ must be blocked with 403 at Edge
INTERNAL_HDR="${TMP_DIR}/internal.hdr"
if fetch_headers "internal" "/internal/" "${INTERNAL_HDR}"; then
    INTERNAL_STATUS="$(parse_status_code "${INTERNAL_HDR}")"
    check_status "/internal/" "${INTERNAL_STATUS}" "403" || true
else
    record_fail "/internal/ could not be read or reached"
fi

printf 'Summary: pass=%d fail=%d\n' "${PASS_COUNT}" "${FAIL_COUNT}"
if [[ "${FAIL_COUNT}" -gt 0 ]]; then
    exit 1
fi
exit 0
