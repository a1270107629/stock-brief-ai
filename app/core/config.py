"""
app/core/config.py
应用配置 - 使用 pydantic-settings 从 .env 加载
"""

from pathlib import Path
from pydantic_settings import BaseSettings, SettingsConfigDict


# 项目根目录
BASE_DIR = Path(__file__).resolve().parent.parent.parent


class Settings(BaseSettings):
    """应用全局配置，自动从 .env 文件读取"""

    model_config = SettingsConfigDict(
        env_file=str(BASE_DIR / ".env"),
        env_file_encoding="utf-8",
        case_sensitive=False,
    )

    # ---- 应用 ----
    app_name: str = "StockBriefAI"
    app_env: str = "development"
    app_debug: bool = True

    # ---- 数据库 ----
    database_url: str = f"sqlite+aiosqlite:///{BASE_DIR / 'data' / 'stock_brief.db'}"

    # ---- LLM ----
    llm_api_key: str = ""
    llm_base_url: str = "https://api.openai.com/v1"
    llm_model: str = "gpt-4o-mini"

    # ---- Telegram ----
    telegram_bot_token: str = ""
    telegram_chat_id: str = ""

    # ---- 定时任务 ----
    brief_schedule_time: str = "17:00"

    @property
    def is_dev(self) -> bool:
        return self.app_env == "development"


settings = Settings()
