"""HTTP client for any OpenAI-compatible chat endpoint.

On Azure Databricks the base URL is
    https://<workspace-host>/ai-gateway/mlflow/v1
and the model is a fully qualified model service name. LiteLLM or Azure API
Management work the same way with a different URL.

The core asks for a tier ("fast", "reasoning"); which model that means is
configuration, so switching models needs no code change.
"""

from __future__ import annotations

import base64
import os
from collections.abc import Mapping

import httpx

from pantry_agent.core.model import ModelError

_RETRYABLE = {429, 500, 502, 503, 504}
_TIERS = ("fast", "reasoning")


class GatewayChat:
    def __init__(
        self,
        base_url: str,
        token: str,
        models: Mapping[str, str],
        *,
        timeout_s: float = 20,
        limit_field: str = "max_tokens",  # newer OpenAI models want max_completion_tokens
        max_tokens: int = 1000,
        transport: httpx.BaseTransport | None = None,  # tests plug a fake in here
    ) -> None:
        if not base_url.startswith("https://"):
            raise ValueError("gateway URL must be https: the token travels with every call")
        self._models = dict(models)
        self._limit = {limit_field: max_tokens}
        self._http = httpx.Client(
            base_url=base_url.rstrip("/"),
            headers={"Authorization": f"Bearer {token}"},
            timeout=timeout_s,
            transport=transport,
        )

    @classmethod
    def from_env(cls, env: Mapping[str, str] = os.environ) -> GatewayChat:
        names = ["PANTRY_GATEWAY_URL", "PANTRY_GATEWAY_TOKEN"]
        names += [f"PANTRY_MODEL_{t.upper()}" for t in _TIERS]
        missing = [n for n in names if not env.get(n)]
        if missing:
            raise ModelError(f"Set these first: {', '.join(missing)}")
        models = {t: env[f"PANTRY_MODEL_{t.upper()}"] for t in _TIERS}
        # Optional: without it, photos go to the reasoning model.
        models["vision"] = env.get("PANTRY_MODEL_VISION") or models["reasoning"]
        return cls(env["PANTRY_GATEWAY_URL"], env["PANTRY_GATEWAY_TOKEN"], models)

    def complete(self, tier: str, system: str, user: str, image: bytes | None = None) -> str:
        content: str | list = user
        if image is not None:
            url = "data:image/jpeg;base64," + base64.b64encode(image).decode()
            content = [
                {"type": "text", "text": user},
                {"type": "image_url", "image_url": {"url": url}},
            ]
        body = {
            "model": self._models[tier],
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": content},
            ],
            **self._limit,
        }
        for attempt in (1, 2):  # one retry for passing trouble
            try:
                response = self._http.post("/chat/completions", json=body)
                response.raise_for_status()
                return _text(response.json())
            except httpx.HTTPStatusError as error:
                status = error.response.status_code
                if status not in _RETRYABLE or attempt == 2:
                    raise ModelError(f"model gateway returned {status}") from None
            except httpx.TransportError as error:
                if attempt == 2:
                    raise ModelError(f"model gateway unreachable: {type(error).__name__}") from None
            except (KeyError, IndexError, TypeError, ValueError):
                raise ModelError("model gateway sent an unexpected response") from None
        raise AssertionError("unreachable")


def _text(payload: dict) -> str:
    content = payload["choices"][0]["message"]["content"]
    if isinstance(content, list):  # some reasoning models return typed blocks
        content = "".join(b.get("text", "") for b in content if b.get("type") == "text")
    if not isinstance(content, str):
        raise ValueError("no text")
    return content
