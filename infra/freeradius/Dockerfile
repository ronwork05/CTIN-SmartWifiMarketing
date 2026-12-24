# FreeRADIUS 3.x + rlm_sql (PostgreSQL) + rlm_rest — Fail-Closed AAA image (CP1-06)
# Planning/04 §3.5, Planning/02 §4.1. Build context: infra/freeradius/
FROM debian:bookworm-slim

ENV TZ=Etc/UTC \
    DEBIAN_FRONTEND=noninteractive

RUN apt-get update \
    && apt-get install -y --no-install-recommends \
        freeradius \
        freeradius-postgresql \
        freeradius-rest \
        freeradius-utils \
        tzdata \
        ca-certificates \
    && rm -rf /var/lib/apt/lists/* \
    && ln -snf /usr/share/zoneinfo/Etc/UTC /etc/localtime \
    && echo "Etc/UTC" > /etc/timezone

# --- Logging: stdout, UTC, never log credentials (INV-4) ---------------------
RUN sed -i \
        -e 's|^\(\s*\)destination = .*|\1destination = stdout|' \
        -e 's|^\(\s*\)auth = .*|\1auth = yes|' \
        -e 's|^\(\s*\)auth_badpass = .*|\1auth_badpass = no|' \
        -e 's|^\(\s*\)auth_goodpass = .*|\1auth_goodpass = no|' \
        -e 's|^\(\s*\)stripped_names = .*|\1stripped_names = no|' \
        /etc/freeradius/3.0/radiusd.conf

# --- Hardening: only the virtual servers/modules this design needs -----------
# No EAP/files/unix/mschap/chap/... fallback authentication paths (Fail-Closed).
RUN set -eux; \
    cd /etc/freeradius/3.0; \
    rm -f sites-enabled/* mods-enabled/*; \
    ln -s ../sites-available/default sites-enabled/default; \
    ln -s ../sites-available/status sites-enabled/status; \
    for m in always attr_filter expr pap preprocess; do \
        test -e "mods-available/${m}"; \
        ln -s "../mods-available/${m}" "mods-enabled/${m}"; \
    done; \
    ln -s ../mods-available/sql mods-enabled/sql; \
    ln -s ../mods-available/rest mods-enabled/rest; \
    mkdir -p /run/freeradius /etc/freeradius/3.0/templates/mods-available \
        /etc/freeradius/3.0/templates/mods-config/sql/main/postgresql \
        /etc/freeradius/3.0/templates/sites-available; \
    chown freerad:freerad /run/freeradius

COPY clients.conf.template /etc/freeradius/3.0/templates/clients.conf.template
COPY mods-available/sql.template /etc/freeradius/3.0/templates/mods-available/sql.template
COPY mods-available/rest.template /etc/freeradius/3.0/templates/mods-available/rest.template
COPY mods-config/sql/main/postgresql/queries.conf.template /etc/freeradius/3.0/templates/mods-config/sql/main/postgresql/queries.conf.template
COPY sites-available/default.template /etc/freeradius/3.0/templates/sites-available/default.template
COPY sites-available/status.template /etc/freeradius/3.0/templates/sites-available/status.template
COPY entrypoint.sh /usr/local/bin/entrypoint.sh
COPY healthcheck.sh /usr/local/bin/healthcheck.sh

RUN chmod 0755 /usr/local/bin/entrypoint.sh /usr/local/bin/healthcheck.sh

# Build-time syntax check: renders throw-away config (RFC 5737 test IP, dummy
# values), runs `freeradius -XC`, then removes every rendered file in the same layer.
RUN /usr/local/bin/entrypoint.sh --check-only

EXPOSE 1812/udp 1813/udp

ENTRYPOINT ["/usr/local/bin/entrypoint.sh"]
CMD ["freeradius", "-f", "-l", "stdout"]
