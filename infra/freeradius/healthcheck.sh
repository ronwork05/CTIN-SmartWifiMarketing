#!/usr/bin/env bash
set -euo pipefail

SECRET_FILE="/run/freeradius/status.secret"
test -s "$SECRET_FILE"

secret="$(tr -d '\r\n' < "$SECRET_FILE")"
test -n "$secret"

reply="$(printf 'Message-Authenticator = 0x00\nFreeRADIUS-Statistics-Type = 0x01\n' \
    | radclient -r 1 -t 2 127.0.0.1:18121 status "$secret")"
grep -q 'Access-Accept' <<< "$reply"
