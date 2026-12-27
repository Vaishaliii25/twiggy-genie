"""Settings, read from the environment (see .env.example)."""

import os
from pathlib import Path

from dotenv import load_dotenv
from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND = Path(__file__).resolve().parent.parent
ROOT = BACKEND.parent
# LangChain reads API keys from the environment, not from Settings.
load_dotenv(BACKEND / ".env")


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=BACKEND / ".env", extra="ignore")

    database_url: str = f"sqlite+aiosqlite:///{BACKEND / 'twiggy.db'}"
    data_dir: Path = ROOT / "data"
    # Render sets RENDER_EXTERNAL_URL to the address of the service.
    public_url: str = os.getenv("RENDER_EXTERNAL_URL", "http://localhost:8000")
    # MCP server used by Genie. Empty means in-process.
    mcp_url: str = ""
    cors_origins: list[str] = ["http://localhost:5173"]
    eval_token_enabled: bool = True

    genie_model: str = "google_genai:gemini-3.8-flash"
    # Answers when the main model fails. Empty means no backup.
    genie_backup_model: str = ""
    max_tool_calls: int = 8

    session_days: int = 30
    confirmation_minutes: int = 10
    high_value_rupees: int = 2000
    # 1 = delivered after 165 seconds, 2 = twice as fast.
    simulator_speed: float = 1.0


settings = Settings()
