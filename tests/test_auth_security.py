import os
import unittest
from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock, patch
from uuid import uuid4

import jwt
from fastapi import HTTPException
from fastapi.security import OAuth2PasswordRequestForm
from sqlalchemy.dialects import postgresql
from starlette.requests import Request

from app.auth.dependencies import get_current_user
from app.auth.jwt import (
    JWT_ALGORITHM,
    JWT_AUDIENCE,
    JWT_ISSUER,
    create_access_token,
    create_refresh_token,
    decode_access_token,
    decode_refresh_token,
)
from app.auth.password_policy import validate_password_strength
from app.auth.routes.auth import change_password, login, router
from app.auth.security import hash_password, verify_password
from app.auth.services.auth_service import (
    LoginRateLimitExceeded,
    PasswordRecentlyUsedError,
    _normalize_email,
    authenticate_user,
    change_user_password,
    create_token_pair,
    logout_user,
    rotate_refresh_token,
)
from app.config import get_settings
from app.models.auth_security import LoginAttemptBucket, PasswordHistory
from app.models.refresh_token import RefreshTokenSession
from app.models.user import User, UserRole
from app.schemas.user import UserCreate
from app.schemas.auth import PasswordChangeRequest


class _FakeSession:
    def __init__(
        self,
        refresh_session: RefreshTokenSession | None,
        user: User,
        password_history: list[PasswordHistory] | None = None,
    ) -> None:
        self.refresh_session = refresh_session
        self.user = user
        self.password_history = password_history or []
        self.commits = 0
        self.statements = []
        self.added = []
        self.deleted = []

    async def scalar(self, statement: object) -> object | None:
        if "FROM users" in str(statement):
            return self.user
        return self.refresh_session

    async def scalars(self, _statement: object) -> "_FakeScalars":
        return _FakeScalars(self.password_history)

    async def get(self, _model: type[User], user_id: object) -> User | None:
        return self.user if self.user.id == user_id else None

    async def execute(self, statement: object) -> None:
        self.statements.append(statement)

    def add(self, instance: object) -> None:
        self.added.append(instance)

    async def delete(self, instance: object) -> None:
        self.deleted.append(instance)

    async def commit(self) -> None:
        self.commits += 1


class _FakeScalars:
    def __init__(self, values: list[PasswordHistory]) -> None:
        self.values = values

    def all(self) -> list[PasswordHistory]:
        return self.values


class _LoginSession:
    def __init__(
        self,
        user: User | None,
        blocked_until: datetime | None = None,
    ) -> None:
        self.user = user
        self.blocked_until = blocked_until
        self.scalar_calls = 0
        self.statements = []
        self.commits = 0

    async def scalar(self, _statement: object) -> object | None:
        self.scalar_calls += 1
        return self.blocked_until if self.scalar_calls == 1 else self.user

    async def execute(self, statement: object) -> None:
        self.statements.append(statement)

    async def commit(self) -> None:
        self.commits += 1


class AuthSecurityTests(unittest.IsolatedAsyncioTestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.environment = patch.dict(
            os.environ,
            {
                "DATABASE_URL": "postgresql+asyncpg://review:review@localhost/review",
                "JWT_SECRET_KEY": "unit-test-secret-key-that-is-at-least-32-bytes",
            },
        )
        cls.environment.start()
        get_settings.cache_clear()

    @classmethod
    def tearDownClass(cls) -> None:
        get_settings.cache_clear()
        cls.environment.stop()

    def test_tokens_are_type_bound_and_claims_are_validated(self) -> None:
        user_id, family_id = uuid4(), uuid4()
        access_token = create_access_token(
            user_id,
            UserRole.DOCTOR,
            token_version=3,
        )
        refresh_token = create_refresh_token(
            user_id,
            UserRole.DOCTOR,
            3,
            family_id,
        )

        access_claims = decode_access_token(access_token)
        refresh_claims = decode_refresh_token(refresh_token.encoded_token)
        self.assertEqual(access_claims.token_version, 3)
        self.assertEqual(refresh_claims.family_id, family_id)
        self.assertEqual(refresh_claims.token_id, refresh_token.token_id)
        with self.assertRaises(jwt.InvalidTokenError):
            decode_access_token(refresh_token.encoded_token)

    async def test_expired_access_token_returns_401(self) -> None:
        now = datetime.now(UTC)
        token = jwt.encode(
            {
                "aud": JWT_AUDIENCE,
                "exp": now - timedelta(seconds=1),
                "iat": now - timedelta(minutes=2),
                "iss": JWT_ISSUER,
                "jti": str(uuid4()),
                "nbf": now - timedelta(minutes=2),
                "role": UserRole.DOCTOR.value,
                "sub": str(uuid4()),
                "token_type": "access",
                "ver": 0,
            },
            get_settings().jwt_secret_key.get_secret_value(),
            algorithm=JWT_ALGORITHM,
        )

        with self.assertRaises(HTTPException) as raised:
            await get_current_user(token, _FakeDependencySession())
        self.assertEqual(raised.exception.status_code, 401)
        self.assertEqual(raised.exception.detail, "Access token has expired")

    async def test_refresh_rotation_rejects_reuse_and_revokes_family(self) -> None:
        user_id, family_id = uuid4(), uuid4()
        user = User(
            id=user_id,
            full_name="Test Doctor",
            email="doctor@example.com",
            password_hash="hash",
            role=UserRole.DOCTOR.value,
            token_version=0,
            is_active=True,
        )
        issued = create_refresh_token(
            user_id,
            UserRole.DOCTOR,
            0,
            family_id,
        )
        session = RefreshTokenSession(
            family_id=family_id,
            token_id=issued.token_id,
            user_id=user_id,
            expires_at=issued.expires_at,
        )
        claims = decode_refresh_token(issued.encoded_token)
        db = _FakeSession(session, user)

        rotated = await rotate_refresh_token(db, claims)
        self.assertIsNotNone(rotated)
        self.assertNotEqual(session.token_id, claims.token_id)
        self.assertIsNone(await rotate_refresh_token(db, claims))
        self.assertIsNotNone(session.revoked_at)
        self.assertEqual(db.commits, 2)

    async def test_login_persists_a_refresh_session(self) -> None:
        user = User(
            id=uuid4(),
            full_name="Test Doctor",
            email="doctor@example.com",
            password_hash="hash",
            role=UserRole.DOCTOR.value,
            token_version=0,
            is_active=True,
        )
        db = _FakeSession(None, user)

        tokens = await create_token_pair(db, user)

        self.assertTrue(tokens.access_token)
        claims = decode_refresh_token(tokens.refresh_token)
        self.assertEqual(len(db.added), 1)
        self.assertEqual(db.added[0].family_id, claims.family_id)
        self.assertEqual(db.added[0].token_id, claims.token_id)
        self.assertEqual(db.commits, 1)

    async def test_password_change_and_logout_revoke_sessions(self) -> None:
        user = User(
            id=uuid4(),
            full_name="Test Doctor",
            email="doctor@example.com",
            password_hash=hash_password("Current-Pass-123!"),
            role=UserRole.DOCTOR.value,
            token_version=0,
            is_active=True,
        )
        db = _FakeSession(None, user)

        changed = await change_user_password(
            db,
            user,
            "Current-Pass-123!",
            "New-Password-456!",
        )
        self.assertTrue(changed)
        self.assertTrue(verify_password("New-Password-456!", user.password_hash))
        self.assertEqual(user.token_version, 1)
        self.assertEqual(len(db.added), 1)
        self.assertTrue(
            verify_password(
                "Current-Pass-123!",
                db.added[0].password_hash,
            )
        )
        self.assertTrue(
            any(
                "refresh_token_sessions" in str(statement)
                and "revoked_at" in str(statement)
                for statement in db.statements
            )
        )

        db = _FakeSession(None, user)
        await logout_user(db, user)
        self.assertEqual(db.commits, 1)
        self.assertTrue(
            any("token_version" in str(statement) for statement in db.statements)
        )
        self.assertTrue(
            any(
                "refresh_token_sessions" in str(statement)
                and "revoked_at" in str(statement)
                for statement in db.statements
            )
        )

    async def test_password_history_rejects_a_recently_used_password(self) -> None:
        user = User(
            id=uuid4(),
            full_name="Test Doctor",
            email="doctor@example.com",
            password_hash=hash_password("Current-Pass-123!"),
            role=UserRole.DOCTOR.value,
            token_version=0,
            is_active=True,
        )
        previous_hash = hash_password("Previous-Pass-456!")
        history = PasswordHistory(user_id=user.id, password_hash=previous_hash)
        db = _FakeSession(None, user, [history])

        with self.assertRaises(PasswordRecentlyUsedError):
            await change_user_password(
                db,
                user,
                "Current-Pass-123!",
                "Previous-Pass-456!",
            )

        self.assertEqual(db.commits, 0)
        self.assertEqual(user.token_version, 0)
        self.assertEqual(db.added, [])

    async def test_failed_logins_are_throttled_by_hashed_account_and_source(self) -> None:
        user = User(
            id=uuid4(),
            full_name="Test Doctor",
            email="doctor@example.com",
            password_hash="stored-hash",
            role=UserRole.DOCTOR.value,
            is_active=True,
        )
        db = _LoginSession(user)

        with patch(
            "app.auth.services.auth_service.run_in_threadpool",
            new=AsyncMock(return_value=False),
        ):
            result = await authenticate_user(
                db,
                user.email,
                "wrong-password",
                source="203.0.113.12",
            )

        self.assertIsNone(result)
        self.assertEqual(db.commits, 1)
        self.assertEqual(len(db.statements), 3)
        for statement in db.statements[1:]:
            compiled = statement.compile(dialect=postgresql.dialect())
            self.assertIn("ON CONFLICT", str(compiled))
            self.assertNotIn(user.email, str(compiled.params.values()))
            self.assertNotIn("203.0.113.12", str(compiled.params.values()))

    async def test_active_login_lockout_returns_retry_after_without_password_check(self) -> None:
        blocked_until = datetime.now(UTC) + timedelta(minutes=2)
        db = _LoginSession(None, blocked_until=blocked_until)
        password_check = AsyncMock(return_value=False)

        with patch(
            "app.auth.services.auth_service.run_in_threadpool",
            new=password_check,
        ):
            with self.assertRaises(LoginRateLimitExceeded) as raised:
                await authenticate_user(
                    db,
                    "doctor@example.com",
                    "wrong-password",
                    source="203.0.113.12",
                )

        self.assertGreater(raised.exception.retry_after_seconds, 0)
        password_check.assert_not_awaited()
        self.assertEqual(db.statements, [])

    async def test_login_rate_limit_returns_429_and_retry_after(self) -> None:
        request = Request(
            {
                "type": "http",
                "method": "POST",
                "path": "/auth/login",
                "headers": [],
                "query_string": b"",
                "client": ("203.0.113.12", 12345),
            }
        )
        form_data = OAuth2PasswordRequestForm(
            username="doctor@example.com",
            password="wrong-password",
            scope="",
        )

        with patch(
            "app.auth.routes.auth.authenticate_user",
            side_effect=LoginRateLimitExceeded(42),
        ):
            with self.assertRaises(HTTPException) as raised:
                await login(form_data, _LoginSession(None), request)

        self.assertEqual(raised.exception.status_code, 429)
        self.assertEqual(raised.exception.headers["Retry-After"], "42")

    async def test_password_history_error_returns_clear_400(self) -> None:
        user = User(
            id=uuid4(),
            full_name="Test Doctor",
            email="doctor@example.com",
            password_hash="hash",
            role=UserRole.DOCTOR.value,
            is_active=True,
        )
        payload = PasswordChangeRequest(
            current_password="Current-Pass-123!",
            new_password="New-Passphrase-456!",
        )

        with patch(
            "app.auth.routes.auth.change_user_password",
            side_effect=PasswordRecentlyUsedError,
        ):
            with self.assertRaises(HTTPException) as raised:
                await change_password(payload, user, _LoginSession(None))

        self.assertEqual(raised.exception.status_code, 400)
        self.assertEqual(raised.exception.detail, "New password was used recently")

    def test_password_policy_and_email_normalization(self) -> None:
        self.assertEqual(
            validate_password_strength("Strong-Passphrase-25"),
            "Strong-Passphrase-25",
        )
        with self.assertRaises(ValueError):
            validate_password_strength("weakpassword")
        with self.assertRaises(ValueError):
            validate_password_strength("Weak-Passphrase-" + "é" * 30)
        self.assertEqual(
            _normalize_email("  Doctor.Name@Example.COM "),
            "doctor.name@example.com",
        )

    def test_account_schema_preserves_password_whitespace(self) -> None:
        password = "  Strong-Passphrase-25  "
        user = UserCreate(
            full_name=" Doctor Name ",
            email="Doctor.Name@Example.com",
            password=password,
        )
        self.assertEqual(user.full_name, "Doctor Name")
        self.assertEqual(user.password.get_secret_value(), password)

    def test_existing_auth_routes_keep_their_paths(self) -> None:
        routes = {route.path for route in router.routes}
        self.assertTrue({"/auth/register", "/auth/login", "/auth/me"} <= routes)
        self.assertTrue(
            {
                "/auth/refresh",
                "/auth/password/change",
                "/auth/logout",
            }
            <= routes
        )


class _FakeDependencySession:
    async def get(self, _model: type[User], _user_id: object) -> None:
        raise AssertionError("An expired token must be rejected before the DB lookup")


if __name__ == "__main__":
    unittest.main()
