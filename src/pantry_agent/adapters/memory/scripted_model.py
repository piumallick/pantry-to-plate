"""A rule-based stand-in for the language model. It understands very little on purpose.

Handles messages like "I have 2 lb chicken thighs, some rice and garlic" and
"what can I cook in 30 minutes?". Replaced by a real model in step 8.
"""

from __future__ import annotations

import re

from pantry_agent.core.explain import template
from pantry_agent.core.model import ParsedItem, ParsedMessage


def _named_dish(text: str) -> str:
    """The dish in "I want to cook X" or "a recipe for X"; empty if none is named."""
    found = re.search(
        r"\b(?:cook|make|bake|recipe for)\b\s+(?:(?:a|an|some|the)\s+)?"
        r"(.+?)(?: in \d+| for \w+| tonight| today|[.?!,]|$)",
        text,
    )
    dish = found[1].strip() if found else ""
    vague = r"(in|with|for|tonight|today|dinner|lunch|me|it|now|under|something)\b"
    return "" if re.match(vague, dish) else dish


class ScriptedModel:
    def identify(self, image: bytes, known_names: list[str]) -> list[str]:
        return ["chicken thighs", "garlic"]  # it can't see; fixed answer for local work

    def explain(self, facts: dict) -> str:
        return template(facts)

    def parse_message(self, text: str, known_names: list[str]) -> ParsedMessage:
        lowered = text.lower()
        time = re.search(r"(\d+)\s*min", lowered)
        max_time = int(time.group(1)) if time else None

        if re.search(r"\b(my pantry|saved (pantry|list))\b", lowered):
            return ParsedMessage(intent="saved")
        if re.search(r"\b(purchases|i bought|did i buy)\b", lowered):
            return ParsedMessage(intent="history")
        listing = re.search(r"\b(?:i have|i've got|i got)\b(.*)", lowered)
        if listing:
            parts = re.split(r",|\band\b|[.;?!]", listing.group(1))
            items = tuple(i for p in parts if (i := self._item(p, known_names)))
            return ParsedMessage(intent="pantry", items=items, max_time_min=max_time)
        if re.search(r"\b(cook|recipe|recipes|dinner|make|bake)\b", lowered):
            wanted = re.search(r"something (.+?)(?: in \d+| for \w+|[.?!,]|$)", lowered)
            craving = wanted[1] if wanted else _named_dish(lowered)
            return ParsedMessage(intent="recipes", max_time_min=max_time, craving=craving)
        return ParsedMessage(intent="other")

    def _item(self, part: str, known_names: list[str]) -> ParsedItem | None:
        part = re.sub(r"^\s*(some|a|an|also|already)\b", "", part.strip()).strip()
        if not part:
            return None
        amount, unit = None, ""
        number = re.match(r"(\d+(?:\.\d+)?)\s*(lbs?|oz|cups?|kg|g)?\b\s*(?:of\s+)?(.*)", part)
        if number:
            amount, unit, part = float(number[1]), number[2] or "", number[3]
        # Longest known name first, so "garlic clove" wins over "garlic".
        for name in sorted(known_names, key=len, reverse=True):
            if re.search(rf"\b{re.escape(name)}(?:e?s)?\b", part):
                part = name
                break
        return ParsedItem(name=part.strip(), amount=amount, unit=unit) if part else None
