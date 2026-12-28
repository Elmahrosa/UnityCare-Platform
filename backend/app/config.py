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
    cors_origins: list[str] = ["http://localhost:3000"]

    jwt_secret: str = "dev-jwt-secret-change-me-in-production-32chars"
    jwt_algorithm: str = "HS256"
    access_token_expire_minutes: int = 60
    refresh_token_expire_days: int = 7

    encryption_key: str = "dev-encryption-key-change-me-in-production"
    # Optional dedicated key for encrypting TOTP secrets at rest (env-only,
    # never committed). Falls back to ENCRYPTION_KEY when unset.
    mfa_encryption_key: str | None = None
    mfa_challenge_expire_seconds: int = 300
    teos_rpc_url: str | None = None
    otel_exporter_otlp_endpoint: str | None = None

    # === Offline licence (Ed25519, no network) ===
    # Path to the signed .licence file installed on this deployment.
    licence_file: str | None = None
    # Base64 raw Ed25519 public key that signed licences are checked against.
    licence_public_key: str | None = None
    # Force licence verification outside production/staging (tests, demos).
    # Unset (None) means "enforce in production/staging only"; an explicit
    # false turns enforcement off even in production (hosted/SaaS builds).
    licence_enforce: bool | None = None
    # Days a deployment keeps running after expiry, so a hospital never goes
    # dark over a billing dispute.
    licence_grace_days: int = 30
    # How often the running deployment re-checks its licence.
    licence_check_interval_seconds: int = 86400
    # Shown in licence failure messages so an administrator knows where to send
    # the deployment fingerprint.
    licence_support_contact: str = ""

    # Public, unauthenticated trust view (GET /demo/ledger, GET /demo/consents).
    # Off by default: only a demo installation should ever expose its ledger.
    public_trust_page: bool = False

    # WebRTC ICE servers for telemedicine rooms. A public STUN server is enough
    # for most networks; set TURN for hospitals behind symmetric NAT or a strict
    # outbound firewall, otherwise video will connect on some networks only.
    stun_url: str = "stun:stun.l.google.com:19302"
    turn_url: str | None = None
    turn_username: str | None = None
    turn_credential: str | None = None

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
        if self.mfa_encryption_key is not None and len(self.mfa_encryption_key) < 32:
            problems.append("MFA_ENCRYPTION_KEY must contain at least 32 characters")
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
