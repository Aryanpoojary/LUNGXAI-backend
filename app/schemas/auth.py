from typing import Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    SecretStr,
    field_validator,
    model_validator,
)

from app.auth.password_policy import validate_password_strength


class RefreshRequest(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
        json_schema_extra={
            "examples": [{"refresh_token": "<refresh-token-from-login>"}]
        },
    )

    refresh_token: SecretStr = Field(min_length=1)


class PasswordChangeRequest(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
        json_schema_extra={
            "examples": [
                {
                    "current_password": "Example-Current1!",
                    "new_password": "Example-New-Password2!",
                }
            ]
        },
    )

    current_password: SecretStr = Field(min_length=1, max_length=72)
    new_password: SecretStr = Field(min_length=12, max_length=72)

    @field_validator("new_password")
    @classmethod
    def validate_new_password(cls, value: SecretStr) -> SecretStr:
        validate_password_strength(value.get_secret_value())
        return value

    @model_validator(mode="after")
    def prevent_reusing_current_password(self) -> "PasswordChangeRequest":
        if (
            self.current_password.get_secret_value()
            == self.new_password.get_secret_value()
        ):
            raise ValueError("New password must differ from the current password")
        return self


class TokenResponse(BaseModel):
    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "access_token": "<access-token>",
                    "refresh_token": "<refresh-token>",
                    "expires_in": 1800,
                    "token_type": "bearer",
                }
            ]
        }
    )

    access_token: str
    refresh_token: str
    expires_in: int = Field(gt=0)
    token_type: Literal["bearer"] = "bearer"
