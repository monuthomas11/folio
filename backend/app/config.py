from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8")

    database_url: str = "sqlite:///./folio.db"
    jwt_secret: str = "change-me-to-a-long-random-string"
    jwt_algorithm: str = "HS256"
    access_token_expire_minutes: int = 30
    frontend_origin: str = "http://localhost:3000"
    llm_provider: str = "mock"
    openai_api_key: str = ""
    openai_base_url: str = "https://api.openai.com/v1"
    openai_model: str = "gpt-4o-mini"
    gemini_api_key: str = ""
    gemini_model: str = "gemini-2.0-flash"
    llm_max_requests_per_minute: int = Field(default=15, gt=0)
    llm_min_request_interval_seconds: float = Field(default=0.0, ge=0)
    llm_max_concurrent_requests: int = Field(default=4, gt=0)
    analysis_min_interval_seconds: int = 300
    analysis_run_timeout_seconds: int = 1200
    analysis_workers: int = Field(default=4, gt=0)
    fundamentals_provider: str = "yahoo_crumb_free"
    fundamentals_cache_ttl_seconds: int = 21600
    fundamentals_failure_ttl_seconds: int = 300
    external_api_rate_limit_per_minute: int = Field(default=30, gt=0)
    external_api_max_body_bytes: int = Field(default=65536, gt=0)


settings = Settings()
