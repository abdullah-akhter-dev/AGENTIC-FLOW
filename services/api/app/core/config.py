from enum import StrEnum
from functools import lru_cache

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class AppEnvironment(StrEnum):
    DEVELOPMENT = "development"
    STAGING = "staging"
    PRODUCTION = "production"
    TEST = "test"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="forbid",
        strict=False,
    )

    app_env: AppEnvironment = Field(default=AppEnvironment.DEVELOPMENT)
    database_url: SecretStr
    db_pool_min_size: int = Field(default=2, ge=1, le=50)
    db_pool_max_size: int = Field(default=10, ge=2, le=100)
    db_connect_timeout_seconds: float = Field(default=5.0, gt=0.0, le=30.0)
    db_command_timeout_seconds: float = Field(default=10.0, gt=0.0, le=60.0)

    groq_api_key: SecretStr = Field(default=SecretStr(""))
    openai_api_key: SecretStr = Field(default=SecretStr(""))
    stripe_secret_key: SecretStr = Field(default=SecretStr(""))
    stripe_webhook_secret: SecretStr = Field(default=SecretStr(""))
    stripe_webhook_tolerance_seconds: int = Field(default=300, ge=30, le=900)

    default_free_monthly_token_limit: int = Field(default=100_000, gt=0)
    max_estimated_tokens_per_request: int = Field(default=8_192, gt=0)
    semantic_cache_similarity_threshold: float = Field(default=0.92, gt=0.5, le=1.0)
    outbox_lease_seconds: int = Field(default=120, ge=15, le=900)
    outbox_max_backoff_seconds: int = Field(default=300, ge=10, le=3600)

    llm_connect_timeout_seconds: float = Field(default=4.0, gt=0.0, le=30.0)
    llm_read_timeout_seconds: float = Field(default=20.0, gt=0.0, le=120.0)
    llm_max_retries: int = Field(default=2, ge=0, le=5)

    @field_validator("app_env", mode="before")
    @classmethod
    def normalize_app_env(cls, value: object) -> object:
        if isinstance(value, str):
            return value.strip().lower()
        return value


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()  # type: ignore[call-arg]