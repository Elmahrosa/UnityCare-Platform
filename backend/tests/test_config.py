import pytest
from pydantic import ValidationError

from app.config import Settings

PRODUCTION_VALUES = {
    "environment": "production",
    "database_url": "postgresql+asyncpg://user:password@db.example.com/unitycare",
    "jwt_secret": "a-unique-production-jwt-signing-secret",
    "encryption_key": "a-unique-production-encryption-key",
    "cors_origins": ["https://health.elmahrosa.org"],
}


def test_production_settings_accept_explicit_secure_values():
    settings = Settings(_env_file=None, **PRODUCTION_VALUES)

    assert settings.environment == "production"


@pytest.mark.parametrize(
    "overrides",
    [
        {"jwt_secret": "dev-jwt-secret-change-me-in-production-32chars"},
        {"jwt_secret": "too-short"},
        {"encryption_key": "dev-encryption-key-change-me-in-production"},
        {"encryption_key": "too-short"},
        {"database_url": "sqlite+aiosqlite:///./test.db"},
        {"cors_origins": ["*"]},
        {"cors_origins": ["http://localhost:3000"]},
        {"cors_origins": []},
    ],
)
def test_production_settings_reject_insecure_values(overrides):
    with pytest.raises(ValidationError, match="Invalid production configuration"):
        Settings(_env_file=None, **(PRODUCTION_VALUES | overrides))


def test_development_settings_keep_local_defaults():
    settings = Settings(_env_file=None, environment="development")

    assert settings.database_url.startswith("sqlite")
    assert settings.cors_origins == ["http://localhost:3000"]


def test_staging_applies_production_validation():
    with pytest.raises(ValidationError, match="Invalid production configuration"):
        Settings(_env_file=None, environment="staging")
