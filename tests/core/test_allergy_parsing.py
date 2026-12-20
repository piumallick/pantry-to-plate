"""The few-shot examples and allergy test messages. No real model is called here."""

import json

from examples.score_allergy_parsing import CASES, score
from pantry_agent.core import parse_examples
from pantry_agent.core.domain.ingredients import Allergen
from pantry_agent.core.llm_model import LLMModel
from pantry_agent.core.model import ParsedMessage

cases = json.loads(CASES.read_text())


class Answers:
    """A model that replies from a table."""

    def __init__(self, table):
        self.table = table

    def parse_message(self, text, known_names):
        return self.table[text]


def perfect():
    return {
        c["text"]: ParsedMessage(
            intent="other",
            avoid=c["avoid"],
            unknown_allergies=c["unknown"],
            removes_preference=c["removes"],
            dont_save=c["this_chat_only"],
        )
        for c in cases
    }


def test_every_example_is_a_valid_reply():
    for _, reply in parse_examples.EXAMPLES:
        assert ParsedMessage.model_validate_json(json.dumps(reply))


def test_the_test_messages_are_valid_and_cover_every_allergen():
    assert {a for c in cases for a in c["avoid"]} == {a.value for a in Allergen}
    assert not {c["text"] for c in cases} & {text for text, _ in parse_examples.EXAMPLES}


def test_the_examples_are_sent_with_the_prompt():
    class Chat:
        def complete(self, tier, system, user, image=None):
            self.system = system
            return '{"intent": "other"}'

    chat = Chat()
    LLMModel(chat).parse_message("hello", ["rice"])
    assert parse_examples.as_prompt() in chat.system


def test_scoring_tells_a_missed_allergy_from_an_invented_one():
    table = perfect()
    assert not any(score(Answers(table), cases, []).values())
    table["I'm allergic to peanuts"] = ParsedMessage(intent="other")
    table["I don't like mushrooms"] = ParsedMessage(intent="other", avoid=["soy"])
    wrong = score(Answers(table), cases, [])
    assert wrong["missed"] == ["I'm allergic to peanuts"]
    assert wrong["added"] == ["I don't like mushrooms"]
