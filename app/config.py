from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    app_env: str = "development"
    database_url: str = "sqlite+aiosqlite:///./agent.db"
    log_level: str = "INFO"
    news_max_age_hours: int = 72
    gnews_api_key: str | None = None
    gnews_api_base_url: str = "https://gnews.io/api/v4"
    gnews_max_results: int = 10
    llm_base_url: str | None = None
    llm_api_key: str | None = None
    llm_model: str | None = None
    judge_model: str | None = None
    response_model: str | None = None
    agent_max_steps: int = 5
    agent_max_total_tokens: int = 4000
    agent_llm_timeout_seconds: float = 20.0
    agent_tool_timeout_seconds: float = 10.0
    redis_url: str | None = None
    redis_analysis_stream: str = "analysis_jobs"
    redis_consumer_group: str = "analysis-workers"
    analysis_job_max_attempts: int = 3
    email_smtp_host: str | None = None
    email_smtp_port: int = 587
    email_smtp_username: str | None = None
    email_smtp_password: str | None = None
    email_from: str | None = None
    email_to: str | None = None
    email_use_tls: bool = True
    notification_max_attempts: int = 3
    notification_retry_base_seconds: float = 5.0
    notification_lock_seconds: float = 60.0

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")


@lru_cache
def get_settings() -> Settings:
    return Settings()
