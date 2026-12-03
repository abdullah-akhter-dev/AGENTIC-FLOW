import base64
import hashlib
import hmac
import json
import time
from enum import StrEnum
from uuid import UUID

from fastapi import Depends, Header, HTTPException, status
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from app.core.config import Settings, get_settings


class TenantRole(StrEnum):
    OWNER = "owner"
    ADMIN = "admin"
    MEMBER = "member"
    VIEWER = "viewer"


class AuthenticatedTenantContext(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")

    subject_id: str = Field(min_length=1)
    tenant_id: UUID
    role: TenantRole
    exp: int = Field(gt=0)


class AuthenticationError(Exception):
    pass


def _decode_base64url(segment: str) -> bytes:
    padding = "=" * (-len(segment) % 4)
    return base64.urlsafe_b64decode(f"{segment}{padding}".encode("ascii"))


def verify_hs256_token(
    token: str,
    signing_secret: str,
    now_epoch: int | None = None,
) -> AuthenticatedTenantContext:
    secret_bytes = signing_secret.encode("utf-8")
    if not secret_bytes:
        raise AuthenticationError("Signing secret is not configured")

    parts = token.strip().split(".")
    if len(parts) != 3:
        raise AuthenticationError("Malformed bearer token structure")

    header_b64, payload_b64, sig_b64 = parts
    signing_input = f"{header_b64}.{payload_b64}".encode("ascii")

    try:
        header_raw = json.loads(_decode_base64url(header_b64).decode("utf-8"))
        payload_raw = json.loads(_decode_base64url(payload_b64).decode("utf-8"))
        provided_sig = _decode_base64url(sig_b64)
    except (ValueError, UnicodeDecodeError) as exc:
        raise AuthenticationError("Invalid base64url or JSON token encoding") from exc

    if not isinstance(header_raw, dict) or header_raw.get("alg") != "HS256":
        raise AuthenticationError("Unsupported or missing JWT algorithm")

    expected_sig = hmac.new(secret_bytes, signing_input, hashlib.sha256).digest()
    if not hmac.compare_digest(expected_sig, provided_sig):
        raise AuthenticationError("Invalid token signature")

    current_ts = int(time.time()) if now_epoch is None else now_epoch
    try:
        ctx = AuthenticatedTenantContext.model_validate(payload_raw)
    except ValidationError as exc:
        raise AuthenticationError("Invalid token claims") from exc

    if ctx.exp <= current_ts:
        raise AuthenticationError("Bearer token has expired")

    return ctx


def _extract_bearer_token(authorization: str | None) -> str:
    if not authorization:
        raise AuthenticationError("Missing Authorization header")

    scheme, _, token = authorization.strip().partition(" ")
    if scheme.lower() != "bearer" or not token.strip():
        raise AuthenticationError("Authorization header must use Bearer scheme")

    return token.strip()


async def get_authenticated_tenant_context(
    authorization: str | None = Header(default=None, alias="Authorization"),
    x_tenant_id: str | None = Header(default=None, alias="X-Tenant-Id"),
    settings: Settings = Depends(get_settings),
) -> AuthenticatedTenantContext:
    try:
        token = _extract_bearer_token(authorization)
        secret = settings.stripe_webhook_secret.get_secret_value()
        ctx = verify_hs256_token(token=token, signing_secret=secret)
    except AuthenticationError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=str(exc),
        ) from exc

    if x_tenant_id is not None:
        try:
            header_tenant = UUID(x_tenant_id.strip())
        except ValueError as exc:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Invalid X-Tenant-Id header",
            ) from exc

        # Reject mismatched tenant headers rather than silently switching tenants.
        if header_tenant != ctx.tenant_id:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Tenant context mismatch",
            )

    return ctx


def require_tenant_roles(allowed_roles: frozenset[TenantRole]):
    async def _dependency(
        ctx: AuthenticatedTenantContext = Depends(get_authenticated_tenant_context),
    ) -> AuthenticatedTenantContext:
        if ctx.role not in allowed_roles:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Insufficient role permissions for tenant resource",
            )
        return ctx

    return _dependency