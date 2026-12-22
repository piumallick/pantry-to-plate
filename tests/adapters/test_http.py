import json
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

from pantry_agent.adapters.http.main import build_app
from pantry_agent.core.session import AgentSession, BusyError

KEY = "local-development-key"
HOME = {"lat": 41.88, "lon": -87.64}


@pytest.fixture
def client():
    return TestClient(build_app({"PANTRY_DEV": "1"}))


def headers(customer="cust-1", key=KEY):
    return {"X-Edge-Key": key, "X-Customer-Ref": customer}


def events(response):
    assert response.status_code == 200, response.text
    assert response.headers["content-type"].startswith("text/event-stream")
    return [json.loads(x[6:]) for x in response.text.split("\n\n") if x.startswith("data: ")]


def say(client, text, customer="cust-1", thread="thread-0001"):
    return client.post(
        f"/api/v1/conversations/{thread}/messages",
        json={"text": text, "location": HOME},
        headers=headers(customer),
    )


def press(client, screen, name, context, thread="thread-0001"):
    action = {
        "name": name,
        "surfaceId": screen["surfaceId"],
        "sourceComponentId": "ok",
        "timestamp": "2026-12-18T12:00:00Z",
        "context": context,
    }
    return client.post(
        f"/api/v1/conversations/{thread}/actions",
        json={"version": "1.0", "action": action},
        headers=headers(),
    )


def test_progress_comes_first_then_screen_text_and_done(client):
    got = events(say(client, "I have garlic"))
    assert [e["type"] for e in got] == ["progress", "a2ui", "text", "done"]


def test_a_button_press_continues_the_conversation(client):
    screen = events(say(client, "I have garlic"))[1]["message"]["createSurface"]
    got = events(press(client, screen, "confirm_pantry", {"items": screen["dataModel"]["items"]}))
    assert "Looking for recipes..." in [e.get("text") for e in got]
    assert "deleteSurface" in got[-4]["message"]
    main = got[-3]["message"]["createSurface"]["components"]
    assert any(c["id"] == "recipes" for c in main)


@pytest.mark.parametrize(
    "bad", [{}, headers(key="wrong-key-wrong-key"), {"X-Edge-Key": KEY}, {"X-Customer-Ref": "c"}]
)
def test_requests_that_skip_the_edge_are_refused(client, bad):
    response = client.post(
        "/api/v1/conversations/thread-0001/messages",
        json={"text": "hi", "location": HOME},
        headers=bad,
    )
    assert response.status_code == 401


def test_someone_elses_conversation_is_refused(client):
    say(client, "I have garlic")
    assert say(client, "hi", customer="intruder").status_code == 403


def test_oversized_text_and_odd_ids_are_rejected(client):
    assert say(client, "x" * 2001).status_code == 422
    assert say(client, "hi", thread="a b").status_code == 422


def test_a_crash_mid_stream_is_reported_without_details(client, monkeypatch):
    def boom(*_):
        raise RuntimeError("database password is hunter2")

    monkeypatch.setattr(
        "pantry_agent.adapters.memory.scripted_model.ScriptedModel.parse_message", boom
    )
    response = say(client, "I have garlic")
    assert [e["type"] for e in events(response)] == ["progress", "error", "done"]
    assert "hunter2" not in response.text


def test_without_dev_mode_missing_settings_stop_the_start():
    with pytest.raises(RuntimeError, match="PANTRY_EDGE_KEY"):
        build_app({})


def busy(*args):
    raise BusyError
    yield


def test_a_busy_conversation_answers_409():
    app = build_app({"PANTRY_DEV": "1"})
    with TestClient(app) as client, patch.object(AgentSession, "stream_text", busy):
        assert say(client, "I have rice").status_code == 409


def test_a_customer_can_delete_their_data(client):
    events(say(client, "I have garlic"))
    assert client.delete("/api/v1/customer", headers=headers()).status_code == 204
    assert client.delete("/api/v1/customer").status_code == 401


def say_with(client, capabilities):
    return client.post(
        "/api/v1/conversations/thread-0001/messages",
        json={"text": "I have garlic", "location": HOME},
        headers=headers() | {"A2UI-Renderer-Capabilities": capabilities},
    )


def test_screens_are_sent_only_to_a_renderer_with_our_catalogs(client):
    offered = client.get("/api/v1/capabilities", headers=headers()).json()["1.0"]
    ids = offered["supportedCatalogIds"]
    for catalogs, drawn in [(ids, True), (ids[1:], False), ([], False)]:
        client.delete("/api/v1/customer", headers=headers())
        got = events(say_with(client, json.dumps({"1.0": {"supportedCatalogIds": catalogs}})))
        assert ("a2ui" in [e["type"] for e in got]) is drawn
        (text,) = [e["text"] for e in got if e["type"] == "text"]
        assert ("can't show the buttons" in text) is not drawn
    assert "a2ui" not in [e["type"] for e in events(say_with(client, "{}"))]


def test_unreadable_capabilities_are_refused(client):
    assert say_with(client, "not json").status_code == 400


def test_settings_are_saved_per_customer_and_checked(client):
    wanted = {"avoid": ["peanut"], "diet": "vegan", "household_size": 2}
    assert client.put("/api/v1/profile", json=wanted, headers=headers()).json() == wanted
    assert client.get("/api/v1/profile", headers=headers()).json() == wanted
    assert client.get("/api/v1/profile", headers=headers("other")).json()["avoid"] == []
    for bad in ({**wanted, "avoid": ["kryptonite"]}, {**wanted, "household_size": 0}, {}):
        assert client.put("/api/v1/profile", json=bad, headers=headers()).status_code == 422
    assert client.get("/api/v1/profile").status_code == 401


def test_a_missing_item_can_be_reported(client):
    url = "/api/v1/feedback/not-found"
    good = {"store_id": "elm", "sku": "tomato"}
    assert client.post(url, json=good, headers=headers()).status_code == 204
    assert client.post(url, json=good | {"sku": "nope"}, headers=headers()).status_code == 404
    assert client.post(url, json=good).status_code == 401


def test_importing_needs_a_link_that_is_a_web_address():
    from pantry_agent.adapters.http.main import build_app

    api = TestClient(build_app({"PANTRY_DEV": "1"}))
    headers = {"X-Edge-Key": "local-development-key", "X-Customer-Ref": "tester"}
    body = {"text": "Toast: bread and butter, toasted.", "source_url": "javascript:alert(1)"}
    assert api.post("/api/v1/recipes/import", json=body, headers=headers).status_code == 422
    body["source_url"] = ""
    reply = api.post("/api/v1/recipes/import", json=body, headers=headers)
    assert reply.json()["status"] == "unavailable"  # the stand-in model can't read recipes


def test_a_customer_can_read_their_own_choices_and_only_those(tmp_path):
    client = TestClient(
        build_app({"PANTRY_DEV": "1", "PANTRY_AUDIT_FILE": str(tmp_path / "audit.jsonl")})
    )
    settings = {"avoid": ["milk"], "diet": "any", "household_size": None}
    assert (
        client.put("/api/v1/profile", json=settings, headers=headers("cust-1")).status_code == 200
    )
    mine = client.get("/api/v1/choices", headers=headers("cust-1")).json()
    assert [(e["kind"], e["data"]["after"]) for e in mine] == [("allergies_changed", ["milk"])]
    assert client.get("/api/v1/choices", headers=headers("cust-2")).json() == []
    assert (
        client.get("/api/v1/choices", headers=headers(key="wrong-key-wrong-key")).status_code == 401
    )
