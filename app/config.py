"""Settings come from environment variables only (see .env.example)."""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _bool(name: str, default: str = "0") -> bool:
    return os.environ.get(name, default).strip().lower() in ("1", "true", "yes")


@dataclass(frozen=True)
class Settings:
    debug: bool = field(default_factory=lambda: _bool("APP_DEBUG", "1"))
    secret_key: str = field(default_factory=lambda: os.environ.get("APP_SECRET_KEY", ""))
    database_url: str = field(default_factory=lambda: os.environ.get("DATABASE_URL", f"sqlite:///{ROOT / 'learning.db'}"))
    content_dir: Path = field(default_factory=lambda: Path(os.environ.get("CONTENT_DIR", ROOT / "content")))
    # Optional AI tutor. Off unless AI_TUTOR=1 *and* Anthropic credentials are configured.
    ai_tutor: bool = field(default_factory=lambda: _bool("AI_TUTOR"))
    ai_model: str = field(default_factory=lambda: os.environ.get("AI_TUTOR_MODEL", "claude-opus-5-6"))
    timezone: str = field(default_factory=lambda: os.environ.get("APP_TIMEZONE", "Africa/Cairo"))
    https_only_cookies: bool = field(default_factory=lambda: _bool("SECURE_COOKIES"))

    def key(self) -> str:
        if self.secret_key:
            return self.secret_key
        if self.debug:
            return "dev-only-insecure-key"
        raise RuntimeError("Set APP_SECRET_KEY when APP_DEBUG=0")


settings = Settings()


def today():
    """The learner's calendar day, in APP_TIMEZONE."""
    from datetime import datetime
    from zoneinfo import ZoneInfo
    return datetime.now(ZoneInfo(settings.timezone)).date()


def local_date(moment):
    from zoneinfo import ZoneInfo
    return moment.astimezone(ZoneInfo(settings.timezone)).date()
