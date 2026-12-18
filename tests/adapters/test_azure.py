import json
import xml.etree.ElementTree as ET
from pathlib import Path

import httpx
import pytest

from pantry_agent.adapters.azure.maps import AzureMapsTravel
from pantry_agent.adapters.memory.repos import StraightLineTravel
from pantry_agent.adapters.memory.sample_metro import HOME, STORES
from pantry_agent.core.ports import TravelMode

TWO = STORES[:2]


def maps(status=200, cells=None):
    seen = []

    def handle(request):
        seen.append(request)
        matrix = cells or [
            {"originIndex": 0, "destinationIndex": 1, "statusCode": 200, "durationInSeconds": 600},
            {"originIndex": 1, "destinationIndex": 0, "statusCode": 400},
        ]
        return httpx.Response(status, json={"properties": {"matrix": matrix}})

    travel = AzureMapsTravel("k", StraightLineTravel(), transport=httpx.MockTransport(handle))
    return travel, seen


def test_request_shape_and_longitude_first():
    travel, seen = maps()
    travel.minutes(HOME, TWO, TravelMode.DRIVE)
    body = json.loads(seen[0].content)
    assert body["features"][0]["geometry"]["coordinates"][0] == [HOME.lon, HOME.lat]
    assert [f["properties"]["pointType"] for f in body["features"]] == ["origins", "destinations"]
    assert seen[0].url.params["api-version"] == "2025-01-01"


def test_real_times_are_used_and_failed_pairs_estimated():
    travel, _ = maps()
    times = travel.minutes(HOME, TWO, TravelMode.DRIVE)
    estimate = StraightLineTravel().minutes(HOME, TWO, TravelMode.DRIVE)
    first = TWO[0].id
    assert times[("home", first)] == 10
    assert times[(first, "home")] == estimate[(first, "home")]


def test_answers_are_cached():
    travel, seen = maps()
    travel.minutes(HOME, TWO, TravelMode.DRIVE)
    travel.minutes(HOME, TWO, TravelMode.DRIVE)
    assert len(seen) == 1


def test_outage_falls_back_and_is_not_cached():
    travel, seen = maps(status=500)
    expected = StraightLineTravel().minutes(HOME, TWO, TravelMode.DRIVE)
    assert travel.minutes(HOME, TWO, TravelMode.DRIVE) == expected
    travel.minutes(HOME, TWO, TravelMode.DRIVE)
    assert len(seen) == 2


def test_transit_uses_the_estimate_without_calling_maps():
    travel, seen = maps()
    travel.minutes(HOME, TWO, TravelMode.TRANSIT)
    assert seen == []


POLICY = ET.parse(Path(__file__).parents[2] / "edge" / "apim-policy.xml").getroot()


@pytest.mark.parametrize("name", ["X-Customer-Ref", "X-Edge-Key", "Authorization"])
def test_policy_overwrites_headers_a_client_could_forge(name):
    headers = [h for h in POLICY.find("inbound").findall("set-header") if h.get("name") == name]
    assert [h.get("exists-action") for h in headers] == ["override"]


def test_policy_checks_the_login_first_and_streams():
    steps = [e.tag for e in POLICY.find("inbound")]
    assert steps.index("validate-jwt") < steps.index("set-header")
    assert POLICY.find("backend/forward-request").get("buffer-response") == "false"


def test_customer_id_is_a_keyed_hash():
    header = next(e for e in POLICY.iter("set-header") if e.get("name") == "X-Customer-Ref")
    value = header.findtext("value")
    assert "HMACSHA256" in value and "{{pantry-customer-ref-key}}" in value


def test_backend_calls_go_under_api():
    """Databricks Apps refuses token calls elsewhere, so the app's routes live there too."""
    base = next(POLICY.iter("set-backend-service")).get("base-url")
    assert base.endswith("/api")


def test_a_refused_token_request_stops_the_call():
    refused = [w for w in POLICY.iter("when") if "StatusCode != 200" in w.get("condition")]
    assert refused and refused[0].find("return-response/set-status").get("code") == "502"
