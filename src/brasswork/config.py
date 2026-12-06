"""Environment configuration loader for OpenAI-compatible LLM endpoints."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlparse


@dataclass(frozen=True)
class LLMConfig:
    """Validated settings for an OpenAI-compatible chat completions endpoint."""

    base_url: str
    model: str
    api_key: str

    @property
    def chat_completions_url(self) -> str:
        """Build the /chat/completions endpoint URL from LLM_BASE_URL."""
        trimmed = self.base_url.strip().rstrip("/")
        if trimmed.endswith("/chat/completions"):
            return trimmed
        return f"{trimmed}/chat/completions"


def _parse_dotenv(dotenv_path: Path) -> dict[str, str]:
    """Parse KEY=VALUE pairs from a .env file without external dependencies."""
    if not dotenv_path.is_file():
        return {}
    parsed: dict[str, str] = {}
    for raw_line in dotenv_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in ('"', "'"):
            value = value[1:-1]
        if key:
            parsed[key] = value
    return parsed


def _is_local_url(url: str) -> bool:
    """Return True if URL targets localhost or loopback."""
    host = (urlparse(url).hostname or "").lower()
    return host in {"localhost", "127.0.0.1", "::1"}


def load_llm_config(dotenv_path: Path | None = None) -> LLMConfig:
    """Load LLM_BASE_URL, LLM_MODEL, and LLM_API_KEY from env (falling back to .env).

    Process environment variables always take precedence over .env values.
    """
    env_file = dotenv_path if dotenv_path is not None else Path.cwd() / ".env"
    file_vars = _parse_dotenv(env_file)

    base_url = (os.environ.get("LLM_BASE_URL") or file_vars.get("LLM_BASE_URL") or "").strip()
    model = (os.environ.get("LLM_MODEL") or file_vars.get("LLM_MODEL") or "").strip()
    api_key = (os.environ.get("LLM_API_KEY") or file_vars.get("LLM_API_KEY") or "").strip()

    missing: list[str] = []
    if not base_url:
        missing.append("LLM_BASE_URL")
    if not model:
        missing.append("LLM_MODEL")
    if not api_key and not (base_url and _is_local_url(base_url)):
        missing.append("LLM_API_KEY")

    if missing:
        raise ValueError(
            f"Missing required LLM environment variable(s): {', '.join(missing)}. "
            "Set them in your environment or .env, or pass --offline."
        )

    return LLMConfig(base_url=base_url, model=model, api_key=api_key)
