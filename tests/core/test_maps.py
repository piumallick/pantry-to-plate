from urllib.parse import unquote
from xml.dom.minidom import parseString

from pantry_agent.core.ui.maps import map_url, miles, nearest_first
from tests.core.test_ui_session import App

HOME = {"lat": 41.88, "lon": -87.64}
FAR = {"id": "b", "name": "Far & <Wide>", "lat": 41.95, "lon": -87.70}
NEAR = {"id": "a", "name": "Near", "lat": 41.881, "lon": -87.641}


def svg(url):
    return parseString(unquote(url.split(",", 1)[1]))


def test_distance_and_order():
    assert 68 < miles({"lat": 41, "lon": -87}, {"lat": 42, "lon": -87}) < 70
    assert [s["id"] for s in nearest_first(HOME, [FAR, NEAR])] == ["a", "b"]


def test_the_map_is_valid_svg_with_every_store_and_escaped_names():
    drawn = svg(map_url(HOME, [FAR, NEAR], ["b"]))
    words = [t.firstChild.data for t in drawn.getElementsByTagName("text")]
    assert "Far & <Wide>" in words and "Near" in words and "You" in words
    (route,) = drawn.getElementsByTagName("polyline")
    assert len(route.getAttribute("points").split()) == 3  # home, store, home
    for circle in drawn.getElementsByTagName("circle"):
        assert 0 < float(circle.getAttribute("cx")) < 800
        assert 0 < float(circle.getAttribute("cy")) < 500


def test_a_delivery_is_one_dashed_leg_and_one_store_at_home_still_draws():
    (route,) = svg(map_url(HOME, [FAR], ["b"], delivery=True)).getElementsByTagName("polyline")
    assert len(route.getAttribute("points").split()) == 2
    assert route.getAttribute("stroke-dasharray")
    svg(map_url(HOME, [HOME | {"id": "h", "name": "Here"}], ["h"]))


def test_the_store_screen_shows_the_map_and_lists_stores_by_distance():
    app = App().say("I have 2 lb chicken thighs and rice").press("confirm_pantry")
    app.data["selected"] = "rcp:saffron_chicken_rice"
    app.press("pick_recipe").press("skip_sides")
    while app.kind == "ItemCheck":
        app.press("check_items")
    rows = [r["text"] for r in app.data["nearby"]]
    assert "nearest" in rows[0] and any("recommended" in r for r in rows)
    assert all(o["map_url"].startswith("data:image/svg+xml") for o in app.data["options"])
    assert "Stores near you:" in app.turn.text


def test_names_of_stores_close_together_do_not_overlap():
    cluster = [
        {"id": str(i), "name": f"Corner Market {i}", "lat": 41.88 + d, "lon": -87.64 - d}
        for i, d in enumerate((0.001, 0.002, 0.003))
    ]
    drawn = svg(map_url(HOME, [*cluster, FAR], ["0"]))
    spots = [
        (float(t.getAttribute("x")), float(t.getAttribute("y")), len(t.firstChild.data) * 9.5)
        for t in drawn.getElementsByTagName("text")
        if t.firstChild.data.startswith("Corner") or t.firstChild.data == "You"
    ]
    for i, (x, y, width) in enumerate(spots):
        for other_x, other_y, other_width in spots[i + 1 :]:
            assert abs(y - other_y) >= 20 or x + width <= other_x or other_x + other_width <= x
