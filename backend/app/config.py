"""Application settings, read from environment variables (see .env.example)."""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path


def _load_dotenv() -> None:
    """Minimal .env loader so local dev works without extra dependencies."""
    env_path = Path(__file__).resolve().parent.parent / ".env"
    if not env_path.exists():
        return
    for line in env_path.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


_load_dotenv()


def _bool(name: str, default: bool) -> bool:
    return os.getenv(name, str(default)).lower() in {"1", "true", "yes", "on"}


@dataclass(frozen=True)
class Settings:
    app_name: str = os.getenv("APP_NAME", "Sales AI Assistant")
    database_url: str = os.getenv("DATABASE_URL", "sqlite:///./sales_ai.db")
    jwt_secret: str = os.getenv("JWT_SECRET", "change-me-in-production")
    jwt_expire_minutes: int = int(os.getenv("JWT_EXPIRE_MINUTES", "720"))
    cors_origins: list[str] = field(
        default_factory=lambda: [
            o.strip()
            for o in os.getenv("CORS_ORIGINS", "http://localhost:5173,http://127.0.0.1:5173").split(",")
            if o.strip()
        ]
    )
    # Claude
    anthropic_api_key: str | None = os.getenv("ANTHROPIC_API_KEY") or None
    claude_model: str = os.getenv("CLAUDE_MODEL", "claude-opus-5-5")
    claude_effort: str = os.getenv("CLAUDE_EFFORT", "medium")
    claude_max_tool_rounds: int = int(os.getenv("CLAUDE_MAX_TOOL_ROUNDS", "8"))
    ai_mode: str = os.getenv("AI_MODE", "auto")  # auto | claude | rules
    # Bootstrap
    seed_sample_data: bool = _bool("SEED_SAMPLE_DATA", True)
    # CSV or Excel sales file imported on first start (empty database). Takes the place of
    # the generated sample data when set and the file exists.
    seed_sales_file: str = os.getenv("SEED_SALES_FILE", "")
    admin_email: str = os.getenv("ADMIN_EMAIL", "admin@company.com")
    admin_password: str = os.getenv("ADMIN_PASSWORD", "Admin@123")
    default_currency: str = os.getenv("DEFAULT_CURRENCY", "BDT")
    max_upload_mb: int = int(os.getenv("MAX_UPLOAD_MB", "25"))


settings = Settings()
