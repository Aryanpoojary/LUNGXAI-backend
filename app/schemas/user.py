from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, EmailStr, Field, SecretStr, field_validator

from app.auth.password_policy import validate_password_strength


class UserCreate(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
        json_schema_extra={
            "examples": [
                {
                    "full_name": "Alex Morgan",
                    "email": "alex.morgan@example.com",
                    "password": "Example-Password1!",
                }
            ]
        },
    )

    full_name: str = Field(min_length=1, max_length=255)
    email: EmailStr
    password: SecretStr = Field(min_length=6, max_length=72)

    @field_validator("full_name")
    @classmethod
    def normalize_full_name(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized:
            raise ValueError("Full name must not be blank")
        return normalized


class UserUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    full_name: str | None = Field(default=None, min_length=1, max_length=255)
    email: EmailStr | None = None
    phone: str | None = Field(default=None, max_length=50)
    institution: str | None = Field(default=None, max_length=255)
    license_no: str | None = Field(default=None, max_length=100)
    specialty: str | None = Field(default=None, max_length=255)
    experience_years: str | None = Field(default=None, max_length=100)
    bio: str | None = None
    avatar_url: str | None = None


class UserRead(BaseModel):
    model_config = ConfigDict(
        from_attributes=True,
        json_schema_extra={
            "examples": [
                {
                    "id": "550e8400-e29b-41d4-a716-446655440010",
                    "full_name": "Alex Morgan",
                    "email": "alex.morgan@example.com",
                    "role": "Doctor",
                    "is_active": True,
                    "created_at": "2026-12-01T10:00:00Z",
                    "updated_at": "2026-12-01T10:00:00Z",
                }
            ]
        },
    )

    id: UUID
    full_name: str
    email: EmailStr
    role: str
    is_active: bool
    phone: str | None = None
    institution: str | None = None
    license_no: str | None = None
    specialty: str | None = None
    experience_years: str | None = None
    bio: str | None = None
    avatar_url: str | None = None
    created_at: datetime
    updated_at: datetime
