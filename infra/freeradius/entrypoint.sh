#!/usr/bin/env bash
set -euo pipefail

RADDB_DIR="/etc/freeradius/3.0"
TPL_DIR="${RADDB_DIR}/templates"
RUN_DIR="/run/freeradius"
STATUS_SECRET_FILE="${RUN_DIR}/status.secret"

RENDERED_FILES=(
    "${RADDB_DIR}/clients.conf"
    "${RADDB_DIR}/mods-available/sql"
    "${RADDB_DIR}/mods-available/rest"
    "${RADDB_DIR}/mods-config/sql/main/postgresql/queries.conf"
    "${RADDB_DIR}/sites-available/default"
    "${RADDB_DIR}/sites-available/status"
)

die() {
    echo "FATAL [freeradius-entrypoint]: $*" >&2
    exit 1
}

# Literal string substitution using awk ENVIRON + index/substr so special chars
# (&, /, \, $, |) in secrets never break replacement or FreeRADIUS ${...}/%{...}.
replace_literal_in_file() {
    local file_path="$1"
    local token="$2"
    local value="$3"
    local tmp_file
    tmp_file="$(mktemp)"

    SWM_TOKEN="$token" SWM_VAL="$value" awk '
    BEGIN {
        tok = ENVIRON["SWM_TOKEN"]
        val = ENVIRON["SWM_VAL"]
        tlen = length(tok)
    }
    {
        line = $0
        out = ""
        while ((idx = index(line, tok)) > 0) {
            out = out substr(line, 1, idx - 1) val
            line = substr(line, idx + tlen)
        }
        print out line
    }' "$file_path" > "$tmp_file"

    mv "$tmp_file" "$file_path"
}

validate_no_injection() {
    local name="$1"
    local val="$2"
    if [[ "$val" == *$'\n'* || "$val" == *$'\r'* ]]; then
        die "${name} must not contain newline characters."
    fi
    if [[ "$val" == *'"'* || "$val" == *'\'* || "$val" == *'$'* || "$val" == *'%'* ]]; then
        die "${name} must not contain quote, backslash, '$', or '%' characters."
    fi
}

validate_client_ip() {
    local val="$1"
    if [[ -z "$val" || "$val" =~ [[:space:]] || "$val" == "*" ]]; then
        die "RADIUS_CLIENT_IP must be an explicit IP or non-/0 CIDR (got '${val}')."
    fi
    if [[ "$val" == "0.0.0.0" || "$val" == "0.0.0.0/0" || "$val" == "::" || "$val" == "::/0" ]]; then
        die "RADIUS_CLIENT_IP must not be a wildcard address (${val})."
    fi
    if [[ "$val" == */0 ]]; then
        die "RADIUS_CLIENT_IP must not use a /0 prefix (${val})."
    fi
    local ipv4_re='^((25[0-5]|2[0-4][0-9]|1[0-9]{2}|[1-9]?[0-9])\.){3}(25[0-5]|2[0-4][0-9]|1[0-9]{2}|[1-9]?[0-9])(/([1-9]|[12][0-9]|3[0-2]))?$'
    local ipv6_re='^[0-9A-Fa-f:]*:[0-9A-Fa-f:]*(/([1-9]|[1-9][0-9]|1[01][0-9]|12[0-8]))?$'
    if [[ ! "$val" =~ $ipv4_re && ! "$val" =~ $ipv6_re ]]; then
        die "RADIUS_CLIENT_IP must be a valid IPv4/IPv6 address or CIDR (got '${val}')."
    fi
}

require_non_placeholder() {
    local name="$1"
    local val="${!name:-}"
    if [[ -z "${val}" ]]; then
        die "Missing required environment variable: ${name}"
    fi
    validate_no_injection "$name" "$val"

    local lower_val
    lower_val="$(printf '%s' "$val" | tr '[:upper:]' '[:lower:]')"
    if [[ "$val" == *'<'* || "$val" == *'>'* || \
          "$lower_val" == *'replace-with'* || \
          "$lower_val" == *'replace_with'* || \
          "$lower_val" == *'replace-me'* || \
          "$lower_val" == *'replace_me'* || \
          "$lower_val" == *'dev-only'* || \
          "$lower_val" == *'changeme'* || \
          "$lower_val" == *'placeholder'* ]]; then
        die "${name} contains an unresolved placeholder or disallowed marker."
    fi
}

validate_int_range() {
    local name="$1"
    local val="$2"
    local min_val="$3"
    local max_val="$4"
    if [[ ! "$val" =~ ^[0-9]+$ ]]; then
        die "${name} must be a positive integer (got '${val}')."
    fi
    if (( val < min_val || val > max_val )); then
        die "${name} must be between ${min_val} and ${max_val} (got ${val})."
    fi
}

generate_status_secret() {
    if command -v openssl >/dev/null 2>&1; then
        openssl rand -hex 16
    else
        od -An -tx1 -N16 /dev/urandom | tr -d ' \n'
    fi
}

render_templates() {
    local client_ip="$1"
    local shared_secret="$2"
    local req_msg_auth="$3"
    local pg_host="$4"
    local pg_port="$5"
    local db_user="$6"
    local db_pass="$7"
    local pg_db="$8"
    local internal_aaa_url="$9"
    local grant_window_s="${10}"
    local session_timeout_s="${11}"
    local internal_aaa_token="${12}"
    local status_secret="${13}"
    local file_owner="${14}"

    cp "${TPL_DIR}/clients.conf.template" "${RADDB_DIR}/clients.conf"
    replace_literal_in_file "${RADDB_DIR}/clients.conf" "<ap22-mgmt-ip>" "$client_ip"
    replace_literal_in_file "${RADDB_DIR}/clients.conf" "<replace-with-strong-radius-shared-secret>" "$shared_secret"
    replace_literal_in_file "${RADDB_DIR}/clients.conf" "<radius-require-message-authenticator>" "$req_msg_auth"

    cp "${TPL_DIR}/mods-available/sql.template" "${RADDB_DIR}/mods-available/sql"
    replace_literal_in_file "${RADDB_DIR}/mods-available/sql" "<postgres-host>" "$pg_host"
    replace_literal_in_file "${RADDB_DIR}/mods-available/sql" "<postgres-port>" "$pg_port"
    replace_literal_in_file "${RADDB_DIR}/mods-available/sql" "<radius-db-user>" "$db_user"
    replace_literal_in_file "${RADDB_DIR}/mods-available/sql" "<radius-db-password>" "$db_pass"
    replace_literal_in_file "${RADDB_DIR}/mods-available/sql" "<postgres-db>" "$pg_db"

    cp "${TPL_DIR}/mods-available/rest.template" "${RADDB_DIR}/mods-available/rest"
    replace_literal_in_file "${RADDB_DIR}/mods-available/rest" "<swm-internal-aaa-url>" "$internal_aaa_url"

    cp "${TPL_DIR}/mods-config/sql/main/postgresql/queries.conf.template" \
        "${RADDB_DIR}/mods-config/sql/main/postgresql/queries.conf"
    replace_literal_in_file "${RADDB_DIR}/mods-config/sql/main/postgresql/queries.conf" \
        "<swm-grant-window-seconds>" "$grant_window_s"
    replace_literal_in_file "${RADDB_DIR}/mods-config/sql/main/postgresql/queries.conf" \
        "<radius-session-timeout-seconds>" "$session_timeout_s"

    cp "${TPL_DIR}/sites-available/default.template" "${RADDB_DIR}/sites-available/default"
    replace_literal_in_file "${RADDB_DIR}/sites-available/default" "<internal-aaa-token>" "$internal_aaa_token"

    cp "${TPL_DIR}/sites-available/status.template" "${RADDB_DIR}/sites-available/status"
    replace_literal_in_file "${RADDB_DIR}/sites-available/status" "<ephemeral-status-secret>" "$status_secret"

    for f in "${RENDERED_FILES[@]}"; do
        chmod 0640 "$f"
        if [[ -n "$file_owner" ]]; then
            chown "$file_owner" "$f"
        fi
    done
}

cleanup_check_only() {
    rm -f "${RENDERED_FILES[@]}" "$STATUS_SECRET_FILE"
}

run_check_only() {
    trap cleanup_check_only EXIT
    mkdir -p "$RUN_DIR"
    local check_secret="buildcheckstatussecret"
    printf '%s\n' "$check_secret" > "$STATUS_SECRET_FILE"
    chmod 0600 "$STATUS_SECRET_FILE"

    render_templates \
        "192.0.2.1" \
        "build-check-ephemeral-secret" \
        "yes" \
        "127.0.0.1" \
        "5432" \
        "build_check_user" \
        "build-check-ephemeral-pass" \
        "swm_check" \
        "http://127.0.0.1:8000" \
        "120" \
        "900" \
        "build-check-internal-token" \
        "$check_secret" \
        "root:freerad"

    freeradius -XC
}

main() {
    if [[ "${1:-}" == "--check-only" ]]; then
        run_check_only
        exit 0
    fi

    require_non_placeholder "RADIUS_CLIENT_IP"
    require_non_placeholder "RADIUS_SHARED_SECRET"
    require_non_placeholder "POSTGRES_HOST"
    require_non_placeholder "POSTGRES_PORT"
    require_non_placeholder "POSTGRES_DB"
    require_non_placeholder "RADIUS_DB_USER"
    require_non_placeholder "RADIUS_DB_PASSWORD"
    require_non_placeholder "INTERNAL_AAA_SHARED_TOKEN"

    local grant_window_s="${SWM_GRANT_WINDOW_SECONDS:-120}"
    local session_timeout_s="${RADIUS_SESSION_TIMEOUT_SECONDS:-900}"
    local req_msg_auth="${RADIUS_REQUIRE_MESSAGE_AUTHENTICATOR:-yes}"
    local internal_aaa_url="${SWM_INTERNAL_AAA_URL:-http://backend:8000}"

    validate_client_ip "$RADIUS_CLIENT_IP"
    validate_no_injection "SWM_INTERNAL_AAA_URL" "$internal_aaa_url"
    validate_int_range "POSTGRES_PORT" "$POSTGRES_PORT" 1 65535
    validate_int_range "SWM_GRANT_WINDOW_SECONDS" "$grant_window_s" 15 600
    validate_int_range "RADIUS_SESSION_TIMEOUT_SECONDS" "$session_timeout_s" 60 86400

    if [[ "$req_msg_auth" != "yes" && "$req_msg_auth" != "no" ]]; then
        die "RADIUS_REQUIRE_MESSAGE_AUTHENTICATOR must be 'yes' or 'no' (got '${req_msg_auth}')."
    fi

    mkdir -p "$RUN_DIR"
    chown freerad:freerad "$RUN_DIR"

    local status_secret
    status_secret="$(generate_status_secret)"
    printf '%s\n' "$status_secret" > "$STATUS_SECRET_FILE"
    chown freerad:freerad "$STATUS_SECRET_FILE"
    chmod 0600 "$STATUS_SECRET_FILE"

    render_templates \
        "$RADIUS_CLIENT_IP" \
        "$RADIUS_SHARED_SECRET" \
        "$req_msg_auth" \
        "$POSTGRES_HOST" \
        "$POSTGRES_PORT" \
        "$RADIUS_DB_USER" \
        "$RADIUS_DB_PASSWORD" \
        "$POSTGRES_DB" \
        "$internal_aaa_url" \
        "$grant_window_s" \
        "$session_timeout_s" \
        "$INTERNAL_AAA_SHARED_TOKEN" \
        "$status_secret" \
        "root:freerad"

    freeradius -C

    exec "$@"
}

main "$@"
