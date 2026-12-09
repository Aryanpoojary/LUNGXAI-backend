import hashlib
import hmac
import math
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from uuid import uuid4

from fastapi.concurrency import run_in_threadpool
from sqlalchemy import case, delete, func, select, update
from sqlalchemy.dialects.postgresql import insert as postgres_insert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.jwt import (
    RefreshTokenClaims,
    create_access_token,
    create_refresh_token,
)
from app.auth.security import hash_password, verify_password
from app.config import get_settings
from app.models.auth_security import LoginAttemptBucket, PasswordHistory
from app.models.refresh_token import RefreshTokenSession
from app.models.user import User, UserRole
from app.schemas.user import UserCreate
from app.services.audit_service import (
    AuditAction,
    AuditContext,
    record_audit_log,
)

_DUMMY_PASSWORD_HASH = hash_password("not-a-real-user-password")
LOGIN_WINDOW = timedelta(minutes=15)
LOGIN_LOCKOUT = timedelta(minutes=15)
LOGIN_PAIR_FAILURE_LIMIT = 5
LOGIN_SOURCE_FAILURE_LIMIT = 30
LOGIN_BUCKET_RETENTION = timedelta(days=1)
PASSWORD_HISTORY_LIMIT = 5


@dataclass(frozen=True, slots=True)
class TokenPair:
    access_token: str
    refresh_token: str
    expires_in: int


class EmailAlreadyRegisteredError(Exception):
    """Raised when an account already exists for the submitted email."""


class LoginRateLimitExceeded(Exception):
    """Raised when failed login attempts temporarily block a source."""

    def __init__(self, retry_after_seconds: int) -> None:
        self.retry_after_seconds = retry_after_seconds
        super().__init__("Too many unsuccessful login attempts")


class PasswordRecentlyUsedError(Exception):
    """Raised when a new password matches one of the user's recent passwords."""


def _normalize_email(email: str) -> str:
    return email.strip().casefold()


def _login_bucket_hash(kind: str, value: str) -> str:
    secret = get_settings().jwt_secret_key.get_secret_value().encode("utf-8")
    return hmac.new(
        secret,
        f"{kind}:{value}".encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()


def _login_bucket_hashes(email: str, source: str | None) -> tuple[str, ...]:
    normalized_source = source.strip().casefold() if source and source.strip() else None
    pair = f"{_normalize_email(email)}\0{normalized_source or 'unknown'}"
    bucket_hashes = [_login_bucket_hash("email-source", pair)]
    if normalized_source is not None:
        bucket_hashes.append(_login_bucket_hash("source", normalized_source))
    return tuple(bucket_hashes)


async def _check_login_rate_limit(
    db: AsyncSession,
    bucket_hashes: tuple[str, ...],
    now: datetime,
) -> None:
    blocked_until = await db.scalar(
        select(func.max(LoginAttemptBucket.blocked_until)).where(
            LoginAttemptBucket.bucket_hash.in_(bucket_hashes),
            LoginAttemptBucket.blocked_until > now,
        )
    )
    if blocked_until is not None:
        retry_after = max(
            1,
            math.ceil((blocked_until - now).total_seconds()),
        )
        raise LoginRateLimitExceeded(retry_after)


def _record_failure_statement(
    bucket_hash: str,
    failure_limit: int,
    now: datetime,
):
    expired_window = LoginAttemptBucket.window_started_at <= now - LOGIN_WINDOW
    next_failure_count = case(
        (expired_window, 1),
        else_=LoginAttemptBucket.failure_count + 1,
    )
    statement = postgres_insert(LoginAttemptBucket).values(
        bucket_hash=bucket_hash,
        failure_count=1,
        window_started_at=now,
        last_attempt_at=now,
    )
    return statement.on_conflict_do_update(
        index_elements=[LoginAttemptBucket.bucket_hash],
        set_={
            "failure_count": next_failure_count,
            "window_started_at": case(
                (expired_window, now),
                else_=LoginAttemptBucket.window_started_at,
            ),
            "last_attempt_at": now,
            "blocked_until": case(
                (next_failure_count >= failure_limit, now + LOGIN_LOCKOUT),
                (expired_window, None),
                else_=LoginAttemptBucket.blocked_until,
            ),
        },
    )


async def _record_failed_login(
    db: AsyncSession,
    bucket_hashes: tuple[str, ...],
    now: datetime,
) -> None:
    await db.execute(
        delete(LoginAttemptBucket).where(
            LoginAttemptBucket.last_attempt_at < now - LOGIN_BUCKET_RETENTION
        )
    )
    await db.execute(
        _record_failure_statement(
            bucket_hashes[0],
            LOGIN_PAIR_FAILURE_LIMIT,
            now,
        )
    )
    if len(bucket_hashes) > 1:
        await db.execute(
            _record_failure_statement(
                bucket_hashes[1],
                LOGIN_SOURCE_FAILURE_LIMIT,
                now,
            )
        )
    await db.commit()


async def create_user(
    db: AsyncSession,
    user_data: UserCreate,
    role: UserRole,
) -> User:
    email = _normalize_email(str(user_data.email))
    existing_user_id = await db.scalar(select(User.id).where(User.email == email))
    if existing_user_id is not None:
        raise EmailAlreadyRegisteredError

    password = user_data.password.get_secret_value()
    password_hash = await run_in_threadpool(hash_password, password)
    user = User(
        full_name=user_data.full_name,
        email=email,
        password_hash=password_hash,
        role=role.value,
    )
    db.add(user)

    try:
        await db.commit()
    except IntegrityError as exc:
        await db.rollback()
        if getattr(exc.orig, "constraint_name", None) == "uq_users_email":
            raise EmailAlreadyRegisteredError from exc
        raise

    await db.refresh(user)
    return user


async def authenticate_user(
    db: AsyncSession,
    email: str,
    password: str,
    *,
    source: str | None = None,
) -> User | None:
    normalized_email = _normalize_email(email)
    now = datetime.now(UTC)
    bucket_hashes = _login_bucket_hashes(normalized_email, source)
    await _check_login_rate_limit(db, bucket_hashes, now)
    user = await db.scalar(select(User).where(User.email == normalized_email))
    password_hash = user.password_hash if user is not None else _DUMMY_PASSWORD_HASH
    password_is_valid = await run_in_threadpool(verify_password, password, password_hash)
    if user is None or not user.is_active or not password_is_valid:
        await _record_failed_login(db, bucket_hashes, now)
        return None
    await db.execute(
        delete(LoginAttemptBucket).where(
            LoginAttemptBucket.bucket_hash == bucket_hashes[0]
        )
    )
    return user


async def create_token_pair(
    db: AsyncSession,
    user: User,
    audit_context: AuditContext | None = None,
) -> TokenPair:
    now = datetime.now(UTC)
    await db.execute(
        delete(RefreshTokenSession).where(
            RefreshTokenSession.user_id == user.id,
            (RefreshTokenSession.expires_at <= now)
            | (RefreshTokenSession.revoked_at.is_not(None)),
        )
    )

    family_id = uuid4()
    refresh_token = create_refresh_token(
        user.id,
        user.role,
        user.token_version,
        family_id,
    )
    db.add(
        RefreshTokenSession(
            family_id=family_id,
            token_id=refresh_token.token_id,
            user_id=user.id,
            expires_at=refresh_token.expires_at,
        )
    )
    if audit_context is not None and user.role == UserRole.DOCTOR.value:
        await record_audit_log(
            db,
            doctor_id=user.id,
            action=AuditAction.DOCTOR_LOGIN,
            resource="session",
            resource_id=family_id,
            context=audit_context,
        )
    await db.commit()

    settings = get_settings()
    return TokenPair(
        access_token=create_access_token(
            user.id,
            user.role,
            token_version=user.token_version,
        ),
        refresh_token=refresh_token.encoded_token,
        expires_in=settings.jwt_access_token_expire_minutes * 60,
    )


async def rotate_refresh_token(
    db: AsyncSession,
    claims: RefreshTokenClaims,
) -> TokenPair | None:
    now = datetime.now(UTC)
    session = await db.scalar(
        select(RefreshTokenSession)
        .where(RefreshTokenSession.family_id == claims.family_id)
        .with_for_update()
    )
    if session is None or session.revoked_at is not None:
        return None

    if session.token_id != claims.token_id or session.user_id != claims.subject:
        session.revoked_at = now
        await db.commit()
        return None

    user = await db.get(User, claims.subject)
    if (
        session.expires_at <= now
        or user is None
        or not user.is_active
        or user.role != claims.role.value
        or user.token_version != claims.token_version
    ):
        session.revoked_at = now
        await db.commit()
        return None

    refresh_token = create_refresh_token(
        user.id,
        user.role,
        user.token_version,
        session.family_id,
    )
    session.token_id = refresh_token.token_id
    session.expires_at = refresh_token.expires_at
    await db.commit()

    settings = get_settings()
    return TokenPair(
        access_token=create_access_token(
            user.id,
            user.role,
            token_version=user.token_version,
        ),
        refresh_token=refresh_token.encoded_token,
        expires_in=settings.jwt_access_token_expire_minutes * 60,
    )


async def change_user_password(
    db: AsyncSession,
    user: User,
    current_password: str,
    new_password: str,
) -> bool:
    locked_user = await db.scalar(
        select(User).where(User.id == user.id).with_for_update()
    )
    if locked_user is None or not await run_in_threadpool(
        verify_password,
        current_password,
        locked_user.password_hash,
    ):
        return False

    history_result = await db.scalars(
        select(PasswordHistory)
        .where(PasswordHistory.user_id == locked_user.id)
        .order_by(PasswordHistory.created_at.desc())
        .limit(PASSWORD_HISTORY_LIMIT)
    )
    password_history = history_result.all()
    recent_hashes = [locked_user.password_hash] + [
        entry.password_hash for entry in password_history
    ]
    for previous_hash in recent_hashes:
        if await run_in_threadpool(verify_password, new_password, previous_hash):
            raise PasswordRecentlyUsedError

    new_password_hash = await run_in_threadpool(hash_password, new_password)
    now = datetime.now(UTC)
    if len(password_history) >= PASSWORD_HISTORY_LIMIT:
        await db.delete(password_history[-1])
    db.add(
        PasswordHistory(
            user_id=locked_user.id,
            password_hash=locked_user.password_hash,
        )
    )
    locked_user.password_hash = new_password_hash
    locked_user.token_version += 1
    await db.execute(
        update(RefreshTokenSession)
        .where(
            RefreshTokenSession.user_id == locked_user.id,
            RefreshTokenSession.revoked_at.is_(None),
        )
        .values(revoked_at=now)
    )
    await db.commit()
    return True


async def logout_user(
    db: AsyncSession,
    user: User,
    audit_context: AuditContext | None = None,
) -> None:
    now = datetime.now(UTC)
    await db.execute(
        update(User)
        .where(User.id == user.id)
        .values(token_version=User.token_version + 1)
    )
    await db.execute(
        update(RefreshTokenSession)
        .where(
            RefreshTokenSession.user_id == user.id,
            RefreshTokenSession.revoked_at.is_(None),
        )
        .values(revoked_at=now)
    )
    if audit_context is not None and user.role == UserRole.DOCTOR.value:
        await record_audit_log(
            db,
            doctor_id=user.id,
            action=AuditAction.DOCTOR_LOGOUT,
            resource="session",
            resource_id=None,
            context=audit_context,
        )
    await db.commit()
