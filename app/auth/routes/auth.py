from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.security import OAuth2PasswordRequestForm
from jwt import ExpiredSignatureError, InvalidTokenError
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.openapi import (
    endpoint_description,
    error_response,
    request_body_example,
)
from app.api.audit_context import audit_context_from_request
from app.auth.dependencies import get_current_active_user
from app.auth.jwt import decode_refresh_token
from app.auth.services.auth_service import (
    EmailAlreadyRegisteredError,
    LoginRateLimitExceeded,
    PasswordRecentlyUsedError,
    authenticate_user,
    change_user_password,
    create_token_pair,
    create_user,
    logout_user,
    rotate_refresh_token,
)
from app.database.session import get_db
from app.models.user import User, UserRole
from app.schemas.auth import PasswordChangeRequest, RefreshRequest, TokenResponse
from app.schemas.user import UserCreate, UserRead, UserUpdate

router = APIRouter(prefix="/auth", tags=["auth"])


@router.post(
    "/register",
    response_model=UserRead,
    status_code=status.HTTP_201_CREATED,
    summary="Register an account",
)
async def register(
    payload: UserCreate,
    db: Annotated[AsyncSession, Depends(get_db)],
) -> User:
    try:
        return await create_user(db, payload, UserRole.DOCTOR)
    except EmailAlreadyRegisteredError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="An account with this email already exists",
        ) from exc


@router.post(
    "/login",
    response_model=TokenResponse,
    summary="Log in",
    description=endpoint_description(
        "Exchange an email and password for access and refresh tokens.",
        "POST /auth/login with form fields username=alex.morgan@example.com and password=Example-Password1!",
        '{"access_token":"<access-token>","refresh_token":"<refresh-token>","expires_in":1800,"token_type":"bearer"}',
        [
            "401 Unauthorized — credentials are invalid.",
            "429 Too Many Requests — this source is temporarily blocked after repeated failed logins.",
            "422 Unprocessable Entity — form fields are missing or invalid.",
        ],
        ["200 OK", "401 Unauthorized", "429 Too Many Requests", "422 Unprocessable Entity"],
        authorization_requirements="No authentication required; valid email and password form fields are required.",
    ),
    responses={
        status.HTTP_401_UNAUTHORIZED: error_response(
            "Authentication failed",
            "Incorrect email or password",
        ),
        status.HTTP_429_TOO_MANY_REQUESTS: {
            **error_response(
                "Login temporarily rate limited",
                "Too many unsuccessful login attempts. Try again later.",
            ),
            "headers": {
                "Retry-After": {
                    "description": "Seconds until login attempts may resume.",
                    "schema": {"type": "integer"},
                }
            },
        },
        422: error_response(
            "Request validation failed",
            "Username and password are required",
        ),
    },
    openapi_extra=request_body_example(
        "application/x-www-form-urlencoded",
        "Example password login",
        {
            "username": "alex.morgan@example.com",
            "password": "Example-Password1!",
        },
    ),
)
async def login(
    form_data: Annotated[OAuth2PasswordRequestForm, Depends()],
    db: Annotated[AsyncSession, Depends(get_db)],
    request: Request,
) -> TokenResponse:
    audit_context = audit_context_from_request(request)
    try:
        user = await authenticate_user(
            db,
            form_data.username,
            form_data.password,
            source=audit_context.ip_address,
        )
    except LoginRateLimitExceeded as exc:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many unsuccessful login attempts. Try again later.",
            headers={"Retry-After": str(exc.retry_after_seconds)},
        ) from exc
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Incorrect email or password",
            headers={"WWW-Authenticate": "Bearer"},
        )
    tokens = await create_token_pair(
        db,
        user,
        audit_context,
    )
    return TokenResponse(
        access_token=tokens.access_token,
        refresh_token=tokens.refresh_token,
        expires_in=tokens.expires_in,
    )


@router.post(
    "/refresh",
    response_model=TokenResponse,
    summary="Refresh an access token",
    description=endpoint_description(
        "Rotate a refresh token and return a new access and refresh token pair.",
        '{"refresh_token":"<refresh-token-from-login>"}',
        '{"access_token":"<new-access-token>","refresh_token":"<new-refresh-token>","expires_in":1800,"token_type":"bearer"}',
        [
            "401 Unauthorized — refresh token is expired, invalid, or revoked.",
            "422 Unprocessable Entity — request body is invalid.",
        ],
        ["200 OK", "401 Unauthorized", "422 Unprocessable Entity"],
        authorization_requirements="No bearer access token is required; a valid refresh token is required in the request body.",
    ),
    responses={
        status.HTTP_401_UNAUTHORIZED: error_response(
            "Refresh token rejected",
            "Invalid or revoked refresh token",
        ),
        422: error_response(
            "Request validation failed",
            "refresh_token is required",
        ),
    },
    openapi_extra=request_body_example(
        "application/json",
        "Example refresh request",
        {"refresh_token": "<refresh-token-from-login>"},
    ),
)
async def refresh(
    payload: RefreshRequest,
    db: Annotated[AsyncSession, Depends(get_db)],
) -> TokenResponse:
    try:
        claims = decode_refresh_token(payload.refresh_token.get_secret_value())
    except ExpiredSignatureError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Refresh token has expired",
            headers={"WWW-Authenticate": "Bearer"},
        ) from exc
    except InvalidTokenError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid refresh token",
            headers={"WWW-Authenticate": "Bearer"},
        ) from exc

    tokens = await rotate_refresh_token(db, claims)
    if tokens is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or revoked refresh token",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return TokenResponse(
        access_token=tokens.access_token,
        refresh_token=tokens.refresh_token,
        expires_in=tokens.expires_in,
    )


@router.post(
    "/password/change",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Change the current password",
    description=endpoint_description(
        "Change the authenticated user's password and invalidate existing sessions.",
        '{"current_password":"Example-Current1!","new_password":"Example-New-Password2!"}',
        "No response body.",
        [
            "400 Bad Request — current password is incorrect.",
            "400 Bad Request — new password was used recently.",
            "401 Unauthorized — access token is missing or invalid.",
            "403 Forbidden — account is inactive.",
            "422 Unprocessable Entity — passwords fail validation.",
        ],
        ["204 No Content", "400 Bad Request", "401 Unauthorized", "403 Forbidden", "422 Unprocessable Entity"],
        authorization_requirements="Requires a valid bearer access token for the active authenticated user.",
    ),
    responses={
        status.HTTP_204_NO_CONTENT: {"description": "Password changed; no response body."},
        status.HTTP_400_BAD_REQUEST: error_response(
            "Password change rejected",
            "Current password is incorrect or the new password was used recently",
        ),
        status.HTTP_401_UNAUTHORIZED: error_response(
            "Authentication required",
            "Could not validate credentials",
        ),
        status.HTTP_403_FORBIDDEN: error_response(
            "Account is inactive",
            "Inactive user",
        ),
        422: error_response(
            "Request validation failed",
            "Password does not meet the password policy",
        ),
    },
    openapi_extra=request_body_example(
        "application/json",
        "Example password change",
        {
            "current_password": "Example-Current1!",
            "new_password": "Example-New-Password2!",
        },
    ),
)
async def change_password(
    payload: PasswordChangeRequest,
    current_user: Annotated[User, Depends(get_current_active_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> None:
    try:
        changed = await change_user_password(
            db,
            current_user,
            payload.current_password.get_secret_value(),
            payload.new_password.get_secret_value(),
        )
    except PasswordRecentlyUsedError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="New password was used recently",
        ) from exc
    if not changed:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Current password is incorrect",
        )
    return None


@router.post(
    "/logout",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Log out",
    description=endpoint_description(
        "Revoke the authenticated user's refresh sessions and invalidate access tokens.",
        "POST /auth/logout with an Authorization: Bearer <access-token> header.",
        "No response body.",
        [
            "401 Unauthorized — access token is missing or invalid.",
            "403 Forbidden — account is inactive.",
        ],
        ["204 No Content", "401 Unauthorized", "403 Forbidden"],
        authorization_requirements="Requires a valid bearer access token for the active authenticated user.",
    ),
    responses={
        status.HTTP_204_NO_CONTENT: {"description": "Sessions revoked; no response body."},
        status.HTTP_401_UNAUTHORIZED: error_response(
            "Authentication required",
            "Could not validate credentials",
        ),
        status.HTTP_403_FORBIDDEN: error_response(
            "Account is inactive",
            "Inactive user",
        ),
    },
)
async def logout(
    current_user: Annotated[User, Depends(get_current_active_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
    request: Request,
) -> None:
    await logout_user(
        db,
        current_user,
        audit_context_from_request(request),
    )


@router.get(
    "/me",
    response_model=UserRead,
    summary="Get the current user",
    description=endpoint_description(
        "Return the profile for the authenticated active user.",
        "GET /auth/me with an Authorization: Bearer <access-token> header.",
        '{"id":"550e8400-e29b-41d4-a716-446655440010","full_name":"Alex Morgan","email":"alex.morgan@example.com","role":"Doctor","is_active":true,"created_at":"2026-12-01T10:00:00Z","updated_at":"2026-12-01T10:00:00Z"}',
        [
            "401 Unauthorized — access token is missing or invalid.",
            "403 Forbidden — account is inactive.",
        ],
        ["200 OK", "401 Unauthorized", "403 Forbidden"],
        authorization_requirements="Requires a valid bearer access token for the active authenticated user.",
    ),
    responses={
        status.HTTP_401_UNAUTHORIZED: error_response(
            "Authentication required",
            "Could not validate credentials",
        ),
        status.HTTP_403_FORBIDDEN: error_response(
            "Account is inactive",
            "Inactive user",
        ),
    },
)
async def read_current_user(
    current_user: Annotated[User, Depends(get_current_active_user)],
) -> UserRead:
    return UserRead.model_validate(current_user)


@router.patch(
    "/me",
    response_model=UserRead,
    summary="Update the current user",
)
async def update_current_user(
    payload: UserUpdate,
    db: Annotated[AsyncSession, Depends(get_db)],
    current_user: Annotated[User, Depends(get_current_active_user)],
) -> UserRead:
    if payload.full_name is not None:
        current_user.full_name = payload.full_name
    if payload.email is not None:
        current_user.email = payload.email.strip().lower()
    for field in ("phone", "institution", "license_no", "specialty", "experience_years", "bio", "avatar_url"):
        val = getattr(payload, field)
        if val is not None:
            setattr(current_user, field, val)
    await db.commit()
    await db.refresh(current_user)
    return UserRead.model_validate(current_user)
