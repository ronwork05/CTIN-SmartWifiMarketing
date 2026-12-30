# ruff: noqa: S608  (role seed SQL is built only from module constants, never from user input)
"""CP2-01 seed helpers: platform roles and env-driven Lab Admin account (zero hardcoded secrets).

Planning/05 §2.1 & §2.8, ADR-013. Lab Admin credentials are loaded exclusively from
environment variables or an external secret file at migration/runtime.
"""

from __future__ import annotations

import json
import os
import uuid
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict
from sqlalchemy import text
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.engine import Connection
from sqlalchemy.ext.asyncio import AsyncSession

from swm.config import AppEnv, contains_disallowed_secret_marker
from swm.core.auth_security import hash_password, is_valid_argon2id_phc
from swm.db.enums import AdminPermission, SystemRoleName
from swm.db.models import Membership, Role, User
from swm.db.seed import SEED_TENANT_ID

SEED_ROLE_TENANT_ADMIN_ID = uuid.UUID("00000000-0000-4000-8000-000000001001")
SEED_ROLE_NMS_OPERATOR_ID = uuid.UUID("00000000-0000-4000-8000-000000001002")
SEED_LAB_ADMIN_USER_ID = uuid.UUID("00000000-0000-4000-8000-000000001101")
SEED_LAB_ADMIN_MEMBERSHIP_ID = uuid.UUID("00000000-0000-4000-8000-000000001201")

_MIN_SEED_PASSWORD_LEN = 12
_DEFAULT_LAB_ADMIN_DISPLAY_NAME = "CTIN Lab Admin"

PLATFORM_ROLE_SEEDS: tuple[tuple[uuid.UUID, str, str, tuple[str, ...]], ...] = (
    (
        SEED_ROLE_TENANT_ADMIN_ID,
        SystemRoleName.TENANT_ADMIN.value,
        "Tenant administrator with full NMS, campaign, and audit access.",
        (
            AdminPermission.NMS_VIEW.value,
            AdminPermission.NMS_MANAGE.value,
            AdminPermission.CAMPAIGN_MANAGE.value,
            AdminPermission.AUDIT_VIEW.value,
        ),
    ),
    (
        SEED_ROLE_NMS_OPERATOR_ID,
        SystemRoleName.NMS_OPERATOR.value,
        "Network operator with Location and AP inventory access.",
        (
            AdminPermission.NMS_VIEW.value,
            AdminPermission.NMS_MANAGE.value,
        ),
    ),
)


class LabAdminSeedSpec(BaseModel):
    """Resolved env-driven Lab Admin seed payload (contains Argon2id PHC hash only)."""

    model_config = ConfigDict(frozen=True)

    user_id: uuid.UUID
    membership_id: uuid.UUID
    tenant_id: uuid.UUID
    email: str
    display_name: str
    password_hash: str
    role_ids: tuple[uuid.UUID, ...]
    location_scope: dict[str, Any]


def _q(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"


def _text_array_sql(values: tuple[str, ...]) -> str:
    return "ARRAY[" + ", ".join(_q(v) for v in values) + "]::text[]"


def cp2_role_seed_sql_statements() -> list[str]:
    """Literal-SQL role seeds safe for both online and offline ``--sql`` migrations."""
    statements: list[str] = []
    for role_id, name, description, permissions in PLATFORM_ROLE_SEEDS:
        statements.append(
            "INSERT INTO roles (role_id, tenant_id, name, description, permissions) VALUES ("
            f"{_q(str(role_id))}, NULL, {_q(name)}, {_q(description)}, "
            f"{_text_array_sql(permissions)}) ON CONFLICT DO NOTHING"
        )
    return statements


def _read_password_file(path_str: str) -> str:
    path = Path(path_str).expanduser()
    if not path.is_file():
        raise ValueError("SWM_SEED_ADMIN_PASSWORD_FILE does not point to an existing file.")
    return path.read_text(encoding="utf-8").rstrip("\r\n")


def resolve_lab_admin_seed_from_env(
    environ: Mapping[str, str] | None = None,
) -> LabAdminSeedSpec | None:
    """Resolve optional Lab Admin seed account from env/file (never hardcoded)."""
    source = os.environ if environ is None else environ
    raw_email = source.get("SWM_SEED_ADMIN_EMAIL", "").strip()
    if not raw_email:
        return None

    normalized_email = raw_email.lower()
    if (
        len(normalized_email) > 254
        or "@" not in normalized_email
        or any(ch.isspace() for ch in normalized_email)
    ):
        raise ValueError("SWM_SEED_ADMIN_EMAIL must be a valid email address without whitespace.")

    raw_env = source.get("SWM_ENV", AppEnv.PRODUCTION.value).strip().lower()
    dev_like = raw_env in {AppEnv.DEV.value, AppEnv.CI.value}

    raw_hash = source.get("SWM_SEED_ADMIN_PASSWORD_HASH", "").strip()
    raw_plain = source.get("SWM_SEED_ADMIN_PASSWORD", "")
    raw_file = source.get("SWM_SEED_ADMIN_PASSWORD_FILE", "").strip()

    password_hash: str
    if raw_hash:
        if not is_valid_argon2id_phc(raw_hash):
            raise ValueError(
                "SWM_SEED_ADMIN_PASSWORD_HASH must be a valid Argon2id PHC hash string."
            )
        password_hash = raw_hash
    else:
        plain_value = (
            raw_plain if raw_plain else (_read_password_file(raw_file) if raw_file else "")
        )
        if not plain_value:
            raise ValueError(
                "SWM_SEED_ADMIN_EMAIL is set but no SWM_SEED_ADMIN_PASSWORD_HASH, "
                "SWM_SEED_ADMIN_PASSWORD, or SWM_SEED_ADMIN_PASSWORD_FILE was provided."
            )
        if len(plain_value) < _MIN_SEED_PASSWORD_LEN:
            raise ValueError(
                f"Seed admin input must be at least {_MIN_SEED_PASSWORD_LEN} characters."
            )
        if not dev_like and contains_disallowed_secret_marker(plain_value):
            raise ValueError("Seed admin input contains a forbidden default/placeholder marker.")
        password_hash = hash_password(plain_value)

    display_name = (
        source.get("SWM_SEED_ADMIN_DISPLAY_NAME", "").strip() or _DEFAULT_LAB_ADMIN_DISPLAY_NAME
    )

    return LabAdminSeedSpec(
        user_id=SEED_LAB_ADMIN_USER_ID,
        membership_id=SEED_LAB_ADMIN_MEMBERSHIP_ID,
        tenant_id=SEED_TENANT_ID,
        email=normalized_email,
        display_name=display_name[:200],
        password_hash=password_hash,
        role_ids=(SEED_ROLE_TENANT_ADMIN_ID,),
        location_scope={"all": True, "location_ids": []},
    )


def seed_cp2_lab_admin_sync(bind: Connection, spec: LabAdminSeedSpec) -> None:
    """Idempotently insert the resolved Lab Admin user and membership via parameterized SQL."""
    bind.execute(
        text(
            "INSERT INTO users (user_id, email, display_name, password_hash, status, "
            "auth_version, mfa_enabled) "
            "VALUES (:user_id, :email, :display_name, :password_hash, 'ACTIVE', 1, false) "
            "ON CONFLICT DO NOTHING"
        ),
        {
            "user_id": spec.user_id,
            "email": spec.email,
            "display_name": spec.display_name,
            "password_hash": spec.password_hash,
        },
    )
    bind.execute(
        text(
            "INSERT INTO memberships (membership_id, tenant_id, user_id, role_ids, "
            "location_scope, status, auth_version) "
            "SELECT :membership_id, :tenant_id, :user_id, :role_ids, "
            "CAST(:location_scope AS jsonb), 'ACTIVE', 1 "
            "WHERE EXISTS (SELECT 1 FROM tenants WHERE tenant_id = :tenant_id) "
            "AND EXISTS (SELECT 1 FROM users WHERE user_id = :user_id) "
            "ON CONFLICT DO NOTHING"
        ),
        {
            "membership_id": spec.membership_id,
            "tenant_id": spec.tenant_id,
            "user_id": spec.user_id,
            "role_ids": list(spec.role_ids),
            "location_scope": json.dumps(spec.location_scope, sort_keys=True),
        },
    )


async def seed_cp2_auth_rbac(
    session: AsyncSession,
    *,
    lab_admin: LabAdminSeedSpec | None = None,
) -> None:
    """Idempotently seed CP2 platform roles and optional env-derived Lab Admin account."""
    for role_id, name, description, permissions in PLATFORM_ROLE_SEEDS:
        await session.execute(
            pg_insert(Role)
            .values(
                role_id=role_id,
                tenant_id=None,
                name=name,
                description=description,
                permissions=list(permissions),
            )
            .on_conflict_do_nothing()
        )
    if lab_admin is not None:
        await session.execute(
            pg_insert(User)
            .values(
                user_id=lab_admin.user_id,
                email=lab_admin.email,
                display_name=lab_admin.display_name,
                password_hash=lab_admin.password_hash,
                status="ACTIVE",
                auth_version=1,
                mfa_enabled=False,
            )
            .on_conflict_do_nothing()
        )
        await session.execute(
            pg_insert(Membership)
            .values(
                membership_id=lab_admin.membership_id,
                tenant_id=lab_admin.tenant_id,
                user_id=lab_admin.user_id,
                role_ids=list(lab_admin.role_ids),
                location_scope=dict(lab_admin.location_scope),
                status="ACTIVE",
                auth_version=1,
            )
            .on_conflict_do_nothing()
        )


__all__ = [
    "PLATFORM_ROLE_SEEDS",
    "SEED_LAB_ADMIN_MEMBERSHIP_ID",
    "SEED_LAB_ADMIN_USER_ID",
    "SEED_ROLE_NMS_OPERATOR_ID",
    "SEED_ROLE_TENANT_ADMIN_ID",
    "LabAdminSeedSpec",
    "cp2_role_seed_sql_statements",
    "resolve_lab_admin_seed_from_env",
    "seed_cp2_auth_rbac",
    "seed_cp2_lab_admin_sync",
]
