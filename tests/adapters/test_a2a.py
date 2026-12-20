import asyncio

import httpx
import pytest
from a2a.client import ClientConfig, create_client
from a2a.helpers.proto_helpers import new_data_part, new_text_part
from fastapi.testclient import TestClient

from examples.a2a_client import LOCATION, Agent, answer, press
from pantry_agent.adapters.http.main import build_app

URL = "http://testserver"
KEY = "local-development-key"


@pytest.fixture
def app():
    return build_app({"PANTRY_DEV": "1", "PANTRY_A2A_URL": f"{URL}/a2a"})


def run(app, scenario, customer="cust-1", streaming=False):
    async def go():
        headers = {"X-Edge-Key": KEY, "X-Customer-Ref": customer}
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url=URL, headers=headers) as http:
            config = ClientConfig(httpx_client=http, streaming=streaming)
            return await scenario(Agent(await create_client(URL, config)))

    return asyncio.run(go())


def start(agent, text="I have garlic and rice"):
    return agent.send(new_text_part(text), new_data_part({"location": LOCATION}))


async def walk(agent, stop_at=None):
    """Answer screens until the conversation ends, or until one has `stop_at` in it."""
    state, text, screen = await start(agent)
    for _ in range(10):
        if not screen or (stop_at and stop_at in screen["dataModel"]):
            break
        name, context = answer(screen)
        state, text, screen = await agent.send(new_data_part(press(screen, name, context)))
    return state, text, screen


def test_the_card_is_public_and_says_it_does_not_order(app):
    card = TestClient(app).get("/.well-known/agent-card.json").json()
    assert card["supportedInterfaces"][0]["url"] == f"{URL}/a2a"
    assert "does not place orders" in card["description"]


def test_a_whole_conversation_ends_with_a_shopping_list(app):
    state, text, screen = run(app, walk)
    assert state == "TASK_STATE_COMPLETED" and screen is None
    assert "min of travel" in text


def test_streaming_works(app):
    async def one(agent):
        return [e async for e in _events(agent)]

    def _events(agent):
        from a2a.types.a2a_pb2 import Message, Role, SendMessageRequest

        message = Message(message_id="m1", role=Role.ROLE_USER, parts=[new_text_part("hello")])
        message.parts.append(new_data_part({"location": LOCATION}))
        return agent.client.send_message(SendMessageRequest(message=message))

    events = run(app, one, streaming=True)
    assert len(events) > 1


def test_a_delivery_choice_places_nothing_and_shows_no_cart(app):
    async def scenario(agent):
        state, text, screen = await walk(agent, stop_at="options")
        options = screen["dataModel"]["options"]
        delivery = next(o for o in options if o["fulfillment"] == "delivery")
        chosen = press(screen, "choose_plan", {"option_id": delivery["id"]})
        return await agent.send(new_data_part(chosen))

    state, text, screen = run(app, scenario)
    assert state == "TASK_STATE_COMPLETED" and screen is None
    assert "in the app" in text


def test_order_buttons_are_refused(app):
    async def scenario(agent):
        _, _, screen = await start(agent)
        return await agent.send(new_data_part(press(screen, "confirm_order", {"token": "x"})))

    assert "Orders can only be placed" in run(app, scenario)[1]


def test_the_first_message_needs_a_location(app):
    async def scenario(agent):
        return await agent.send(new_text_part("I have rice"))

    state, text, _ = run(app, scenario)
    assert state == "TASK_STATE_INPUT_REQUIRED" and "location" in text


def test_one_customer_cannot_use_anothers_conversation(app):
    async def mine(agent):
        await start(agent)
        return agent.context_id

    context_id = run(app, mine)

    async def theirs(agent):
        agent.context_id = context_id
        return await start(agent)

    state, text, screen = run(app, theirs, customer="intruder")
    assert state == "TASK_STATE_REJECTED" and screen is None


@pytest.mark.parametrize(
    "headers", [{}, {"X-Customer-Ref": "c"}, {"X-Edge-Key": "wrong", "X-Customer-Ref": "c"}]
)
def test_calls_that_skip_the_edge_are_refused(app, headers):
    body = {"jsonrpc": "2.0", "id": 1, "method": "SendMessage", "params": {}}
    assert TestClient(app).post("/a2a", json=body, headers=headers).status_code == 401


def test_it_is_off_unless_an_address_is_set():
    client = TestClient(build_app({"PANTRY_DEV": "1"}))
    assert client.get("/.well-known/agent-card.json").status_code == 404
