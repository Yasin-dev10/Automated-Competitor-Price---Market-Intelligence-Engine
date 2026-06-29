from __future__ import annotations

from dataclasses import dataclass
from uuid import UUID

import jwt
from fastapi import Header, HTTPException, status

from scraper.models import DEFAULT_TENANT_ID
from scraper.settings import get_settings


@dataclass(frozen=True)
class TenantContext:
    tenant_id: UUID
    role: str = "viewer"
    subject: str | None = None


def _decode_token(token: str) -> dict:
    settings = get_settings()
    if settings.jwt_secret:
        return jwt.decode(
            token,
            settings.jwt_secret,
            algorithms=[settings.jwt_algorithm],
        )
    if settings.tenant_auth_mode == "dev":
        return jwt.decode(token, options={"verify_signature": False})
    raise HTTPException(
        status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
        detail="JWT_SECRET is required when TENANT_AUTH_MODE is not dev.",
    )


def require_tenant(
    authorization: str | None = Header(default=None),
    x_tenant_id: str | None = Header(default=None),
    x_tenant_role: str = Header(default="viewer"),
) -> TenantContext:
    settings = get_settings()
    if x_tenant_id and settings.tenant_auth_mode == "dev":
        return TenantContext(tenant_id=UUID(x_tenant_id), role=x_tenant_role)

    if not authorization or not authorization.lower().startswith("bearer "):
        if settings.tenant_auth_mode == "dev":
            return TenantContext(tenant_id=DEFAULT_TENANT_ID, role="admin")
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Bearer token is required.",
        )

    claims = _decode_token(authorization.split(" ", 1)[1])
    raw_tenant_id = claims.get("tenant_id") or claims.get("org_id")
    if not raw_tenant_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Token does not contain tenant_id.",
        )

    return TenantContext(
        tenant_id=UUID(str(raw_tenant_id)),
        role=str(claims.get("role", "viewer")),
        subject=claims.get("sub"),
    )


def require_admin(context: TenantContext) -> None:
    if context.role != "admin":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Admin role is required.",
        )
