from pathlib import Path

from fastapi.testclient import TestClient

from pantry_agent.adapters.http.dev_web import add_web
from pantry_agent.adapters.http.main import build_app

WEB = Path(__file__).parents[2] / "web"
BODY = {"text": "I have garlic", "location": {"lat": 41.88, "lon": -87.64}}
PATH = "/api/v1/conversations/thread-0001/messages"


def client(host="localhost"):
    app = build_app({"PANTRY_DEV": "1"})
    add_web(app, WEB, "local-development-key", scripted_model=True)
    return TestClient(app, base_url=f"http://{host}")


def test_page_is_served_with_a_content_policy():
    response = client().get("/")
    assert "Pantry to Plate" in response.text
    assert "default-src 'self'" in response.headers["content-security-policy"]


def test_the_page_can_talk_without_holding_the_key():
    assert client().post(PATH, json=BODY).status_code == 200


def test_other_host_names_are_refused():
    assert client("evil.example").post(PATH, json=BODY).status_code == 400


def test_the_deployed_app_serves_no_page():
    plain = TestClient(build_app({"PANTRY_DEV": "1"}))
    assert plain.get("/").status_code == 404
    assert plain.post(PATH, json=BODY).status_code == 401
