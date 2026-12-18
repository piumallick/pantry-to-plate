"""The contract with the app: text or a button press in, text and A2UI out."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Literal

from langgraph.types import Command
from pydantic import BaseModel, ValidationError

from pantry_agent.core.ports import GeoPoint
from pantry_agent.core.ui.composers import compose, fallback_text


class _Action(BaseModel):
    name: str
    surfaceId: str
    sourceComponentId: str
    timestamp: datetime
    context: dict[str, Any]


class _ClientMessage(BaseModel):
    version: Literal["1.0"]
    action: _Action


@dataclass(frozen=True)
class Turn:
    text: str
    a2ui: list[dict] = field(default_factory=list)


def _rows(context: dict, key: str) -> list[dict]:
    value = context.get(key)
    return [r for r in value if isinstance(r, dict)] if isinstance(value, list) else []


def _ticked(context: dict, key: str, flag: str) -> list:
    return [r.get("ingredient_id") for r in _rows(context, key) if r.get(flag) is True]


# (screen, button) -> the answer the graph expects. Anything else is ignored.
_ANSWERS = {
    ("PantryConfirm", "confirm_pantry"): lambda c: {
        "items": [r for r in _rows(c, "items") if r.get("include", True)]
    },
    ("RecipeCardList", "pick_recipe"): lambda c: {"recipe_id": c.get("recipe_id")},
    ("SidesCarousel", "choose_sides"): lambda c: {"side_ids": c.get("side_ids")},
    ("SidesCarousel", "skip_sides"): lambda c: {"side_ids": []},
    ("ItemCheck", "check_items"): lambda c: {
        "have": _ticked(c, "items", "have"),
        "use_swaps": _ticked(c, "swaps", "use"),
    },
    ("PlanComparison", "choose_plan"): lambda c: {"option_id": str(c.get("option_id"))},
    ("CartReview", "change_slot"): lambda c: {"slot_id": str(c.get("slot_id"))},
    ("CartReview", "confirm_order"): lambda c: {"confirm": True, "token": str(c.get("token"))},
    ("CartReview", "cancel_order"): lambda c: {"confirm": False},
}


class AgentSession:
    """`thread_id` names a conversation, `customer_ref` comes from the login."""

    def __init__(self, graph: Any) -> None:
        self._graph = graph

    def send_text(self, thread_id: str, customer_ref: str, location: GeoPoint, text: str) -> Turn:
        config, pending = self._open(thread_id, customer_ref)
        if pending:
            return self._run(Command(resume={"text": text}), config)
        # Conversations are stored, so keep only about 100 m of precision.
        coarse = {"lat": round(location.lat, 3), "lon": round(location.lon, 3)}
        start = {"customer_ref": customer_ref, "location": coarse, "message": text}
        return self._run(start, config)

    def send_action(self, thread_id: str, customer_ref: str, message: dict) -> Turn:
        config, pending = self._open(thread_id, customer_ref)
        try:
            action = _ClientMessage.model_validate(message).action
        except ValidationError:
            return Turn("Sorry, I couldn't read that.")
        # Buttons on older screens stay visible in a chat; they must not do anything.
        if not pending or action.surfaceId != _surface_id(pending):
            return Turn("That screen is out of date. Please use the latest one.")
        answer = _ANSWERS.get((pending.value["surface"], action.name))
        if answer is None:
            return Turn("Sorry, that button doesn't do anything here.")
        return self._run(Command(resume=answer(action.context)), config)

    def _open(self, thread_id: str, customer_ref: str):
        config = {"configurable": {"thread_id": thread_id}}
        state = self._graph.get_state(config)
        owner = state.values.get("customer_ref")
        if owner is not None and owner != customer_ref:
            raise PermissionError("this conversation belongs to someone else")
        return config, state.interrupts[0] if state.interrupts else None

    def _run(self, value: Any, config: dict) -> Turn:
        result = self._graph.invoke(value, config)
        if interrupts := result.get("__interrupt__"):
            pending = interrupts[0]
            screen = pending.value
            return Turn(fallback_text(screen), compose(screen, _surface_id(pending)))
        return Turn(result.get("reply", ""))


def _surface_id(pending: Any) -> str:
    return f"s_{pending.id}"
