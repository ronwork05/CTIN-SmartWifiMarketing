#!/usr/bin/env bash
set -euo pipefail

# Idempotent least-privilege PostgreSQL role setup for FreeRADIUS (CP1-06).
# Mounted into /docker-entrypoint-initdb.d/02-freeradius-role.sh on postgres:16.

RADIUS_USER="${RADIUS_DB_USER:-}"
RADIUS_PASS="${RADIUS_DB_PASSWORD:-}"
PG_SUPERUSER="${POSTGRES_USER:-postgres}"
PG_DB="${POSTGRES_DB:-postgres}"

if [[ -z "$RADIUS_USER" || -z "$RADIUS_PASS" ]]; then
    echo "WARNING [02-freeradius-role]: RADIUS_DB_USER or RADIUS_DB_PASSWORD empty; skipping role creation." >&2
    exit 0
fi

if [[ "$RADIUS_USER" == *'<'* || "$RADIUS_USER" == *'>'* || \
      "$RADIUS_PASS" == *'<'* || "$RADIUS_PASS" == *'>'* ]]; then
    echo "WARNING [02-freeradius-role]: Placeholder detected in RADIUS_DB_*; skipping role creation." >&2
    exit 0
fi

if [[ "$RADIUS_USER" == "$PG_SUPERUSER" ]]; then
    echo "WARNING [02-freeradius-role]: RADIUS_DB_USER matches POSTGRES_USER; skipping separate role." >&2
    exit 0
fi

psql -v ON_ERROR_STOP=1 \
    --username "$PG_SUPERUSER" \
    --dbname "$PG_DB" \
    -v radius_user="$RADIUS_USER" \
    -v radius_pass="$RADIUS_PASS" \
    -v target_db="$PG_DB" <<'EOSQL'
DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'swm_radius_reader') THEN
        CREATE ROLE swm_radius_reader NOLOGIN;
    END IF;
END $$;
GRANT USAGE ON SCHEMA public TO swm_radius_reader;

SELECT format(
    'DO $$ BEGIN
        IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = %L) THEN
            CREATE ROLE %I LOGIN PASSWORD %L;
        ELSE
            ALTER ROLE %I WITH LOGIN PASSWORD %L;
        END IF;
    END $$;',
    :'radius_user', :'radius_user', :'radius_pass', :'radius_user', :'radius_pass'
) \gexec

SELECT format('GRANT swm_radius_reader TO %I;', :'radius_user') \gexec
SELECT format('GRANT CONNECT ON DATABASE %I TO %I;', :'target_db', :'radius_user') \gexec
SELECT format('GRANT USAGE ON SCHEMA public TO %I;', :'radius_user') \gexec
SELECT format('GRANT SELECT, INSERT, UPDATE ON TABLE radacct TO %I;', :'radius_user') \gexec
SELECT format('GRANT SELECT, INSERT ON TABLE radpostauth TO %I;', :'radius_user') \gexec
SELECT format('GRANT USAGE, SELECT ON SEQUENCE radacct_radacctid_seq, radpostauth_id_seq TO %I;', :'radius_user') \gexec

DO $$
BEGIN
    IF to_regclass('public.portal_attempts') IS NOT NULL
       AND to_regclass('public.network_sessions') IS NOT NULL
       AND to_regclass('public.campaign_revisions') IS NOT NULL THEN
        GRANT SELECT ON TABLE portal_attempts, network_sessions, campaign_revisions TO swm_radius_reader;
    END IF;
END $$;
EOSQL
