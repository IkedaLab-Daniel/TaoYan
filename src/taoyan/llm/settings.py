"""Model settings, from the environment or the `.env` file."""
from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import dotenv_values

_MAX_NUMBER = 1_000_000_000


class SettingsError(Exception):
    """A setting is not usable. The text names it but never shows its value."""


@dataclass(frozen=True)
class LlmSettings:
    api_key: str = field(repr=False)
    model: str
    calls_per_run: int
    requests_per_minute: int
    tokens_per_minute: int


def load_settings(root: Path, environ: Mapping[str, str]) -> LlmSettings | None:
    """The settings, or None if there is no API key. The environment wins over the file."""
    path = root / ".env"
    try:
        saved = dotenv_values(path, interpolate=False) if path.is_file() else {}
    except (OSError, UnicodeDecodeError):
        raise SettingsError("the .env file could not be read") from None

    def text(name: str, default: str = "") -> str:
        for value in (environ.get(name), saved.get(name)):
            tidy = (value or "").strip().strip("\"'").strip()
            if tidy:
                return tidy
        return default

    def number(name: str, default: int) -> int:
        raw = text(name, str(default))
        if not (raw.isascii() and raw.isdigit() and 0 < int(raw) <= _MAX_NUMBER):
            raise SettingsError(f"{name} must be a whole number above 0")
        return int(raw)

    key = text("GROQ_API_KEY")
    if not key:
        return None
    if not key.isascii() or not key.isprintable() or " " in key:
        raise SettingsError("GROQ_API_KEY has characters that no key has; paste it again")
    return LlmSettings(key, text("TAOYAN_LLM_MODEL", "openai/gpt-oss-120b"), number("TAOYAN_LLM_CALLS_PER_RUN", 8),
                       number("TAOYAN_LLM_REQUESTS_PER_MINUTE", 10), number("TAOYAN_LLM_TOKENS_PER_MINUTE", 8000))
