"""Worked examples for the message-parsing prompt, mostly about allergies.

Fields left out of a reply keep their defaults. Don't copy messages from the test set
(tests/data/allergy_messages.json) into here, or the score stops meaning anything.
"""

from __future__ import annotations

import json

EXAMPLES: tuple[tuple[str, dict], ...] = (
    (
        "My husband can't have dairy. What can I make tonight?",
        {"intent": "recipes", "avoid": ["milk"]},
    ),
    (
        "We've got a nut allergy in the house",
        {"intent": "other", "avoid": ["tree_nut", "peanut"]},
    ),
    (
        "I have eggs and spinach. I'm coeliac.",
        {
            "intent": "pantry",
            "items": [
                {"name": "eggs", "amount": None, "unit": ""},
                {"name": "spinach", "amount": None, "unit": ""},
            ],
            "avoid": ["wheat"],
        },
    ),
    (
        "Mustard makes me very ill",
        {"intent": "other", "unknown_allergies": ["mustard"]},
    ),
    (
        "Turns out she isn't allergic to sesame after all",
        {"intent": "other", "removes_preference": True},
    ),
    (
        "A friend with a shellfish allergy is over tonight, what should I cook?",
        {"intent": "recipes", "avoid": ["shellfish"], "dont_save": True},
    ),
    ("I really don't like fish. Any dinner ideas?", {"intent": "recipes"}),
    # Asking about an allergy is not saying that anyone here has it.
    ("Would these noodles be all right for people with a sesame allergy?", {"intent": "other"}),
    ("I have soy sauce and some peanuts", {
        "intent": "pantry",
        "items": [
            {"name": "soy sauce", "amount": None, "unit": ""},
            {"name": "peanuts", "amount": None, "unit": ""},
        ],
    }),
)  # fmt: skip


def as_prompt() -> str:
    shown = (f"Message: {text}\nReply: {json.dumps(reply)}" for text, reply in EXAMPLES)
    return "Examples:\n\n" + "\n\n".join(shown)
