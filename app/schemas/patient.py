import re
from datetime import datetime
from typing import Literal, Self
from uuid import UUID

from pydantic import (
    BaseModel,
    ConfigDict,
    EmailStr,
    Field,
    field_validator,
    model_validator,
)

PatientGender = Literal["Male", "Female", "Other"]
PatientSortField = Literal[
    "created_at",
    "updated_at",
    "name",
    "patient_id",
    "gender",
    "age",
]
PatientSortOrder = Literal["asc", "desc"]


def _validate_phone(value: str | None) -> str | None:
    if value is None:
        return None
    digits = sum(character.isdigit() for character in value)
    if not re.fullmatch(r"[+\d][\d\s()-]{6,31}", value) or digits < 7:
        raise ValueError("Phone must contain at least 7 digits and valid separators")
    return value


def _normalize_gender(value: object) -> object:
    return value.strip().title() if isinstance(value, str) else value


class PatientCreate(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
        str_strip_whitespace=True,
        json_schema_extra={
            "examples": [
                {
                    "patient_id": "P-10042",
                    "name": "Alex Morgan",
                    "age": 52,
                    "gender": "Other",
                    "phone": "+1 555 010 2040",
                    "email": "alex.morgan@example.com",
                    "address": "100 Example Street",
                }
            ]
        },
    )

    patient_id: str = Field(min_length=1, max_length=64)
    name: str = Field(min_length=1, max_length=255)
    age: int = Field(ge=0, le=130, strict=True)
    gender: PatientGender
    phone: str | None = Field(default=None, max_length=32)
    email: EmailStr | None = None
    address: str | None = Field(default=None, max_length=1000)

    @field_validator("phone")
    @classmethod
    def validate_phone(cls, value: str | None) -> str | None:
        return _validate_phone(value)

    @field_validator("gender", mode="before")
    @classmethod
    def normalize_gender(cls, value: object) -> object:
        return _normalize_gender(value)


class PatientUpdate(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
        str_strip_whitespace=True,
        json_schema_extra={
            "examples": [{"age": 53, "phone": "+1 555 010 2040"}]
        },
    )

    patient_id: str | None = Field(default=None, min_length=1, max_length=64)
    name: str | None = Field(default=None, min_length=1, max_length=255)
    age: int | None = Field(default=None, ge=0, le=130, strict=True)
    gender: PatientGender | None = None
    phone: str | None = Field(default=None, max_length=32)
    email: EmailStr | None = None
    address: str | None = Field(default=None, max_length=1000)

    @field_validator("phone")
    @classmethod
    def validate_phone(cls, value: str | None) -> str | None:
        return _validate_phone(value)

    @field_validator("gender", mode="before")
    @classmethod
    def normalize_gender(cls, value: object) -> object:
        return _normalize_gender(value)

    @model_validator(mode="after")
    def validate_update_fields(self) -> Self:
        if not self.model_fields_set:
            raise ValueError("At least one field must be provided")
        for field_name in ("patient_id", "name", "age", "gender"):
            if field_name in self.model_fields_set and getattr(self, field_name) is None:
                raise ValueError(f"{field_name} cannot be null")
        return self


class PatientRead(BaseModel):
    model_config = ConfigDict(
        from_attributes=True,
        json_schema_extra={
            "examples": [
                {
                    "id": "550e8400-e29b-41d4-a716-446655440000",
                    "patient_id": "P-10042",
                    "name": "Alex Morgan",
                    "age": 52,
                    "gender": "Other",
                    "phone": "+1 555 010 2040",
                    "email": "alex.morgan@example.com",
                    "address": "100 Example Street",
                    "created_at": "2026-12-01T10:00:00Z",
                    "updated_at": "2026-12-01T10:00:00Z",
                }
            ]
        },
    )

    id: UUID
    patient_id: str
    name: str
    age: int
    gender: str
    phone: str | None
    email: EmailStr | None
    address: str | None
    created_at: datetime
    updated_at: datetime


class PatientListResponse(BaseModel):
    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "items": [
                        {
                            "id": "550e8400-e29b-41d4-a716-446655440000",
                            "patient_id": "P-10042",
                            "name": "Alex Morgan",
                            "age": 52,
                            "gender": "Other",
                            "phone": "+1 555 010 2040",
                            "email": "alex.morgan@example.com",
                            "address": "100 Example Street",
                            "created_at": "2026-12-01T10:00:00Z",
                            "updated_at": "2026-12-01T10:00:00Z",
                        }
                    ],
                    "total": 1,
                    "page": 1,
                    "page_size": 20,
                    "total_pages": 1,
                }
            ]
        }
    )

    items: list[PatientRead]
    total: int = Field(ge=0)
    page: int = Field(ge=1)
    page_size: int = Field(ge=1, le=100)
    total_pages: int = Field(ge=0)
