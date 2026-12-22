"""HTTP interface. Answers arrive as Server-Sent Events, one JSON object each.

    POST /api/v1/conversations/{id}/messages   {"text": ..., "location": {"lat", "lon"}}
    POST /api/v1/conversations/{id}/actions    an A2UI 1.0 client "action" message
    POST /api/v1/conversations/{id}/photos     {"image": base64 JPEG, "location": {...}}
    DELETE /api/v1/customer                    delete the customer's stored data
    POST /api/v1/recipes/import              {"text", "source_url"?}: queue a pasted recipe
    GET, PUT /api/v1/profile                   allergies, diet and household size
    GET  /api/v1/choices                       the customer's own audit trail
    POST /api/v1/feedback/not-found            {"store_id", "sku"}: it wasn't on the shelf
    GET  /api/v1/capabilities                  A2UI agent capabilities

A renderer says which catalogs it can draw in the A2UI-Renderer-Capabilities header
(A2UI's renderer_capabilities object as JSON). If it lacks one we use, the answer
is text only. Without the header, both are assumed (this transport's own rule).
The actions route also takes A2UI "error" messages.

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
from dataclasses import asdict
from itertools import chain

from fastapi import Depends, FastAPI, Header, HTTPException, Path
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, StreamingResponse
from pydantic import BaseModel, Field

from pantry_agent.core.domain.ingredients import Allergen, Diet
from pantry_agent.core.images import MAX_PHOTO_BYTES, BadPhotoError
from pantry_agent.core.ports import GeoPoint, UserProfile
from pantry_agent.core.recipe_import import MAX_CHARS
from pantry_agent.core.session import AgentSession, BusyError
from pantry_agent.core.ui.composers import BASIC_CATALOG_ID, CATALOG_ID

log = logging.getLogger(__name__)

ThreadId = Path(pattern=r"^[A-Za-z0-9_-]{8,64}$")


OUR_CATALOGS = [BASIC_CATALOG_ID, CATALOG_ID]


class _Catalogs(BaseModel):
    supportedCatalogIds: list[str]


class _Capabilities(BaseModel):
    v1_0: _Catalogs | None = Field(default=None, alias="1.0")


def renderer_catalogs(
    a2ui_renderer_capabilities: str | None = Header(default=None),
) -> frozenset[str]:
    """Which of our catalogs to use. Empty means the renderer can't draw our screens."""
    if a2ui_renderer_capabilities is None:
        return frozenset(OUR_CATALOGS)
    try:
        offered = _Capabilities.model_validate_json(a2ui_renderer_capabilities)
    except ValueError:
        raise HTTPException(400, "unreadable A2UI renderer capabilities") from None
    ids = frozenset(offered.v1_0.supportedCatalogIds) if offered.v1_0 else frozenset()
    # Every screen needs the basic catalog; ours only adds to it.
    return ids & frozenset(OUR_CATALOGS) if BASIC_CATALOG_ID in ids else frozenset()


def _text_only(events: Iterator[dict]) -> Iterator[dict]:
    drawn = False
    for event in events:
        if event["type"] == "a2ui":
            drawn = drawn or "createSurface" in event["message"]
        elif event["type"] == "text" and drawn:
            note = "\n(This app can't show the buttons needed to carry on from here.)"
            yield {"type": "text", "text": event["text"] + note}
        else:
            yield event


class Message(BaseModel):
    text: str = Field(min_length=1, max_length=2000)
    location: GeoPoint


class Photo(BaseModel):
    image: str = Field(min_length=4, max_length=MAX_PHOTO_BYTES * 4 // 3 + 4)  # base64 JPEG
    location: GeoPoint


class RecipeText(BaseModel):
    text: str = Field(min_length=20, max_length=MAX_CHARS)
    source_url: str = Field(default="", max_length=500, pattern=r"^(https?://\S+)?$")


class Settings(BaseModel):
    """What a customer may set about themselves. All of it is sent each time."""

    avoid: list[Allergen]
    diet: Diet
    household_size: int | None = Field(ge=1, le=12)


class NotFound(BaseModel):
    store_id: str = Field(pattern=r"^[A-Za-z0-9_-]{1,64}$")
    sku: str = Field(pattern=r"^[A-Za-z0-9_-]{1,64}$")


def _settings(profile: UserProfile) -> Settings:
    return Settings(
        avoid=sorted(profile.avoid), diet=profile.diet, household_size=profile.household_size
    )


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

    def respond(start, catalogs: frozenset[str]) -> StreamingResponse:
        try:
            events = start()
            first = next(events)  # refusals surface here, while we can still set a status
        except PermissionError:
            raise HTTPException(403, "not your conversation") from None
        except BusyError:
            raise HTTPException(409, "still working on your last message") from None
        events = chain([first], events)
        if not catalogs:
            events = _text_only(events)
        return StreamingResponse(
            _sse(events),
            media_type="text/event-stream",
            # Stop proxies from holding events back until the end.
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )

    @app.get("/healthz")
    def healthz() -> dict:
        return {"ok": True}

    @app.get("/api/v1/capabilities")
    def capabilities(who: str = Depends(customer)) -> dict:
        return {"1.0": {"supportedCatalogIds": OUR_CATALOGS, "acceptsInlineCatalogs": False}}

    @app.post("/api/v1/conversations/{thread_id}/messages")
    def messages(
        body: Message,
        thread_id: str = ThreadId,
        who: str = Depends(customer),
        catalogs: frozenset[str] = Depends(renderer_catalogs),
    ) -> StreamingResponse:
        return respond(
            lambda: session.stream_text(thread_id, who, body.location, body.text, catalogs),
            catalogs,
        )

    @app.post("/api/v1/conversations/{thread_id}/actions")
    def actions(
        body: dict,
        thread_id: str = ThreadId,
        who: str = Depends(customer),
        catalogs: frozenset[str] = Depends(renderer_catalogs),
    ) -> StreamingResponse:
        return respond(lambda: session.stream_action(thread_id, who, body, catalogs), catalogs)

    @app.post("/api/v1/conversations/{thread_id}/photos")
    def photos(
        body: Photo,
        thread_id: str = ThreadId,
        who: str = Depends(customer),
        catalogs: frozenset[str] = Depends(renderer_catalogs),
    ) -> StreamingResponse:
        try:
            data = base64.b64decode(body.image, validate=True)
            return respond(
                lambda: session.stream_photo(thread_id, who, body.location, data, catalogs),
                catalogs,
            )
        except (binascii.Error, BadPhotoError):
            raise HTTPException(400, "send a JPEG photo under 4 MB") from None

    @app.post("/api/v1/recipes/import")
    def import_pasted(body: RecipeText, who: str = Depends(customer)) -> dict:
        return asdict(session.import_recipe(body.text, body.source_url))

    @app.get("/api/v1/profile")
    def profile(who: str = Depends(customer)) -> Settings:
        return _settings(session.get_profile(who))

    @app.put("/api/v1/profile")
    def save_profile(body: Settings, who: str = Depends(customer)) -> Settings:
        return _settings(session.save_profile(who, body.avoid, body.diet, body.household_size))

    @app.get("/api/v1/choices")
    def choices(who: str = Depends(customer)) -> list[dict]:
        """Choices recorded for this customer, such as ignoring an allergy for a recipe."""
        return [
            {"at": e.at.isoformat(), "kind": e.kind, "data": e.data}
            for e in session.my_choices(who)
        ]

    @app.post("/api/v1/feedback/not-found", status_code=204)
    def not_found(body: NotFound, who: str = Depends(customer)) -> None:
        if not session.report_not_found(who, body.store_id, body.sku):
            raise HTTPException(404, "no such product")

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
