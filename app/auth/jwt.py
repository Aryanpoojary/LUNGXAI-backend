from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Final
from uuid import UUID, uuid4

import jwt

from app.config import get_settings
from app.models.user import UserRole

JWT_ALGORITHM: Final[str] = "HS256"
JWT_ISSUER: Final[str] = "lungxai-api"
JWT_AUDIENCE: Final[str] = "lungxai-client"
_REQUIRED_CLAIMS: Final[list[str]] = [
    "aud",
    "exp",
    "iat",
    "iss",
    "jti",
    "nbf",
    "role",
    "sub",
    "token_type",
    "ver",
]


@dataclass(frozen=True, slots=True)
class AccessTokenClaims:
    subject: UUID
    role: UserRole
    token_version: int


@dataclass(frozen=True, slots=True)
class RefreshTokenClaims:
    subject: UUID
    role: UserRole
    token_version: int
    token_id: UUID
    family_id: UUID


@dataclass(frozen=True, slots=True)
class IssuedRefreshToken:
    encoded_token: str
    token_id: UUID
    family_id: UUID
    expires_at: datetime


def _create_payload(
    subject: UUID | str,
    role: UserRole | str,
    token_version: int,
    token_type: str,
    expires_delta: timedelta,
    *,
    family_id: UUID | None = None,
) -> tuple[dict[str, object], UUID, datetime]:
    try:
        normalized_subject = UUID(str(subject))
        normalized_role = UserRole(role)
    except (TypeError, ValueError) as exc:
        raise ValueError("Token subject or role is invalid") from exc
    if type(token_version) is not int or token_version < 0:
        raise ValueError("Token version must be a non-negative integer")

    issued_at = datetime.now(UTC)
    expires_at = issued_at + expires_delta
    if expires_at <= issued_at:
        raise ValueError("Token expiry must be in the future")

    token_id = uuid4()
    payload: dict[str, object] = {
        "aud": JWT_AUDIENCE,
        "exp": expires_at,
        "iat": issued_at,
        "iss": JWT_ISSUER,
        "jti": str(token_id),
        "nbf": issued_at,
        "role": normalized_role.value,
        "sub": str(normalized_subject),
        "token_type": token_type,
        "ver": token_version,
    }
    if family_id is not None:
        payload["family_id"] = str(family_id)
    return payload, token_id, expires_at


def create_access_token(
    subject: UUID | str,
    role: UserRole | str,
    expires_delta: timedelta | None = None,
    *,
    token_version: int,
) -> str:
    settings = get_settings()
    payload, _, _ = _create_payload(
        subject,
        role,
        token_version,
        "access",
        expires_delta
        if expires_delta is not None
        else timedelta(minutes=settings.jwt_access_token_expire_minutes),
    )
    return jwt.encode(
        payload,
        settings.jwt_secret_key.get_secret_value(),
        algorithm=JWT_ALGORITHM,
    )


def create_refresh_token(
    subject: UUID | str,
    role: UserRole | str,
    token_version: int,
    family_id: UUID,
) -> IssuedRefreshToken:
    settings = get_settings()
    payload, token_id, expires_at = _create_payload(
        subject,
        role,
        token_version,
        "refresh",
        timedelta(days=settings.jwt_refresh_token_expire_days),
        family_id=family_id,
    )
    encoded_token = jwt.encode(
        payload,
        settings.jwt_secret_key.get_secret_value(),
        algorithm=JWT_ALGORITHM,
    )
    return IssuedRefreshToken(
        encoded_token=encoded_token,
        token_id=token_id,
        family_id=family_id,
        expires_at=expires_at,
    )


def _decode_token(
    token: str,
    expected_type: str,
) -> tuple[UUID, UserRole, int, UUID, UUID | None]:
    settings = get_settings()
    required_claims = _REQUIRED_CLAIMS
    if expected_type == "refresh":
        required_claims = _REQUIRED_CLAIMS + ["family_id"]
    payload = jwt.decode(
        token,
        settings.jwt_secret_key.get_secret_value(),
        algorithms=[JWT_ALGORITHM],
        audience=JWT_AUDIENCE,
        issuer=JWT_ISSUER,
        options={"require": required_claims},
    )
    if payload.get("token_type") != expected_type:
        raise jwt.InvalidTokenError("Invalid token type")

    try:
        subject = UUID(payload["sub"])
        role = UserRole(payload["role"])
        token_version = payload["ver"]
        token_id = UUID(payload["jti"])
    except (KeyError, TypeError, ValueError) as exc:
        raise jwt.InvalidTokenError("Invalid token claims") from exc

    if type(token_version) is not int or token_version < 0:
        raise jwt.InvalidTokenError("Invalid token version")

    family_id = None
    if expected_type == "refresh":
        try:
            family_id = UUID(payload["family_id"])
        except (KeyError, TypeError, ValueError) as exc:
            raise jwt.InvalidTokenError("Invalid refresh-token family") from exc
    return subject, role, token_version, token_id, family_id


def decode_access_token(token: str) -> AccessTokenClaims:
    subject, role, token_version, _, _ = _decode_token(token, "access")
    return AccessTokenClaims(
        subject=subject,
        role=role,
        token_version=token_version,
    )


def decode_refresh_token(token: str) -> RefreshTokenClaims:
    subject, role, token_version, token_id, family_id = _decode_token(
        token,
        "refresh",
    )
    if family_id is None:
        raise jwt.InvalidTokenError("Invalid refresh-token family")
    return RefreshTokenClaims(
        subject=subject,
        role=role,
        token_version=token_version,
        token_id=token_id,
        family_id=family_id,
    )
