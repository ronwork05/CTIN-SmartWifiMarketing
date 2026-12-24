-- FreeRADIUS 3.x PostgreSQL tables (CP1-06)
-- All timestamps use TIMESTAMPTZ (UTC). Idempotent initialization for PostgreSQL 16.
-- Note: `callingstationid` / `calledstationid` store SHA-256 hex hashes of MACs (INV-4),
-- and `radpostauth.pass` stores `[REDACTED]` only.

CREATE TABLE IF NOT EXISTS radacct (
    radacctid           BIGSERIAL PRIMARY KEY,
    acctsessionid       TEXT NOT NULL,
    acctuniqueid        TEXT NOT NULL UNIQUE,
    username            TEXT,
    realm               TEXT,
    nasipaddress        INET NOT NULL,
    nasportid           TEXT,
    nasporttype         TEXT,
    acctstarttime       TIMESTAMPTZ,
    acctupdatetime      TIMESTAMPTZ,
    acctstoptime        TIMESTAMPTZ,
    acctinterval        BIGINT,
    acctsessiontime     BIGINT,
    acctauthentic       TEXT,
    connectinfo_start   TEXT,
    connectinfo_stop    TEXT,
    acctinputoctets     BIGINT,
    acctoutputoctets    BIGINT,
    calledstationid     TEXT,
    callingstationid    TEXT,
    acctterminatecause  TEXT,
    servicetype         TEXT,
    framedprotocol      TEXT,
    framedipaddress     INET
);

CREATE INDEX IF NOT EXISTS idx_radacct_acctsessionid ON radacct (acctsessionid);
CREATE INDEX IF NOT EXISTS idx_radacct_username ON radacct (username);
CREATE INDEX IF NOT EXISTS idx_radacct_acctstarttime ON radacct (acctstarttime);
CREATE INDEX IF NOT EXISTS idx_radacct_active ON radacct (acctstoptime) WHERE acctstoptime IS NULL;

CREATE TABLE IF NOT EXISTS radpostauth (
    id          BIGSERIAL PRIMARY KEY,
    username    TEXT NOT NULL,
    pass        TEXT NOT NULL DEFAULT '[REDACTED]',
    reply       TEXT NOT NULL,
    authdate    TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_radpostauth_username ON radpostauth (username);
CREATE INDEX IF NOT EXISTS idx_radpostauth_authdate ON radpostauth (authdate);
