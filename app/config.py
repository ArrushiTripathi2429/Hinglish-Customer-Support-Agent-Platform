"""All settings, read from the environment (.env)."""

import os
from dataclasses import dataclass
from functools import lru_cache

from dotenv import load_dotenv

load_dotenv()

# Empty model names are deliberate: set current Groq model names in .env
ROUTER_MODEL = os.getenv("ROUTER_MODEL", "")
ANSWER_MODEL = os.getenv("ANSWER_MODEL", "")
ROUTER_CONFIDENCE_FLOOR = float(os.getenv("ROUTER_CONFIDENCE_FLOOR", "0.6"))


@dataclass(frozen=True)
class Settings:
    database_url: str = os.getenv("DATABASE_URL", "sqlite:///support.db")
    admin_api_key: str = os.getenv("ADMIN_API_KEY", "")
    retrieval_top_k: int = int(os.getenv("RETRIEVAL_TOP_K", "4"))
    order_agent_max_steps: int = int(os.getenv("ORDER_AGENT_MAX_STEPS", "3"))
    refund_window_days: int = int(os.getenv("REFUND_WINDOW_DAYS", "7"))
    approval_threshold_inr: int = int(os.getenv("APPROVAL_THRESHOLD_INR", "1000"))


@lru_cache
def get_settings() -> Settings:
    return Settings()