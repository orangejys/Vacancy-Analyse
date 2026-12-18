"""Настройки путей, поиска и внешних сервисов."""

import os
from dataclasses import dataclass
from datetime import timedelta, timezone
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[1]
MOSCOW_TIMEZONE = timezone(timedelta(hours=3))
load_dotenv(ROOT / ".env")


@dataclass(frozen=True)
class Settings:
    """Настройки приложения, считанные из переменных окружения."""
    db_path: Path = Path(os.getenv("DB_PATH", str(ROOT / "data/vacancies.db")))
    backend: str = os.getenv("RETRIEVAL_BACKEND", "tfidf")
    embedding_model: str = "intfloat/multilingual-e5-small"
    openrouter_key: str = os.getenv("OPENROUTER_API_KEY", "")
    llm_model: str = os.getenv("OPENROUTER_MODEL", "")
    bot_token: str = os.getenv("TELEGRAM_BOT_TOKEN", "")
    mini_app_url: str = os.getenv("MINI_APP_URL", "")
    # Set only for a public, paid LLM deployment. Read the README first.
    allow_public_llm: bool = os.getenv("ALLOW_PUBLIC_LLM", "false").lower() == "true"
    hh_access_token: str = os.getenv("HH_ACCESS_TOKEN", "")


settings = Settings()
