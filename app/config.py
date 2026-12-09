from functools import lru_cache
import json
from pathlib import Path
from typing import Any, Literal, Self

from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy.engine import make_url

from app.utils.constants import DEFAULT_CORS_ORIGINS, DEFAULT_LOG_LEVEL


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    app_name: str = "LungXAI API"
    app_version: str = Field(
        default="0.0.0+local",
        validation_alias="APP_VERSION",
        min_length=1,
        max_length=64,
    )
    ai_model_version: str = Field(
        default="unknown",
        validation_alias="AI_MODEL_VERSION",
        min_length=1,
        max_length=64,
    )
    environment: Literal["development", "test", "staging", "production"] = "development"
    debug: bool = False
    log_level: str = DEFAULT_LOG_LEVEL
    database_url: SecretStr = Field(validation_alias="DATABASE_URL")
    database_echo: bool = False
    database_pool_size: int = Field(default=10, ge=1)
    database_max_overflow: int = Field(default=20, ge=0)
    jwt_secret_key: SecretStr = Field(validation_alias="JWT_SECRET_KEY")
    jwt_access_token_expire_minutes: int = Field(default=30, ge=1, le=1440)
    jwt_refresh_token_expire_days: int = Field(default=14, ge=1, le=90)
    gradcam_allowed_hosts: str = ""
    cors_origins: list[str] = Field(default_factory=lambda: list(DEFAULT_CORS_ORIGINS))
    cors_allow_credentials: bool = True

    @field_validator("database_url")
    @classmethod
    def validate_database_url(cls, value: SecretStr) -> SecretStr:
        database_url = make_url(value.get_secret_value())
        if database_url.get_backend_name() != "postgresql" or database_url.get_driver_name() != "asyncpg":
            raise ValueError("DATABASE_URL must use the postgresql+asyncpg driver")
        return value

    @field_validator("jwt_secret_key")
    @classmethod
    def validate_jwt_secret_key(cls, value: SecretStr) -> SecretStr:
        secret = value.get_secret_value()
        if len(secret.encode("utf-8")) < 32 or secret.casefold().startswith("replace-"):
            raise ValueError("JWT_SECRET_KEY must be a locally generated secret of at least 32 bytes")
        return value

    @field_validator("log_level")
    @classmethod
    def normalize_log_level(cls, value: str) -> str:
        normalized = value.upper()
        if normalized not in {"CRITICAL", "ERROR", "WARNING", "INFO", "DEBUG"}:
            raise ValueError("LOG_LEVEL must be CRITICAL, ERROR, WARNING, INFO, or DEBUG")
        return normalized

    @field_validator("gradcam_allowed_hosts")
    @classmethod
    def normalize_gradcam_allowed_hosts(cls, value: str) -> str:
        normalized_hosts = set()
        for host in value.split(","):
            host = host.strip().rstrip(".")
            if not host:
                continue
            if any(character in host for character in "/:@?#*"):
                raise ValueError("GRADCAM_ALLOWED_HOSTS must contain hostnames only")
            try:
                normalized_hosts.add(host.encode("idna").decode("ascii").lower())
            except UnicodeError as exc:
                raise ValueError("GRADCAM_ALLOWED_HOSTS contains an invalid hostname") from exc
        return ",".join(sorted(normalized_hosts))

    @model_validator(mode="after")
    def validate_cors_configuration(self) -> Self:
        if self.cors_allow_credentials and "*" in self.cors_origins:
            raise ValueError("CORS_ORIGINS cannot contain '*' when credentials are enabled")
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()


@lru_cache
def get_model_config() -> dict[str, Any]:
    config_path = Path(__file__).resolve().parent.parent / "weights" / "model_config.json"
    with config_path.open("r", encoding="utf-8") as f:
        return json.load(f)
