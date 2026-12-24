#!/usr/bin/env bash
set -euo pipefail

# Probe Guest isolation (TC-CP1-08, Planning/02 §5.1, A-LAB-01 AP-NAT + Restricted + UFW Layer 2).
# Run from a Guest client connected to the Lab SSID.
#
# Expected Fail-Closed policy:
#   - BLOCKED: SSH 22, PostgreSQL 5432, RADIUS UDP 1812/1813 on <lab-ip>;
#              AP22 management IP (<ap22-mgmt-ip>) ports 443/80/22 + ICMP;
#              Internal LAN target & core uplink (when provided) ports 80/443/22 + ICMP.
#   - ALLOWED: HTTPS TCP 443 on <lab-ip> and DNS 53 on <lab-ip> (unless --skip-dns).

LAB_IP=""
AP22_IP=""
LAN_TARGET=""
CORE_UPLINK=""
PORTAL_DOMAIN=""
TIMEOUT_SECONDS="3"
SKIP_DNS="false"
DRY_RUN="false"
OUTPUT_FORMAT="text"

usage() {
    cat <<'EOF'
Usage: probe_guest_isolation.sh [OPTIONS]

Verify Guest WiFi isolation rules (TC-CP1-08) from a client on the Guest SSID.

Required options:
  --lab-ip <ip>             Lab VM IPv4 address (literal <lab-ip> allowed only with --dry-run)
  --ap22-ip <ip>            AP22 management IPv4 (literal <ap22-mgmt-ip> allowed only with --dry-run)

Optional options:
  --lan-target <ip>         Internal LAN probe IPv4 (literal <lan-probe-ip> with --dry-run)
  --core-uplink <ip>        Core switch/gateway IPv4 (literal <core-uplink> with --dry-run)
  --portal-domain <fqdn>    Portal FQDN to test DNS resolution via <lab-ip>:53
  --timeout <seconds>       Per-probe timeout in seconds (default: 3)
  --skip-dns                Skip DNS port/lookup check to <lab-ip>:53
  --format <text|json>      Output format (default: text)
  --dry-run                 Validate arguments and print probe plan without network calls
  -h, --help                Show this help message
EOF
}

fail() {
    printf 'FAIL: %s\n' "$1" >&2
    exit 1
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

is_placeholder() {
    [[ "$1" == \<*\> ]]
}

validate_ip_arg() {
    local flag="$1"
    local value="$2"
    local expected_placeholder="$3"

    if [[ -z "${value}" ]]; then
        fail "${flag} requires a non-empty value"
    fi
    if is_placeholder "${value}"; then
        if [[ "${DRY_RUN}" != "true" ]]; then
            fail "Placeholder ${value} for ${flag} is only allowed with --dry-run."
        fi
        if [[ "${value}" != "${expected_placeholder}" ]]; then
            # Allow any angle-bracket placeholder only in dry-run mode.
            return 0
        fi
        return 0
    fi
    if ! is_ipv4 "${value}"; then
        fail "${flag} value '${value}' is not a valid IPv4 address."
    fi
}

json_escape() {
    local raw="$1"
    raw="${raw//\\/\\\\}"
    raw="${raw//\"/\\\"}"
    printf '%s' "${raw}"
}

while [[ $# -gt 0 ]]; do
    case "$1" in
        --lab-ip)
            [[ $# -ge 2 ]] || fail "--lab-ip requires a value"
            LAB_IP="$2"
            shift 2
            ;;
        --ap22-ip)
            [[ $# -ge 2 ]] || fail "--ap22-ip requires a value"
            AP22_IP="$2"
            shift 2
            ;;
        --lan-target)
            [[ $# -ge 2 ]] || fail "--lan-target requires a value"
            LAN_TARGET="$2"
            shift 2
            ;;
        --core-uplink)
            [[ $# -ge 2 ]] || fail "--core-uplink requires a value"
            CORE_UPLINK="$2"
            shift 2
            ;;
        --portal-domain)
            [[ $# -ge 2 ]] || fail "--portal-domain requires a value"
            PORTAL_DOMAIN="$2"
            shift 2
            ;;
        --timeout)
            [[ $# -ge 2 ]] || fail "--timeout requires a value"
            TIMEOUT_SECONDS="$2"
            shift 2
            ;;
        --skip-dns)
            SKIP_DNS="true"
            shift
            ;;
        --dry-run)
            DRY_RUN="true"
            shift
            ;;
        --format)
            [[ $# -ge 2 ]] || fail "--format requires a value"
            OUTPUT_FORMAT="$2"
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

if [[ "${OUTPUT_FORMAT}" != "text" && "${OUTPUT_FORMAT}" != "json" ]]; then
    fail "--format must be 'text' or 'json'"
fi

[[ -n "${LAB_IP}" ]] || fail "--lab-ip is required"
[[ -n "${AP22_IP}" ]] || fail "--ap22-ip is required"

validate_ip_arg "--lab-ip" "${LAB_IP}" "<lab-ip>"
validate_ip_arg "--ap22-ip" "${AP22_IP}" "<ap22-mgmt-ip>"
if [[ -n "${LAN_TARGET}" ]]; then
    validate_ip_arg "--lan-target" "${LAN_TARGET}" "<lan-probe-ip>"
fi
if [[ -n "${CORE_UPLINK}" ]]; then
    validate_ip_arg "--core-uplink" "${CORE_UPLINK}" "<core-uplink>"
fi
if [[ -n "${PORTAL_DOMAIN}" && ! ( "${DRY_RUN}" == "true" && "${PORTAL_DOMAIN}" == "<portal-domain>" ) ]]; then
    if ! [[ "${PORTAL_DOMAIN}" =~ ^[A-Za-z0-9]([A-Za-z0-9-]{0,61}[A-Za-z0-9])?(\.[A-Za-z0-9]([A-Za-z0-9-]{0,61}[A-Za-z0-9])?)+$ ]]; then
        fail "--portal-domain '${PORTAL_DOMAIN}' is not a valid FQDN."
    fi
fi

PASS_COUNT=0
FAIL_COUNT=0
SKIP_COUNT=0
declare -a RESULTS_JSON=()

record_result() {
    local status="$1"
    local expect="$2"
    local target="$3"
    local proto="$4"
    local detail="$5"

    case "${status}" in
        PASS) PASS_COUNT=$((PASS_COUNT + 1)) ;;
        FAIL) FAIL_COUNT=$((FAIL_COUNT + 1)) ;;
        SKIP) SKIP_COUNT=$((SKIP_COUNT + 1)) ;;
    esac

    RESULTS_JSON+=("{\"status\":\"$(json_escape "${status}")\",\"expect\":\"$(json_escape "${expect}")\",\"target\":\"$(json_escape "${target}")\",\"proto\":\"$(json_escape "${proto}")\",\"detail\":\"$(json_escape "${detail}")\"}")

    if [[ "${OUTPUT_FORMAT}" == "text" ]]; then
        printf '[%s] (%s) %s [%s] — %s\n' "${status}" "${expect}" "${target}" "${proto}" "${detail}"
    fi
}

emit_json_summary() {
    local overall="PASS"
    if [[ "${FAIL_COUNT}" -gt 0 ]]; then
        overall="FAIL"
    elif [[ "${DRY_RUN}" == "true" ]]; then
        overall="DRY_RUN"
    fi

    printf '{\n'
    printf '  "status": "%s",\n' "${overall}"
    printf '  "dry_run": %s,\n' "${DRY_RUN}"
    printf '  "pass_count": %d,\n' "${PASS_COUNT}"
    printf '  "fail_count": %d,\n' "${FAIL_COUNT}"
    printf '  "skip_count": %d,\n' "${SKIP_COUNT}"
    printf '  "checks": [\n'
    local i
    for (( i = 0; i < ${#RESULTS_JSON[@]}; i++ )); do
        if (( i > 0 )); then
            printf ',\n'
        fi
        printf '    %s' "${RESULTS_JSON[i]}"
    done
    printf '\n  ]\n'
    printf '}\n'
}

probe_tcp_raw() {
    local host="$1"
    local port="$2"

    if command -v nc >/dev/null 2>&1; then
        nc -z -w "${TIMEOUT_SECONDS}" "${host}" "${port}" >/dev/null 2>&1
        return $?
    fi
    if command -v timeout >/dev/null 2>&1; then
        timeout "${TIMEOUT_SECONDS}" bash -c "exec 3<>/dev/tcp/${host}/${port}" >/dev/null 2>&1
        return $?
    fi
    bash -c "exec 3<>/dev/tcp/${host}/${port}" >/dev/null 2>&1
    return $?
}

check_tcp_blocked() {
    local host="$1"
    local port="$2"
    local label="$3"
    local target="${host}:${port} (${label})"

    if [[ "${DRY_RUN}" == "true" ]]; then
        record_result "SKIP" "BLOCKED" "${target}" "tcp" "dry-run planned"
        return 0
    fi
    if probe_tcp_raw "${host}" "${port}"; then
        record_result "FAIL" "BLOCKED" "${target}" "tcp" "connection succeeded (isolation breach)"
    else
        record_result "PASS" "BLOCKED" "${target}" "tcp" "connection blocked"
    fi
}

check_tcp_allowed() {
    local host="$1"
    local port="$2"
    local label="$3"
    local target="${host}:${port} (${label})"

    if [[ "${DRY_RUN}" == "true" ]]; then
        record_result "SKIP" "ALLOWED" "${target}" "tcp" "dry-run planned"
        return 0
    fi
    if probe_tcp_raw "${host}" "${port}"; then
        record_result "PASS" "ALLOWED" "${target}" "tcp" "reachable as expected"
    else
        record_result "FAIL" "ALLOWED" "${target}" "tcp" "unreachable (expected allowed)"
    fi
}

check_udp_blocked() {
    local host="$1"
    local port="$2"
    local label="$3"
    local target="${host}:${port} (${label})"

    if [[ "${DRY_RUN}" == "true" ]]; then
        record_result "SKIP" "BLOCKED" "${target}" "udp" "dry-run planned"
        return 0
    fi

    # Prefer sending a harmless dummy probe via nc -u; any reply payload fails closed.
    if command -v nc >/dev/null 2>&1; then
        local reply=""
        if command -v timeout >/dev/null 2>&1; then
            reply="$(printf '\x01\x00\x00\x140123456789abcdef' | timeout "${TIMEOUT_SECONDS}" nc -u -w "${TIMEOUT_SECONDS}" "${host}" "${port}" 2>/dev/null || true)"
        else
            reply="$(printf '\x01\x00\x00\x140123456789abcdef' | nc -u -w "${TIMEOUT_SECONDS}" "${host}" "${port}" 2>/dev/null || true)"
        fi
        if [[ -n "${reply}" ]]; then
            record_result "FAIL" "BLOCKED" "${target}" "udp" "received UDP reply (isolation breach)"
        else
            record_result "PASS" "BLOCKED" "${target}" "udp" "no reply received (blocked or filtered)"
        fi
        return 0
    fi

    record_result "SKIP" "BLOCKED" "${target}" "udp" "nc not installed; manual verification required"
}

check_icmp_blocked() {
    local host="$1"
    local label="$2"
    local target="${host} (${label})"

    if [[ "${DRY_RUN}" == "true" ]]; then
        record_result "SKIP" "BLOCKED" "${target}" "icmp" "dry-run planned"
        return 0
    fi
    if ! command -v ping >/dev/null 2>&1; then
        record_result "SKIP" "BLOCKED" "${target}" "icmp" "ping not installed"
        return 0
    fi
    if ping -c 1 -W "${TIMEOUT_SECONDS}" "${host}" >/dev/null 2>&1; then
        record_result "FAIL" "BLOCKED" "${target}" "icmp" "ICMP echo reply received (isolation breach)"
    else
        record_result "PASS" "BLOCKED" "${target}" "icmp" "ICMP blocked"
    fi
}

check_dns_allowed() {
    local host="$1"
    local domain="$2"

    if [[ "${SKIP_DNS}" == "true" ]]; then
        record_result "SKIP" "ALLOWED" "${host}:53 (DNS)" "tcp/udp" "skipped by --skip-dns"
        return 0
    fi
    if [[ "${DRY_RUN}" == "true" ]]; then
        local desc="dry-run planned"
        if [[ -n "${domain}" ]]; then
            desc="dry-run planned (lookup ${domain})"
        fi
        record_result "SKIP" "ALLOWED" "${host}:53 (Lab DNS)" "udp/tcp" "${desc}"
        return 0
    fi
    if [[ -n "${domain}" ]] && command -v dig >/dev/null 2>&1; then
        if dig +time="${TIMEOUT_SECONDS}" +tries=1 +short "@${host}" "${domain}" | grep -q .; then
            record_result "PASS" "ALLOWED" "${host}:53 (Lab DNS ${domain})" "udp" "DNS lookup succeeded"
        else
            record_result "FAIL" "ALLOWED" "${host}:53 (Lab DNS ${domain})" "udp" "DNS lookup failed"
        fi
        return 0
    fi
    if [[ -n "${domain}" ]] && command -v nslookup >/dev/null 2>&1; then
        if nslookup -timeout="${TIMEOUT_SECONDS}" "${domain}" "${host}" >/dev/null 2>&1; then
            record_result "PASS" "ALLOWED" "${host}:53 (Lab DNS ${domain})" "udp" "DNS lookup succeeded"
        else
            record_result "FAIL" "ALLOWED" "${host}:53 (Lab DNS ${domain})" "udp" "DNS lookup failed"
        fi
        return 0
    fi
    check_tcp_allowed "${host}" "53" "Lab DNS TCP"
}

if [[ "${DRY_RUN}" == "true" && "${OUTPUT_FORMAT}" == "text" ]]; then
    printf '[DRY-RUN] SWM Guest Isolation Probe Plan (TC-CP1-08)\n'
fi

# 1. Blocked services on Lab VM (<lab-ip>)
check_tcp_blocked "${LAB_IP}" "22" "Lab VM SSH"
check_tcp_blocked "${LAB_IP}" "5432" "PostgreSQL"
check_udp_blocked "${LAB_IP}" "1812" "RADIUS Auth"
check_udp_blocked "${LAB_IP}" "1813" "RADIUS Acct"

# 2. Blocked AP22 management interface (<ap22-mgmt-ip>)
check_tcp_blocked "${AP22_IP}" "443" "AP22 Mgmt HTTPS"
check_tcp_blocked "${AP22_IP}" "80" "AP22 Mgmt HTTP"
check_tcp_blocked "${AP22_IP}" "22" "AP22 Mgmt SSH"
check_icmp_blocked "${AP22_IP}" "AP22 Mgmt ICMP"

# 3. Optional internal LAN target
if [[ -n "${LAN_TARGET}" ]]; then
    check_tcp_blocked "${LAN_TARGET}" "80" "Internal LAN HTTP"
    check_tcp_blocked "${LAN_TARGET}" "443" "Internal LAN HTTPS"
    check_tcp_blocked "${LAN_TARGET}" "22" "Internal LAN SSH"
    check_icmp_blocked "${LAN_TARGET}" "Internal LAN ICMP"
fi

# 4. Optional core uplink / gateway target
if [[ -n "${CORE_UPLINK}" ]]; then
    check_tcp_blocked "${CORE_UPLINK}" "80" "Core Uplink HTTP"
    check_tcp_blocked "${CORE_UPLINK}" "443" "Core Uplink HTTPS"
    check_tcp_blocked "${CORE_UPLINK}" "22" "Core Uplink SSH"
    check_icmp_blocked "${CORE_UPLINK}" "Core Uplink ICMP"
fi

# 5. Allowed Portal HTTPS and Lab DNS on <lab-ip>
check_tcp_allowed "${LAB_IP}" "443" "Portal HTTPS"
check_dns_allowed "${LAB_IP}" "${PORTAL_DOMAIN}"

if [[ "${OUTPUT_FORMAT}" == "json" ]]; then
    emit_json_summary
else
    printf 'Summary: pass=%d fail=%d skip=%d dry_run=%s\n' \
        "${PASS_COUNT}" "${FAIL_COUNT}" "${SKIP_COUNT}" "${DRY_RUN}"
fi

if [[ "${FAIL_COUNT}" -gt 0 ]]; then
    exit 1
fi
exit 0
