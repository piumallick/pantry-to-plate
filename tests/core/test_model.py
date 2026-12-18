"""The gateway and prompts, against a fake gateway. No network, no real model."""

import json

import httpx
import pytest
from langgraph.checkpoint.memory import InMemorySaver

from pantry_agent.adapters.gateway.client import GatewayChat
from pantry_agent.adapters.memory.orders import MemoryOrderGateway
from pantry_agent.adapters.memory.repos import sample_ports
from pantry_agent.adapters.memory.sample_metro import HOME
from pantry_agent.core.explain import explain_options, facts_for, is_faithful, template
from pantry_agent.core.graph import Deps, build_graph
from pantry_agent.core.llm_model import LLMModel
from pantry_agent.core.model import ModelError
from pantry_agent.core.orders import Confirmations
from pantry_agent.core.session import AgentSession

PANTRY_JSON = '{"intent": "pantry", "items": [{"name": "garlic", "amount": null, "unit": ""}]}'
MODELS = {"fast": "cat.schema.fast", "reasoning": "cat.schema.smart"}


def gateway(*replies):
    """Each reply is a string (model text) or an int (HTTP error). Records requests."""
    queue, seen = list(replies), []

    def handle(request):
        seen.append(request)
        reply = queue.pop(0)
        if isinstance(reply, int):
            return httpx.Response(reply)
        return httpx.Response(200, json={"choices": [{"message": {"content": reply}}]})

    chat = GatewayChat(
        "https://example.test/ai-gateway/mlflow/v1",
        "secret-token",
        MODELS,
        transport=httpx.MockTransport(handle),
    )
    return chat, seen


def test_request_shape():
    chat, seen = gateway("hi")
    assert chat.complete("fast", "sys", "user") == "hi"
    assert str(seen[0].url) == "https://example.test/ai-gateway/mlflow/v1/chat/completions"
    assert seen[0].headers["Authorization"] == "Bearer secret-token"
    assert json.loads(seen[0].content)["model"] == "cat.schema.fast"


def test_retries_once_then_gives_up_without_leaking_the_token():
    chat, seen = gateway(503, "ok")
    assert chat.complete("fast", "s", "u") == "ok"
    chat, seen = gateway(503, 503)
    with pytest.raises(ModelError) as error:
        chat.complete("fast", "s", "u")
    assert len(seen) == 2
    assert "secret" not in str(error.value)


def test_a_rejected_token_is_not_retried():
    chat, seen = gateway(401)
    with pytest.raises(ModelError):
        chat.complete("fast", "s", "u")
    assert len(seen) == 1


def test_plain_http_is_refused():
    with pytest.raises(ValueError):
        GatewayChat("http://example.test", "t", MODELS)


def test_from_env_names_what_is_missing():
    with pytest.raises(ModelError, match="PANTRY_GATEWAY_TOKEN"):
        GatewayChat.from_env({"PANTRY_GATEWAY_URL": "https://x"})


def test_fenced_json_is_accepted_and_bad_json_is_asked_again():
    chat, seen = gateway("sorry, what?", f"```json\n{PANTRY_JSON}\n```")
    parsed = LLMModel(chat).parse_message("I have garlic", ["garlic"])
    assert parsed.items[0].name == "garlic"
    assert len(seen) == 2


OPTION = {
    "labels": ["recommended"],
    "fulfillment": "in_store",
    "store_names": ["Elm Street Market"],
    "travel_min": 6,
    "price": "4.55",
    "fee": "0",
    "wait_hours": 0.0,
    "p_essentials": 0.9,
    "items": [],
    "skipped": [],
}
STORES = ["Elm Street Market", "Northgate Superstore"]


@pytest.mark.parametrize(
    ("text", "ok"),
    [
        ("Elm Street Market is best: $4.55 and 6 minutes.", True),
        ("Elm Street Market saves you 18 minutes.", False),  # invented number
        ("Go to Northgate instead for $4.55.", False),  # store not on offer
        ("", False),
    ],
)
def test_faithfulness_check(text, ok):
    assert is_faithful(text, facts_for([OPTION]), STORES) is ok


class _Says:
    def __init__(self, text):
        self.text = text

    def explain(self, facts):
        if self.text is None:
            raise ModelError("down")
        return self.text


@pytest.mark.parametrize("text", [None, "Only $1.00 today!"])
def test_bad_or_missing_explanation_falls_back(text):
    assert explain_options(_Says(text), [OPTION], STORES) == template(facts_for([OPTION]))


def session_with(chat):
    deps = Deps(sample_ports(), LLMModel(chat), MemoryOrderGateway(), Confirmations(b"k"))
    return AgentSession(build_graph(deps, InMemorySaver()))


def test_only_message_and_ingredient_names_reach_the_model():
    chat, seen = gateway(PANTRY_JSON)
    session_with(chat).send_text("t", "customer-12345", HOME, "I have garlic")
    sent = seen[0].content.decode()
    assert "customer-12345" not in sent
    assert str(HOME.lat) not in sent


def test_model_outage_gives_a_polite_reply():
    chat, _ = gateway(500, 500)
    turn = session_with(chat).send_text("t", "c1", HOME, "I have garlic")
    assert "try again" in turn.text
