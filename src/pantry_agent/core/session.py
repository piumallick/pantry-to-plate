"""The contract with the app: text or a button press in, text and A2UI out."""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable, Collection, Iterator
from contextlib import ExitStack, contextmanager
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Literal

from langgraph.types import Command
from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from pantry_agent.core import audit
from pantry_agent.core.domain.ingredients import Allergen, Diet
from pantry_agent.core.events import NOT_FOUND
from pantry_agent.core.images import strip_jpeg_metadata
from pantry_agent.core.model import ModelClient, ModelError
from pantry_agent.core.ports import (
    ConversationIndex,
    GeoPoint,
    Ports,
    TurnLock,
    UserProfile,
)
from pantry_agent.core.recipe_import import ImportResult, import_recipe
from pantry_agent.core.ui.composers import ALL_CATALOGS, fallback_text, transition
from pantry_agent.core.ui.maps import MapDrawer, schematic

log = logging.getLogger(__name__)


class _Action(BaseModel):
    name: str
    surfaceId: str
    sourceComponentId: str
    timestamp: datetime
    context: dict[str, Any]


class _ClientMessage(BaseModel):
    version: Literal["1.0"]
    action: _Action


# Codes that point at a place in a message we sent.
_PLACED_ERRORS = {"VALIDATION_FAILED", "UNALLOWED_PARENT", "UNALLOWED_CHILD"}


class _Error(BaseModel):
    code: str = Field(min_length=1, max_length=64)
    message: str = Field(max_length=2000)
    surfaceId: str | None = Field(default=None, max_length=200)
    functionCallId: str | None = Field(default=None, max_length=200)
    path: str | None = Field(default=None, max_length=500)

    @model_validator(mode="after")
    def _shape(self):
        if self.code in _PLACED_ERRORS:
            if self.surfaceId is None or self.path is None:
                raise ValueError("needs surfaceId and path")
        elif (self.surfaceId is None) == (self.functionCallId is None):
            raise ValueError("needs exactly one of surfaceId and functionCallId")
        return self


class _ClientError(BaseModel):
    model_config = ConfigDict(extra="forbid")

    version: Literal["1.0"]
    error: _Error


@dataclass(frozen=True)
class Turn:
    text: str
    a2ui: list[dict] = field(default_factory=list)


def _rows(context: dict, key: str) -> list[dict]:
    value = context.get(key)
    return [r for r in value if isinstance(r, dict)] if isinstance(value, list) else []


def _ticked(context: dict, key: str, flag: str, value: str = "ingredient_id") -> list:
    return [r.get(value) for r in _rows(context, key) if r.get(flag) is True]


def _picked(value: Any) -> Any:
    """A ChoicePicker writes a list even when only one choice is allowed."""
    return value[0] if isinstance(value, list) and value else value


def _pantry_row(row: dict) -> dict:
    """The amount arrives as typed text. Anything but a positive number means unknown."""
    try:
        amount = float(row.get("amount") or 0)
    except (TypeError, ValueError):
        amount = 0.0
    known = 0 < amount < float("inf")
    return {
        "ingredient_id": row.get("ingredient_id"),
        "name": row.get("name"),
        "amount": amount if known else None,
        "unit": _picked(row.get("unit")) if known else None,
    }


# Nothing is waiting for an answer, so whatever was being cooked is finished with.
_FRESH = {
    "recipe_id": None,
    "meal_ids": [],
    "meals_wanted": None,
    "side_ids": [],
    "swapped": [],
    "confirmed": [],
    "denied": [],
    # A choice about one recipe, such as ignoring an allergy, ends with that conversation turn.
    "adapted": {},
    "blocked": [],
    "ignored": {},
    "override_for": "",
    "withheld": {},
    "warning": "",
}

# (screen, button) -> the answer the graph expects. Anything else is ignored.
_ANSWERS = {
    ("PantryConfirm", "confirm_pantry"): lambda c: {
        # No list at all is a broken message, not an emptied pantry.
        "items": [_pantry_row(r) for r in _rows(c, "items") if r.get("include", True)]
        if isinstance(c.get("items"), list)
        else None
    },
    ("RecipeCardList", "pick_recipe"): lambda c: {"recipe_id": c.get("recipe_id")},
    ("RecipeCardList", "override_allergy"): lambda c: {"override_recipe_id": c.get("recipe_id")},
    ("AllergyOverride", "confirm_override"): lambda c: {
        "confirm": True,
        "understood": c.get("understood") is True,
    },
    ("AllergyOverride", "cancel_override"): lambda c: {"confirm": False},
    ("MealPlan", "plan_meals"): lambda c: {"meal_ids": _ticked(c, "meals", "chosen", "id")},
    ("SidesCarousel", "choose_sides"): lambda c: {"side_ids": _ticked(c, "sides", "chosen", "id")},
    ("SidesCarousel", "skip_sides"): lambda c: {"side_ids": []},
    ("ItemCheck", "check_items"): lambda c: {
        "have": _ticked(c, "items", "have"),
        "use_swaps": _ticked(c, "swaps", "use"),
    },
    ("PlanComparison", "choose_plan"): lambda c: {"option_id": str(c.get("option_id"))},
    ("CartReview", "change_slot"): lambda c: {"slot_id": str(_picked(c.get("slot")))},
    ("CartReview", "confirm_order"): lambda c: (
        {"confirm": True, "token": str(c.get("token"))}
        | ({"slot_id": str(_picked(c["slot"]))} if "slot" in c else {})
    ),
    ("CartReview", "cancel_order"): lambda c: {"confirm": False},
}


# Shown after a step finishes, to say what happens next.
_PROGRESS = {
    "confirm_pantry": "Looking for recipes...",
    "pick_meals": "Adding up your ingredients...",
    "check_items": "Comparing nearby stores...",
    "choose_plan": "Preparing your choice...",
}


class BusyError(RuntimeError):
    """The conversation is still working on an earlier message."""


class LocalTurnLock:
    """For a single server. With several, use one they share."""

    def __init__(self) -> None:
        self._busy: set[str] = set()
        self._guard = threading.Lock()

    @contextmanager
    def hold(self, thread_id: str) -> Iterator[bool]:
        with self._guard:
            got = thread_id not in self._busy
            self._busy.add(thread_id)
        try:
            yield got
        finally:
            if got:
                with self._guard:
                    self._busy.discard(thread_id)


class LocalConversations:
    def __init__(self) -> None:
        self._owner: dict[str, str] = {}

    def record(self, customer_ref: str, thread_id: str) -> None:
        self._owner[thread_id] = customer_ref

    def threads(self, customer_ref: str) -> list[str]:
        return [t for t, owner in self._owner.items() if owner == customer_ref]

    def forget(self, thread_id: str) -> None:
        self._owner.pop(thread_id, None)


class AgentSession:
    """`thread_id` names a conversation, `customer_ref` comes from the login.

    The stream_* methods yield events as they happen:
        {"type": "progress", "text": ...}   {"type": "a2ui", "message": ...}
        {"type": "note", "text": ...}       something we saved about them
        {"type": "text", "text": ...}       (always the last one; includes any note)
    send_* collect the same events into one Turn.

    A conversation handles one message at a time. Refusals (someone else's
    conversation, busy, a bad photo) are raised by the first item, before
    anything is sent, so a caller can still answer with an error status.
    """

    def __init__(
        self,
        graph: Any,
        model: ModelClient | None = None,
        known_names: list[str] | None = None,
        lock: TurnLock | None = None,
        conversations: ConversationIndex | None = None,
        ports: Ports | None = None,
        maps: MapDrawer = schematic,
    ) -> None:
        """model and known_names are only needed for photos."""
        self._graph = graph
        self._model = model
        self._known_names = known_names or []
        self._lock = lock or LocalTurnLock()
        self._conversations = conversations or LocalConversations()
        self._ports = ports
        self._maps = maps

    def send_text(
        self,
        thread_id: str,
        customer_ref: str,
        location: GeoPoint,
        text: str,
        catalogs: Collection[str] = ALL_CATALOGS,
        may_order: bool = True,
    ) -> Turn:
        events = self.stream_text(thread_id, customer_ref, location, text, catalogs, may_order)
        return _collect(events)

    def waiting(self, thread_id: str, customer_ref: str) -> bool:
        """True if the conversation is paused at a screen."""
        return self._open(thread_id, customer_ref)[1] is not None

    def send_action(
        self,
        thread_id: str,
        customer_ref: str,
        message: dict,
        catalogs: Collection[str] = ALL_CATALOGS,
    ) -> Turn:
        return _collect(self.stream_action(thread_id, customer_ref, message, catalogs))

    def erase_customer(self, customer_ref: str) -> None:
        """Delete their conversations, saved pantry and profile, allergies included.

        Orders already placed belong to the order system and are not touched.
        Raises BusyError, deleting nothing, if a conversation is mid-turn.
        """
        if self._ports is None:
            raise RuntimeError("this session was built without access to stored data")
        threads = self._conversations.threads(customer_ref)
        with ExitStack() as held:
            if not all([held.enter_context(self._lock.hold(t)) for t in threads]):
                raise BusyError("a conversation is still being worked on")
            for thread_id in threads:
                self._graph.checkpointer.delete_thread(thread_id)
                self._conversations.forget(thread_id)
            self._ports.pantry.save(customer_ref, [])
            self._ports.profiles.delete(customer_ref)
            if self._ports.events:
                self._ports.events.forget(customer_ref)
            if self._ports.audit:  # kept for a year, but no longer linked to this person
                self._ports.audit.unlink(customer_ref)

    def get_profile(self, customer_ref: str) -> UserProfile:
        return self._ports.profiles.get(customer_ref)

    def save_profile(
        self,
        customer_ref: str,
        avoid: Collection[Allergen],
        diet: Diet,
        household_size: int | None,
    ) -> UserProfile:
        """Changes only what the customer can set; the rest of their profile stays."""
        changes = {"avoid": frozenset(avoid), "diet": diet, "household_size": household_size}
        before = self.get_profile(customer_ref)
        profile = before.model_copy(update=changes)
        self._ports.profiles.save(customer_ref, profile)
        if (before.avoid, before.diet) != (profile.avoid, profile.diet) and self._ports.audit:
            try:
                self._ports.audit.record(
                    customer_ref,
                    audit.ALLERGIES_CHANGED,
                    {
                        "source": "settings",
                        "before": sorted(a.value for a in before.avoid),
                        "after": sorted(a.value for a in profile.avoid),
                        "diet_before": before.diet.value,
                        "diet_after": profile.diet.value,
                    },
                )
            except Exception:
                log.exception("could not write audit entry")
        return profile

    def my_choices(self, customer_ref: str) -> list[audit.AuditEntry]:
        """The audit entries that belong to this customer, oldest first."""
        if self._ports is None or self._ports.audit is None:
            return []
        return self._ports.audit.entries(customer_ref=customer_ref)

    def import_recipe(self, text: str, source_url: str = "") -> ImportResult:
        """Queue a pasted recipe for review."""
        return import_recipe(self._model, self._ports, text, source_url)

    def report_not_found(self, customer_ref: str, store_id: str, sku: str) -> bool:
        """False if we sell no such product. Stock estimates and staff reports use these."""
        if sku not in {p.sku for p in self._ports.catalog.products()}:
            return False
        if self._ports.events:
            self._ports.events.record(customer_ref, NOT_FOUND, {"store_id": store_id, "sku": sku})
        return True

    def _one_at_a_time(self, thread_id: str, start: Callable[[], Iterator[dict]]) -> Iterator[dict]:
        with self._lock.hold(thread_id) as free:
            if not free:
                raise BusyError("still working on the last message")
            yield from start()

    def stream_text(
        self,
        thread_id: str,
        customer_ref: str,
        location: GeoPoint,
        text: str,
        catalogs: Collection[str] = ALL_CATALOGS,
        may_order: bool = True,
    ) -> Iterator[dict]:
        """may_order=False starts a conversation that can never reach an order."""
        return self._one_at_a_time(
            thread_id,
            lambda: self._text(thread_id, customer_ref, location, text, catalogs, may_order),
        )

    def _text(
        self,
        thread_id: str,
        customer_ref: str,
        location: GeoPoint,
        text: str,
        catalogs: Collection[str],
        may_order: bool,
    ) -> Iterator[dict]:
        config, pending = self._open(thread_id, customer_ref)
        if pending:
            return self._run(Command(resume={"text": text}), config, pending, catalogs)
        # Conversations are stored, so keep only about 100 m of precision.
        coarse = {"lat": round(location.lat, 3), "lon": round(location.lon, 3)}
        start = {"customer_ref": customer_ref, "location": coarse, "message": text}
        if not may_order:
            start["no_ordering"] = True
        return self._run(_FRESH | start, config, None, catalogs)

    def send_photo(
        self,
        thread_id: str,
        customer_ref: str,
        location: GeoPoint,
        photo: bytes,
        catalogs: Collection[str] = ALL_CATALOGS,
    ) -> Turn:
        return _collect(self.stream_photo(thread_id, customer_ref, location, photo, catalogs))

    def stream_photo(
        self,
        thread_id: str,
        customer_ref: str,
        location: GeoPoint,
        photo: bytes,
        catalogs: Collection[str] = ALL_CATALOGS,
    ) -> Iterator[dict]:
        """The photo is read here and dropped: only the names seen enter the conversation."""
        return self._one_at_a_time(
            thread_id, lambda: self._photo(thread_id, customer_ref, location, photo, catalogs)
        )

    def _photo(
        self,
        thread_id: str,
        customer_ref: str,
        location: GeoPoint,
        photo: bytes,
        catalogs: Collection[str],
    ) -> Iterator[dict]:
        config, pending = self._open(thread_id, customer_ref)
        clean = strip_jpeg_metadata(photo)  # raises before anything is streamed
        return self._look(clean, customer_ref, location, config, pending, catalogs)

    def _look(self, photo, customer_ref, location, config, pending, catalogs) -> Iterator[dict]:
        if self._model is None:
            yield from _say("Photos aren't available right now. Please type what you have.")
            return
        yield {"type": "progress", "text": "Looking at your photo..."}
        try:
            seen = self._model.identify(photo, self._known_names)
        except ModelError:
            yield from _say("I couldn't read that photo just now. Please try again.")
            return
        if not seen:
            yield from _say("I couldn't spot any food in that photo.")
            return
        if pending:
            value = Command(resume={"photo_names": seen})
        else:
            coarse = {"lat": round(location.lat, 3), "lon": round(location.lon, 3)}
            start = {"customer_ref": customer_ref, "location": coarse, "message": ""}
            value = _FRESH | start | {"photo_names": seen}
        yield from self._run(value, config, pending, catalogs)

    def stream_action(
        self,
        thread_id: str,
        customer_ref: str,
        message: dict,
        catalogs: Collection[str] = ALL_CATALOGS,
    ) -> Iterator[dict]:
        return self._one_at_a_time(
            thread_id, lambda: self._action(thread_id, customer_ref, message, catalogs)
        )

    def _action(
        self, thread_id: str, customer_ref: str, message: dict, catalogs: Collection[str]
    ) -> Iterator[dict]:
        config, pending = self._open(thread_id, customer_ref)
        if "error" in message:
            return _renderer_error(message, pending)
        try:
            action = _ClientMessage.model_validate(message).action
        except ValidationError:
            return _say("Sorry, I couldn't read that.")
        # Buttons on older screens stay visible in a chat; they must not do anything.
        if not pending or action.surfaceId != _surface_id(pending):
            return _say("That screen is out of date. Please use the latest one.")
        answer = _ANSWERS.get((pending.value["surface"], action.name))
        if answer is None:
            return _say("Sorry, that button doesn't do anything here.")
        return self._run(Command(resume=answer(action.context)), config, pending, catalogs)

    def _open(self, thread_id: str, customer_ref: str):
        config = {"configurable": {"thread_id": thread_id}}
        state = self._graph.get_state(config)
        owner = state.values.get("customer_ref")
        if owner is not None and owner != customer_ref:
            raise PermissionError("this conversation belongs to someone else")
        self._conversations.record(customer_ref, thread_id)
        return config, state.interrupts[0] if state.interrupts else None

    def _run(
        self, value: Any, config: dict, before: Any, catalogs: Collection[str]
    ) -> Iterator[dict]:
        """`before` is the screen the renderer has now, if any."""
        yield {"type": "progress", "text": "Working on it..."}
        note = ""
        for chunk in self._graph.stream(value, config, stream_mode="updates"):
            for node, update in chunk.items():
                if node == "understand" and update and update.get("note"):
                    note = update["note"]
                    yield {"type": "note", "text": note}
                if node in _PROGRESS:
                    yield {"type": "progress", "text": _PROGRESS[node]}
        state = self._graph.get_state(config)
        pending = state.interrupts[0] if state.interrupts else None
        old, new = (p and (p.value, _surface_id(p)) for p in (before, pending))
        for message in transition(old, new, catalogs, self._maps):
            yield {"type": "a2ui", "message": message}
        text = fallback_text(pending.value) if pending else state.values.get("reply", "")
        yield {"type": "text", "text": f"{note}\n{text}" if note else text}


def _renderer_error(message: dict, pending: Any) -> Iterator[dict]:
    """The renderer couldn't use something we sent. Record it and offer the text version.

    The conversation stays paused where it was.
    """
    try:
        error = _ClientError.model_validate(message).error
    except ValidationError:
        return _say("Sorry, I couldn't read that.")
    # %r keeps anything the client wrote on one log line.
    log.warning(
        "renderer error %r surface=%r path=%r: %r",
        error.code,
        error.surfaceId,
        error.path,
        error.message[:200],
    )
    if not pending or error.surfaceId != _surface_id(pending):
        return _say("")
    return _say(
        "That screen couldn't be shown. Here it is as text:\n" + fallback_text(pending.value)
    )


def _say(text: str) -> Iterator[dict]:
    yield {"type": "text", "text": text}


def _collect(events: Iterator[dict]) -> Turn:
    text, a2ui = "", []
    for event in events:
        if event["type"] == "a2ui":
            a2ui.append(event["message"])
        elif event["type"] == "text":
            text = event["text"]
    return Turn(text, a2ui)


def _surface_id(pending: Any) -> str:
    # A screen that can be redrawn in place names itself; others are new each time.
    return f"s_{pending.value.get('surface_id') or pending.id}"
