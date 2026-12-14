from functools import lru_cache
from pathlib import Path
from urllib.parse import urlsplit

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=BACKEND_DIR / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
        hide_input_in_errors=True,
    )

    app_name: str = "AgeTech API"
    database_url: SecretStr
    cors_origins: list[str] = Field(default_factory=list)
    session_ttl_seconds: int = Field(default=604800, ge=300, le=2592000)
    admin_session_ttl_seconds: int = Field(default=3600, ge=300, le=28800)
    kakao_app_id: int | None = Field(default=None, gt=0)
    gemini_api_key: SecretStr | None = None
    gemini_ai_enabled: bool = False
    welfare_rag_enabled: bool = False
    data_retry_enabled: bool = False
    # Convert published recipes in the background at startup (deploy/compose.yaml).
    recipe_cache_warmup: bool = False
    # Swagger UI, ReDoc and /openapi.json; deploy/compose.yaml turns them off.
    api_docs_enabled: bool = True
    rag_embedding_url: str | None = None
    rag_embedding_token: SecretStr | None = Field(default=None, min_length=32)
    rag_embedding_timeout_seconds: float = Field(default=5, ge=1, le=15)

    @field_validator("rag_embedding_url", mode="before")
    @classmethod
    def embedding_origin(cls, value):
        if value in (None, ""):
            return None
        parts = urlsplit(value)
        if (
            parts.scheme not in ("http", "https")
            or not parts.hostname
            or parts.username is not None
            or parts.password is not None
            or parts.path not in ("", "/")
            or parts.query
            or parts.fragment
            or any(c.isspace() or ord(c) < 32 for c in value)
        ):
            raise ValueError(
                "RAG_EMBEDDING_URL must be an HTTP(S) origin without credentials"
            )
        _ = parts.port
        return value.rstrip("/")

    @field_validator("rag_embedding_token", mode="before")
    @classmethod
    def empty_embedding_token(cls, value):
        return None if value == "" else value

    # First model, then the fallbacks in order when one is busy (429/5xx) or slow.
    # New Gemini projects cannot use gemini-2.5-flash (404 since 2026-12).
    gemini_model: str = Field(
        default="gemini-3.5-flash-lite",
        min_length=1,
        max_length=128,
        pattern=r"^[A-Za-z0-9._-]+$",
    )
    gemini_fallback_models: str = Field(
        default="gemini-3.1-flash-lite,gemini-3-flash-preview",
        max_length=400,
        pattern=r"^[A-Za-z0-9._,-]*$",
    )
    # Whole budget for one answer, shared by the first model and the fallbacks;
    # one model gets at most gemini_ai.MAX_ATTEMPT_SECONDS of it.
    # The app waits 40 s; welfare answers spend up to 5 s on retrieval first.
    gemini_timeout_seconds: float = Field(default=30, ge=3, le=60)
    ai_daily_user_limit: int = Field(default=30, ge=1, le=1000)
    ai_daily_global_limit: int = Field(default=100, ge=1, le=10000)

    @field_validator("gemini_api_key", mode="before")
    @classmethod
    def empty_ai_key_is_disabled(cls, value):
        return None if value == "" else value

    @field_validator("database_url")
    @classmethod
    def validate_database_url(cls, value: SecretStr) -> SecretStr:
        if not value.get_secret_value().startswith("postgresql+psycopg://"):
            raise ValueError("DATABASE_URL must start with postgresql+psycopg://")
        return value


@lru_cache
def get_settings() -> Settings:
    return Settings()


# .env를 실행 위치와 관계없이 항상 불러오기
# 필수 DB 설정이 없거나 드라이버 형식이 다르면 시작 단계에서 알려줌
# SecretStr로 설정 객체를 출력할 때 DB 비밀번호가 그대로 보이는 것을 줄임
# get_settings() 결과를 재사용함
