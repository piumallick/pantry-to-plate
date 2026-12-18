import base64
import json

import httpx
import pytest
from fastapi.testclient import TestClient

from pantry_agent.adapters.gateway.client import GatewayChat
from pantry_agent.adapters.http.main import build_app
from pantry_agent.core.images import BadPhotoError, strip_jpeg_metadata


def segment(marker, body):
    return bytes([0xFF, marker]) + (len(body) + 2).to_bytes(2, "big") + body


PICTURE = segment(0xDB, b"table") + segment(0xDA, b"scan") + b"pixels\xff\xd9"
TAGGED = b"\xff\xd8" + segment(0xE1, b"Exif GPS here") + PICTURE + b"trailing GPS"
HOME = {"lat": 41.88, "lon": -87.64}
HEADERS = {"X-Edge-Key": "local-development-key", "X-Customer-Ref": "cust-1"}


def test_metadata_and_trailing_data_are_removed():
    assert strip_jpeg_metadata(TAGGED) == b"\xff\xd8" + PICTURE


@pytest.mark.parametrize("junk", [b"", b"PNG....", b"\xff\xd8", b"\xff\xd8\xff\xe1\xff\xff"])
def test_anything_else_is_refused(junk):
    with pytest.raises(BadPhotoError):
        strip_jpeg_metadata(junk)


@pytest.fixture
def client():
    return TestClient(build_app({"PANTRY_DEV": "1"}))


def post(client, path, body):
    return client.post(f"/api/v1/conversations/thread-0001/{path}", json=body, headers=HEADERS)


def upload(client, data=TAGGED):
    body = {"image": base64.b64encode(data).decode(), "location": HOME}
    return post(client, "photos", body)


def events(response):
    assert response.status_code == 200, response.text
    return [json.loads(x[6:]) for x in response.text.split("\n\n") if x.startswith("data: ")]


def test_a_photo_leads_to_the_confirm_screen(client):
    got = events(upload(client))
    screen = next(e["message"] for e in got if e["type"] == "a2ui")["createSurface"]
    names = [row["name"] for row in screen["dataModel"]["items"]]
    assert names == ["chicken thighs", "garlic"]


def test_a_photo_works_mid_conversation(client):
    events(post(client, "messages", {"text": "what can I cook?", "location": HOME}))
    assert any(e["type"] == "a2ui" for e in events(upload(client)))


def test_bad_uploads_are_refused_without_echoing_them(client):
    assert upload(client, b"not a photo").status_code == 400
    response = post(client, "photos", {"image": "secret-bytes"})
    assert response.status_code == 422 and "secret-bytes" not in response.text


def test_the_image_is_sent_to_the_vision_model():
    seen = {}

    def handle(request):
        seen.update(json.loads(request.content))
        return httpx.Response(200, json={"choices": [{"message": {"content": "ok"}}]})

    chat = GatewayChat(
        "https://x.test", "t", {"vision": "v"}, transport=httpx.MockTransport(handle)
    )
    chat.complete("vision", "system", "user", image=b"jpg")
    url = seen["messages"][1]["content"][1]["image_url"]["url"]
    assert seen["model"] == "v" and url == "data:image/jpeg;base64,anBn"
