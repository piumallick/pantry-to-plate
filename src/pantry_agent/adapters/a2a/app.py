"""A2A (Agent2Agent) interface, so another agent can talk to this one.

    GET  /.well-known/agent-card.json   what this agent can do (no login needed)
    POST /a2a                           JSON-RPC, A2A 1.0

A message carries a text part, or a data part holding an A2UI 1.0 client "action" message
to answer the screen we are waiting on. The first message of a conversation also needs a
data part {"location": {"lat": ..., "lon": ...}}. A task that is "input required" is paused
at a screen (sent as A2UI data parts) or needs the location.

Trust is the same as the HTTP interface: the edge checks who is calling, then sets
X-Customer-Ref and proves itself with X-Edge-Key. This interface never places orders.

Tasks are held in this server's memory: they are lost on restart and not shared between
servers.
"""

from __future__ import annotations

import asyncio
import hmac
import json
import re
from pathlib import Path

from a2a.auth.user import User
from a2a.helpers.proto_helpers import new_data_part, new_task, new_text_part
from a2a.server.agent_execution import AgentExecutor, RequestContext
from a2a.server.events import EventQueue
from a2a.server.request_handlers import DefaultRequestHandler
from a2a.server.routes import create_agent_card_routes, create_jsonrpc_routes
from a2a.server.routes.common import DefaultServerCallContextBuilder
from a2a.server.tasks import InMemoryTaskStore, TaskUpdater
from a2a.types.a2a_pb2 import AgentCard, Part, TaskState
from fastapi import FastAPI
from google.protobuf.json_format import MessageToDict, ParseDict
from pydantic import ValidationError
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.routing import Route

from pantry_agent.core.ports import GeoPoint
from pantry_agent.core.session import AgentSession, BusyError, Turn

CARD_PATH = Path(__file__).with_name("agent_card.json")
A2UI_TYPE = "application/a2ui+json"
MAX_TEXT = 2000
# Buttons that spend money. The core never shows their screen here; this is a second lock.
_ORDERING = {"confirm_order", "change_slot"}
_CONTEXT_ID = re.compile(r"^[A-Za-z0-9_-]{8,64}$")


def agent_card(url: str) -> AgentCard:
    data = json.loads(CARD_PATH.read_text())
    data["supportedInterfaces"][0]["url"] = url
    return ParseDict(data, AgentCard())  # refuses fields the protocol doesn't have


class _Customer(User):
    def __init__(self, ref: str) -> None:
        self._ref = ref

    @property
    def is_authenticated(self) -> bool:
        return True

    @property
    def user_name(self) -> str:
        return self._ref  # the task store shows each customer only their own tasks


class _FromEdge(DefaultServerCallContextBuilder):
    def build_user(self, request: Request) -> User:
        return _Customer(request.headers["x-customer-ref"])


def _read(context: RequestContext) -> tuple[str, dict | None, GeoPoint | None]:
    """(text, A2UI action message, location) from the incoming message."""
    texts, action, location = [], None, None
    for part in context.message.parts:
        if part.HasField("text"):
            texts.append(part.text)
        elif part.HasField("data"):
            data = MessageToDict(part.data)
            if not isinstance(data, dict):
                raise ValueError("a data part must be an object")
            if "action" in data:
                action = {"version": data.get("version"), "action": data["action"]}
            if "location" in data:
                location = GeoPoint.model_validate(data["location"])
    text = "\n".join(texts).strip()
    if len(text) > MAX_TEXT or not (text or action or location):
        raise ValueError(f"send up to {MAX_TEXT} characters of text, or an action")
    return text, action, location


class PantryExecutor(AgentExecutor):
    def __init__(self, session: AgentSession) -> None:
        self._session = session

    async def execute(self, context: RequestContext, event_queue: EventQueue) -> None:
        if context.current_task is None:
            submitted = TaskState.TASK_STATE_SUBMITTED
            await event_queue.enqueue_event(
                new_task(context.task_id, context.context_id, submitted)
            )
        task = TaskUpdater(event_queue, context.task_id, context.context_id)

        def say(text: str) -> object:
            return task.new_agent_message([new_text_part(text)])

        try:
            if not _CONTEXT_ID.match(context.context_id):
                raise ValueError("contextId must be 8 to 64 letters, digits, - or _")
            text, action, location = _read(context)
        except (ValueError, ValidationError) as error:
            reason = "location is not valid" if isinstance(error, ValidationError) else str(error)
            return await task.reject(say(reason))

        await task.start_work()
        customer = context.call_context.user.user_name
        try:
            turn, waiting = await asyncio.to_thread(
                self._turn, customer, context.context_id, text, action, location
            )
        except PermissionError:
            return await task.reject(say("That conversation belongs to someone else."))
        except BusyError:
            return await task.reject(say("Still working on the last message. Try again."))
        if turn is None:
            need = 'Send the customer\'s location as a data part: {"location": {"lat", "lon"}}.'
            return await task.requires_input(say(need))

        parts: list[Part] = [new_text_part(turn.text)]
        parts += [new_data_part(message, A2UI_TYPE) for message in turn.a2ui]
        await task.add_artifact(parts, name="reply")
        if waiting:
            await task.requires_input(say(turn.text))
        else:
            await task.complete(say(turn.text))

    def _turn(
        self,
        customer: str,
        context_id: str,
        text: str,
        action: dict | None,
        location: GeoPoint | None,
    ) -> tuple[Turn | None, bool]:
        """One turn of the conversation. No Turn means we need their location first."""
        # ":" can't appear in the HTTP interface's ids, so neither side reaches the other's.
        thread = f"a2a:{context_id}"
        if action is not None:
            name = action["action"].get("name") if isinstance(action["action"], dict) else None
            if name in _ORDERING:
                return Turn("Orders can only be placed by the customer in the app."), False
            turn = self._session.send_action(thread, customer, action)
        else:
            waiting = self._session.waiting(thread, customer)
            if not text or (location is None and not waiting):
                return None, True
            turn = self._session.send_text(
                thread, customer, location or GeoPoint(lat=0, lon=0), text, may_order=False
            )
        return turn, self._session.waiting(thread, customer)

    async def cancel(self, context: RequestContext, event_queue: EventQueue) -> None:
        await TaskUpdater(event_queue, context.task_id, context.context_id).cancel()


def add_a2a(app: FastAPI, session: AgentSession, edge_key: str, url: str) -> None:
    card = agent_card(url)
    handler = DefaultRequestHandler(PantryExecutor(session), InMemoryTaskStore(), card)
    (rpc,) = create_jsonrpc_routes(handler, "/a2a", context_builder=_FromEdge())

    async def guarded(request: Request):
        key = request.headers.get("x-edge-key", "")
        if not hmac.compare_digest(key.encode(), edge_key.encode()):
            return JSONResponse({"detail": "not from the edge"}, status_code=401)
        if not 1 <= len(request.headers.get("x-customer-ref", "")) <= 128:
            return JSONResponse({"detail": "no customer"}, status_code=401)
        return await rpc.endpoint(request)

    app.router.routes.extend(create_agent_card_routes(card))
    app.router.routes.append(Route("/a2a", guarded, methods=["POST"]))
