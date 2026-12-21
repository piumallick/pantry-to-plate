"""Serves the web page when the app runs on Databricks Apps.

Databricks Apps checks the workspace login before a request reaches the app and
forwards the signed-in user in X-Forwarded-User headers. This module plays the
part of API Management, like the local dev_web: it adds the edge key and the
customer ref on the server side, so no browser ever holds them. The difference:
the customer is the signed-in user, not a fixed test user.

Trust: the platform's proxy sets these headers, and only users with CAN USE on
the app reach it. Deploying this behind any other proxy that does not
authenticate callers first would let anyone in.

Only main() uses it, with PANTRY_SERVE_WEB=1 and without PANTRY_DEV.
"""

from __future__ import annotations

import hashlib
import hmac
from pathlib import Path

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

_POLICY = b"default-src 'self'; img-src 'self' blob: data:; frame-ancestors 'none'"
_FORWARDED = (b"x-forwarded-user", b"x-forwarded-preferred-username", b"x-forwarded-email")


def customer_ref(secret: bytes, user: str) -> str:
    """A keyed hash of the forwarded user: the app stores no user name, and
    a browser can't pick its own customer ref (it never holds the key)."""
    digest = hmac.new(secret, b"web-customer:" + user.encode(), hashlib.sha256).hexdigest()
    return "app-" + digest[:32]


class _ActAsEdge:
    """Plain ASGI, so streamed replies pass through untouched."""

    def __init__(self, app, edge_key: str, secret: bytes) -> None:
        self.app, self.edge_key, self.secret = app, edge_key.encode(), secret

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        seen: dict[bytes, str] = {}
        headers = []
        for name, value in scope["headers"]:
            if name in _FORWARDED:
                seen[name] = value.decode("latin-1").strip()
            elif name not in (b"x-edge-key", b"x-customer-ref"):
                headers.append((name, value))
        user = next((seen.get(k, "") for k in _FORWARDED if seen.get(k)), "")
        if not user:
            await send(
                {"type": "http.response.start", "status": 401,
                 "headers": [(b"content-type", b"text/plain")]}
            )
            await send({"type": "http.response.body", "body": b"sign in through Databricks first"})
            return
        trusted = [
            (b"x-edge-key", self.edge_key),
            (b"x-customer-ref", customer_ref(self.secret, user).encode()),
        ]
        scope = {**scope, "headers": [*headers, *trusted]}

        async def with_policy(message):
            if message["type"] == "http.response.start":
                extra = [(b"content-security-policy", _POLICY), (b"cache-control", b"no-cache")]
                message = {**message, "headers": [*message["headers"], *extra]}
            await send(message)

        await self.app(scope, receive, with_policy)


def add_web(app: FastAPI, web_dir: Path, edge_key: str, *, secret: bytes) -> None:
    """The page itself, plus the edge impersonation. Static files under / are
    served only after the platform has authenticated the caller."""
    app.mount("/", StaticFiles(directory=web_dir, html=True), name="web")
    app.add_middleware(_ActAsEdge, edge_key=edge_key, secret=secret)
