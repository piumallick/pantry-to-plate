"""Serves the web page for LOCAL development, playing the part of API Management.

The browser never gets the edge key: this adds it, with a fixed test customer, on
the server side. Only main() uses it, and only with PANTRY_DEV=1, which also
limits the server to this machine. Never deploy it: it lets anyone in.
"""

from __future__ import annotations

from pathlib import Path

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles
from starlette.middleware.trustedhost import TrustedHostMiddleware

CUSTOMER = b"local-web-user"
_POLICY = b"default-src 'self'; img-src 'self' blob: data:; frame-ancestors 'none'"


class _ActAsEdge:
    """Plain ASGI, so streamed replies pass through untouched."""

    def __init__(self, app, edge_key: str) -> None:
        self.app, self.edge_key = app, edge_key.encode()

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        trusted = {b"x-edge-key": self.edge_key, b"x-customer-ref": CUSTOMER}
        headers = [(k, v) for k, v in scope["headers"] if k not in trusted]
        scope = {**scope, "headers": [*headers, *trusted.items()]}

        async def with_policy(message):
            if message["type"] == "http.response.start":
                extra = [(b"content-security-policy", _POLICY), (b"cache-control", b"no-cache")]
                message = {**message, "headers": [*message["headers"], *extra]}
            await send(message)

        await self.app(scope, receive, with_policy)


def add_web(app: FastAPI, web_dir: Path, edge_key: str, *, scripted_model: bool) -> None:
    @app.get("/dev-info")
    def dev_info() -> dict:
        return {"scripted_model": scripted_model}

    app.mount("/", StaticFiles(directory=web_dir, html=True), name="web")
    app.add_middleware(_ActAsEdge, edge_key=edge_key)
    # Refuses other host names, so a web page can't reach this through DNS tricks.
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=["localhost", "127.0.0.1"])
