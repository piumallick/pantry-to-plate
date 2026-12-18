import httpx

from pantry_agent.adapters.azure.static_map import AzureStaticMap, map_params, viewport
from pantry_agent.core.ui.composers import compose
from pantry_agent.core.ui.maps import HEIGHT, WIDTH

HOME = {"lat": 41.88, "lon": -87.64}
STORES = [
    {"id": "a", "name": "A", "lat": 41.881, "lon": -87.641},
    {"id": "b", "name": "B", "lat": 41.95, "lon": -87.70},
]


class Service:
    def __init__(self, status=200):
        self.status, self.requests = status, []

    def __call__(self, request):
        self.requests.append(request)
        return httpx.Response(
            self.status, content=b"jpeg-bytes", headers={"content-type": "image/jpeg"}
        )


def drawer(service, clock=lambda: 0.0):
    return AzureStaticMap("secret-key", transport=httpx.MockTransport(service), clock=clock)


def test_the_request_names_longitude_first_and_keeps_the_key_out_of_the_address():
    service = Service()
    picture = drawer(service)(HOME, STORES, ["b"])
    assert picture.url == "data:image/jpeg;base64,anBlZy1ieXRlcw=="
    assert "Azure Maps" in picture.note
    (request,) = service.requests
    assert request.headers["subscription-key"] == "secret-key"
    assert "secret-key" not in str(request.url)
    params = request.url.params
    assert params["path"].endswith("||-87.64000 41.88000|-87.70000 41.95000|-87.64000 41.88000")
    pins = params.get_list("pins")
    assert any("co0E51A1" in p and "'2'-87.70000 41.95000" in p for p in pins)  # on the route
    assert any("coA4420A" in p and "'1'-87.64100" in p for p in pins)  # nearest
    assert pins[-1].endswith("'You'-87.64000 41.88000")


def test_a_delivery_is_one_leg():
    path = dict(map_params(HOME, STORES, ["b"], delivery=True))["path"]
    assert path.endswith("||-87.70000 41.95000|-87.64000 41.88000")


def test_every_point_fits_in_the_picture():
    points = [HOME, *STORES]
    lon, lat, zoom = viewport(points)
    world = 512 * 2**zoom
    assert 0 < zoom <= 15
    for p in points:
        assert abs(p["lon"] - lon) / 360 * world < WIDTH / 2
    assert abs(41.95 - lat) / 180 * world < HEIGHT
    assert viewport([HOME])[2] == 15


def test_the_same_map_is_fetched_once_and_again_after_an_hour():
    service, now = Service(), [0.0]
    draw = drawer(service, lambda: now[0])
    draw(HOME, STORES, ["b"])
    draw(HOME, STORES, ["b"])
    assert len(service.requests) == 1
    now[0] = 3601
    draw(HOME, STORES, ["b"])
    assert len(service.requests) == 2


def test_a_failure_gives_the_plain_drawing_and_waits_before_retrying(caplog):
    service, now = Service(status=401), [0.0]
    draw = drawer(service, lambda: now[0])
    picture = draw(HOME, STORES, ["b"])
    assert picture.url.startswith("data:image/svg+xml") and "Not a street map" in picture.note
    draw(HOME, STORES, ["a"])
    assert len(service.requests) == 1
    assert "401" in caplog.text and "87.6" not in caplog.text
    now[0] = 61
    service.status = 200
    assert draw(HOME, STORES, ["a"]).url.startswith("data:image/jpeg")


def test_the_store_screen_uses_the_map_it_is_given():
    screen = {
        "surface": "PlanComparison",
        "home": HOME,
        "stores": STORES,
        "explanation": "",
        "options": [
            {
                "id": "opt1", "labels": [], "fulfillment": "in_store", "stores": ["b"],
                "store_names": ["B"], "travel_min": 9, "travel_estimated": False,
                "price": "1.00", "fee": "0", "p_essentials": 0.9, "skipped": [], "items": [],
            }
        ],
    }  # fmt: skip
    data = compose(screen, "s", maps=drawer(Service()))["createSurface"]["dataModel"]
    assert data["map_url"].startswith("data:image/jpeg")
    assert data["options"][0]["map_url"] == data["map_url"]
    assert data["map_note"].startswith("Map: Azure Maps")
