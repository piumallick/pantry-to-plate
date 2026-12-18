"""HTTP interface. Answers arrive as Server-Sent Events, one JSON object each.

    POST /api/v1/conversations/{id}/messages   {"text": ..., "location": {"lat", "lon"}}
    POST /api/v1/conversations/{id}/actions    an A2UI 1.0 client "action" message
    POST /api/v1/conversations/{id}/photos     {"image": base64 JPEG, "location": {...}}
    DELETE /api/v1/customer                    delete the customer's stored data

Trust: the server never sees customer logins. The edge (API Management) checks
the login, then sets X-Customer-Ref, replacing anything the client sent, and
proves it is the edge with X-Edge-Key. Both headers are required.
"""

from __future__ import annotations

import base64
import binascii
import hmac
import json
import logging
from collections.abc import Iterator
from itertools import chain

from fastapi import Depends, FastAPI, Header, HTTPException, Path
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, StreamingResponse
from pydantic import BaseModel, Field

from pantry_agent.core.images import MAX_PHOTO_BYTES, BadPhotoError
from pantry_agent.core.ports import GeoPoint
from pantry_agent.core.session import AgentSession, BusyError

log = logging.getLogger(__name__)

ThreadId = Path(pattern=r"^[A-Za-z0-9_-]{8,64}$")


class Message(BaseModel):
    text: str = Field(min_length=1, max_length=2000)
    location: GeoPoint


class Photo(BaseModel):
    image: str = Field(min_length=4, max_length=MAX_PHOTO_BYTES * 4 // 3 + 4)  # base64 JPEG
    location: GeoPoint


def create_app(session: AgentSession, edge_key: str) -> FastAPI:
    if len(edge_key) < 16:
        raise ValueError("edge key is missing or too short")
    app = FastAPI(title="Pantry agent", docs_url=None, redoc_url=None, openapi_url=None)

    @app.exception_handler(RequestValidationError)
    def invalid(request, error) -> JSONResponse:
        return JSONResponse({"detail": "invalid request"}, status_code=422)

    def customer(
        x_edge_key: str = Header(default=""), x_customer_ref: str = Header(default="")
    ) -> str:
        if not hmac.compare_digest(x_edge_key.encode(), edge_key.encode()):
            raise HTTPException(401, "not from the edge")
        if not 1 <= len(x_customer_ref) <= 128:
            raise HTTPException(401, "no customer")
        return x_customer_ref

    def respond(start) -> StreamingResponse:
        try:
            events = start()
            first = next(events)  # refusals surface here, while we can still set a status
        except PermissionError:
            raise HTTPException(403, "not your conversation") from None
        except BusyError:
            raise HTTPException(409, "still working on your last message") from None
        events = chain([first], events)
        return StreamingResponse(
            _sse(events),
            media_type="text/event-stream",
            # Stop proxies from holding events back until the end.
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )

    @app.get("/healthz")
    def healthz() -> dict:
        return {"ok": True}

    @app.post("/api/v1/conversations/{thread_id}/messages")
    def messages(
        body: Message, thread_id: str = ThreadId, who: str = Depends(customer)
    ) -> StreamingResponse:
        return respond(lambda: session.stream_text(thread_id, who, body.location, body.text))

    @app.post("/api/v1/conversations/{thread_id}/actions")
    def actions(
        body: dict, thread_id: str = ThreadId, who: str = Depends(customer)
    ) -> StreamingResponse:
        return respond(lambda: session.stream_action(thread_id, who, body))

    @app.post("/api/v1/conversations/{thread_id}/photos")
    def photos(
        body: Photo, thread_id: str = ThreadId, who: str = Depends(customer)
    ) -> StreamingResponse:
        try:
            data = base64.b64decode(body.image, validate=True)
            return respond(lambda: session.stream_photo(thread_id, who, body.location, data))
        except (binascii.Error, BadPhotoError):
            raise HTTPException(400, "send a JPEG photo under 4 MB") from None

    @app.delete("/api/v1/customer", status_code=204)
    def erase(who: str = Depends(customer)) -> None:
        try:
            session.erase_customer(who)
        except BusyError:
            raise HTTPException(409, "still working on your last message") from None

    return app


def _sse(events: Iterator[dict]) -> Iterator[str]:
    try:
        for event in events:
            yield f"data: {json.dumps(event)}\n\n"
    except Exception:
        # The status line has already gone out, so report the failure in-band.
        log.exception("turn failed")
        yield f"data: {json.dumps({'type': 'error', 'text': 'Something went wrong.'})}\n\n"
    yield f"data: {json.dumps({'type': 'done'})}\n\n"
