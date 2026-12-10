from pydantic import model_validator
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

    @model_validator(mode="after")
    def validate_production_settings(self):
        environment = self.environment.strip().lower()
        if environment not in {"production", "staging"}:
            return self

        problems = []
        if self.jwt_secret == "dev-jwt-secret-change-me-in-production-32chars":
            problems.append("JWT_SECRET must be set to a unique production secret")
        if len(self.jwt_secret) < 32:
            problems.append("JWT_SECRET must contain at least 32 characters")
        if self.encryption_key == "dev-encryption-key-change-me-in-production":
            problems.append("ENCRYPTION_KEY must be set to a unique production key")
        if len(self.encryption_key) < 32:
            problems.append("ENCRYPTION_KEY must contain at least 32 characters")
        if not self.database_url.startswith(("postgresql://", "postgresql+asyncpg://")):
            problems.append("DATABASE_URL must use PostgreSQL in production and staging")
        if not self.cors_origins or "*" in self.cors_origins:
            problems.append("CORS_ORIGINS must contain explicit HTTPS origins, not '*'")
        elif any(not origin.startswith("https://") for origin in self.cors_origins):
            problems.append("CORS_ORIGINS entries must use HTTPS in production and staging")

        if problems:
            raise ValueError("Invalid production configuration: " + "; ".join(problems))
        return self


settings = Settings()
