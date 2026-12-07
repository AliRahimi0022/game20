import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

load_dotenv(Path(__file__).resolve().parents[2] / ".env")


@dataclass(frozen=True)
class Settings:
    ai_api_key: str = os.getenv("AI_API_KEY", "")
    ai_api_base_url: str = os.getenv("AI_API_BASE_URL", "").rstrip("/")
    ai_model: str = os.getenv("AI_MODEL", "")


settings = Settings()
