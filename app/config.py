"""Application configuration, loaded from environment / .env file."""
from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    DATABASE_URL: str = ""
    GEMINI_API_KEY: str = ""
    GEMINI_MODEL: str = "gemini-3.1-flash-lite"
    JWT_SECRET: str = ""

    # MCP: comma-separated Host headers allowed (DNS-rebinding protection)
    MCP_ALLOWED_HOSTS: str = "localhost:*,127.0.0.1:*"

    # Commerce tuning (Step 3)
    SIMULATOR_STAGE_SECONDS: int = 45  # how long each order stage lasts
    CONFIRMATION_TTL_SECONDS: int = 600  # preview confirmation validity


@lru_cache
def get_settings() -> Settings:
    return Settings()