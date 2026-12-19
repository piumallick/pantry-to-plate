"""Preferences said in chat: kept for good unless the customer says not to.

Chat can add an allergy but never remove one. A misread sentence must not be able to
make unsafe food look safe, so removing is done in the settings form.
"""

from __future__ import annotations

from collections.abc import Mapping

from pantry_agent.core.model import ParsedMessage
from pantry_agent.core.ports import ProfileRepo, UserProfile


def changes(parsed: ParsedMessage) -> dict:
    """What the message sets, as plain JSON values."""
    found: dict = {}
    if parsed.avoid:
        found["avoid"] = sorted(a.value for a in parsed.avoid)
    if parsed.diet:
        found["diet"] = parsed.diet.value
    if parsed.household_size:
        found["household_size"] = parsed.household_size
    return found


def apply(profile: UserProfile, found: Mapping) -> UserProfile:
    if not found:
        return profile
    update = dict(found)
    update["avoid"] = sorted({a.value for a in profile.avoid} | set(found.get("avoid", [])))
    return UserProfile.model_validate(profile.model_dump(mode="json") | update)


class ForThisChat:
    """The saved profile plus what they asked us to use in this conversation only."""

    def __init__(self, saved: ProfileRepo, extra: Mapping) -> None:
        self._saved, self._extra = saved, extra

    def get(self, customer_ref: str) -> UserProfile:
        return apply(self._saved.get(customer_ref), self._extra)


def note(parsed: ParsedMessage) -> str:
    """Tells them what we did, so a misreading can be put right. Empty if nothing."""
    said = []
    if parsed.avoid:
        said.append(
            "allergy to " + ", ".join(sorted(a.value.replace("_", " ") for a in parsed.avoid))
        )
    if parsed.diet:
        said.append(parsed.diet.value)
    if parsed.household_size:
        said.append(f"cooking for {parsed.household_size}")
    lines = []
    if said:
        where = "For this chat only" if parsed.dont_save else "Saved to your preferences"
        lines.append(f"{where}: {'; '.join(said)}. Change this under Allergies & diet.")
    if parsed.unknown_allergies:
        names = ", ".join(parsed.unknown_allergies)
        lines.append(f"I can't filter for “{names}”, so please check ingredients yourself.")
    if parsed.removes_preference:
        lines.append("I don't remove allergies or diets from chat. Use Allergies & diet.")
    return "\n".join(lines)
