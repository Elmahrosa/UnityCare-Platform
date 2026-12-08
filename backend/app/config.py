
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    app_name: str = "UnityCare Platform"
    environment: str = "development"
    debug: bool = False

    database_url: str = "sqlite+aiosqlite:///./test.db"
    db_pool_size: int = 20
    db_max_overflow: int = 10

    redis_url: str | None = None
    rate_limit_per_minute: int = 120
    cors_origins: list[str] = ["*"]

    jwt_secret: str = "dev-jwt-secret-change-me-in-production-32chars"
    jwt_algorithm: str = "HS256"
    access_token_expire_minutes: int = 60
    refresh_token_expire_days: int = 7

    encryption_key: str = "dev-encryption-key-change-me-in-production"
    teos_rpc_url: str | None = None
    otel_exporter_otlp_endpoint: str | None = None


settings = Settings()
