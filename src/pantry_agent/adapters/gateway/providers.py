"""Which model service to call, from the environment.

LLM_MODE=live   OpenAI first; Anthropic as backup if ANTHROPIC_API_KEY is set
LLM_MODE=fake   the offline stand-in (handled by the server, local development only)
LLM_MODE unset  the PANTRY_GATEWAY_* settings, as before

SMALL_MODEL_* serves the "fast" tier; FRONTIER_MODEL_* serves "reasoning" and photos.
"""

from __future__ import annotations

import logging
import os
from collections.abc import Mapping
from pathlib import Path

from pantry_agent.adapters.gateway.client import GatewayChat
from pantry_agent.core.model import ChatClient, ModelError

log = logging.getLogger(__name__)

OPENAI_URL = "https://api.openai.com/v1"
ANTHROPIC_URL = "https://api.anthropic.com/v1"  # its OpenAI-compatible endpoint
# Room for a reasoning model to think as well as answer.
MAX_TOKENS = 4000

SETTINGS = (
    "LLM_MODE",
    "OPENAI_API_KEY",
    "ANTHROPIC_API_KEY",
    "SMALL_MODEL_PRIMARY",
    "FRONTIER_MODEL_PRIMARY",
    "SMALL_MODEL_BACKUP",
    "FRONTIER_MODEL_BACKUP",
    "LLM_TIMEOUT_SECONDS",
    "EMBEDDING_MODEL",  # for recipe search (OpenAI only)
)


class FallbackChat:
    """Ask the primary; if it fails, ask the backup."""

    def __init__(self, primary: ChatClient, backup: ChatClient) -> None:
        self._primary, self._backup = primary, backup

    def complete(self, tier: str, system: str, user: str, image: bytes | None = None) -> str:
        try:
            return self._primary.complete(tier, system, user, image)
        except ModelError as error:
            log.warning("primary model failed (%s); using the backup", error)
            return self._backup.complete(tier, system, user, image)


def with_env_file(env: Mapping[str, str], path: Path) -> dict[str, str]:
    """env plus the SETTINGS found in the file. What is already set wins."""
    merged = dict(env)
    if not path.is_file():
        return merged
    for line in path.read_text().splitlines():
        name, _, value = line.partition("=")
        name, value = name.strip(), value.strip().strip("\"'")
        if name in SETTINGS and value and not merged.get(name):
            merged[name] = value
    return merged


def chat_from_env(env: Mapping[str, str] = os.environ) -> ChatClient:
    if env.get("LLM_MODE") != "live":
        return GatewayChat.from_env(env)
    primary = _provider(env, OPENAI_URL, "OPENAI_API_KEY", "PRIMARY", "max_completion_tokens")
    if not env.get("ANTHROPIC_API_KEY"):
        return primary
    backup = _provider(env, ANTHROPIC_URL, "ANTHROPIC_API_KEY", "BACKUP", "max_tokens")
    return FallbackChat(primary, backup)


def _provider(
    env: Mapping[str, str], url: str, key: str, role: str, limit_field: str
) -> GatewayChat:
    small, frontier = f"SMALL_MODEL_{role}", f"FRONTIER_MODEL_{role}"
    missing = [n for n in (key, small, frontier) if not env.get(n)]
    if missing:
        raise ModelError(f"Set these first: {', '.join(missing)}")
    models = {"fast": env[small], "reasoning": env[frontier], "vision": env[frontier]}
    return GatewayChat(
        url,
        env[key],
        models,
        timeout_s=float(env.get("LLM_TIMEOUT_SECONDS") or 20),
        limit_field=limit_field,
        max_tokens=MAX_TOKENS,
    )
