"""A map of the shopper and nearby stores, drawn as an SVG image.

It is positions to scale, not a street map: no map service sees where the shopper
is, and any renderer that can show an Image can show it.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from math import asin, cos, radians, sin, sqrt
from urllib.parse import quote
from xml.sax.saxutils import escape

WIDTH, HEIGHT, MARGIN = 800, 500, 70
_BLUE, _YELLOW, _INK, _PAPER = "#0e51a1", "#ffd54a", "#1b1f24", "#eef4fa"
_KM_PER_MILE = 1.609344


def miles(a: dict, b: dict) -> float:
    """Straight-line distance between two {"lat", "lon"} points."""
    lat1, lon1, lat2, lon2 = map(radians, (a["lat"], a["lon"], b["lat"], b["lon"]))
    h = sin((lat2 - lat1) / 2) ** 2 + cos(lat1) * cos(lat2) * sin((lon2 - lon1) / 2) ** 2
    return 2 * 6371 * asin(sqrt(h)) / _KM_PER_MILE


def nearest_first(home: dict, stores: Sequence[dict]) -> list[dict]:
    return sorted(stores, key=lambda s: (miles(home, s), s["id"]))


def _projection(points: Sequence[dict]):
    """Fits the points into the picture, keeping east-west and north-south to one scale."""
    squeeze = cos(radians(points[0]["lat"]))
    xs = [p["lon"] * squeeze for p in points]
    ys = [p["lat"] for p in points]
    span_x, span_y = max(xs) - min(xs), max(ys) - min(ys)
    # At least about a kilometre across, so one nearby store isn't blown up.
    scale = min((WIDTH - 2 * MARGIN) / max(span_x, 0.01), (HEIGHT - 2 * MARGIN) / max(span_y, 0.01))
    mid_x, mid_y = (max(xs) + min(xs)) / 2, (max(ys) + min(ys)) / 2

    def place(point: dict) -> tuple[float, float]:
        x = WIDTH / 2 + (point["lon"] * squeeze - mid_x) * scale
        y = HEIGHT / 2 - (point["lat"] - mid_y) * scale
        return round(x, 1), round(y, 1)

    return place, scale / 69.0  # pixels per mile (a degree of latitude is about 69)


def _overlap(a: tuple, b: tuple) -> float:
    """Shared area of two (left, top, right, bottom) boxes."""
    return max(0, min(a[2], b[2]) - max(a[0], b[0])) * max(0, min(a[3], b[3]) - max(a[1], b[1]))


def _label(x: float, y: float, text: str, taken: list, bold: bool = False) -> str:
    """Writes a name next to its marker, where it covers the least of what is there.

    Tries close by first, then farther out with a thin line back to the marker.
    """
    width = len(text) * (10.5 if bold else 9.5)
    spots = []
    for reach in (0, 28, 56):
        right, left = x + 20 + reach, x - 20 - reach - width
        above, below = y - 30 - reach, y + 30 + reach
        spots += [(right, y), (left, y), (x - width / 2, below), (x - width / 2, above)]
        spots += [(right, above), (right, below), (left, above), (left, below)]

    def cost(spot: tuple) -> tuple:
        box = (spot[0], spot[1] - 11, spot[0] + width, spot[1] + 11)
        outside = box[0] < 6 or box[2] > WIDTH - 6 or box[1] < 6 or box[3] > HEIGHT - 6
        return outside, sum(_overlap(box, other) for other in taken)

    left, middle = min(spots, key=cost)  # the first of the equally good ones
    taken.append((left, middle - 11, left + width, middle + 11))
    end = min(max(x, left), left + width)
    leader = ""
    if abs(end - x) > 30 or abs(middle - y) > 40:
        leader = f'<path d="M{x} {y}L{end:g} {middle:g}" stroke="{_INK}" opacity="0.45"/>'
    weight = ' font-weight="bold"' if bold else ""
    return leader + (
        f'<text x="{left:g}" y="{middle + 6:g}"{weight} fill="{_INK}" '
        f'stroke="{_PAPER}" stroke-width="5" paint-order="stroke">{escape(text)}</text>'
    )


def map_url(
    home: dict, stores: Sequence[dict], route: Sequence[str], delivery: bool = False
) -> str:
    """The map as a data: URL. `route` is the ids of the stores to visit, in order.

    Stores are numbered from the nearest. The route is drawn home, stops, home;
    for a delivery, from the store to home.
    """
    ordered = nearest_first(home, stores)
    place, per_mile = _projection([home, *ordered])
    by_id = {s["id"]: s for s in ordered}
    stops = [by_id[i] for i in route if i in by_id]
    parts = [f'<rect width="{WIDTH}" height="{HEIGHT}" fill="{_PAPER}"/>']
    if stops:
        path = [stops[0], home] if delivery else [home, *stops, home]
        points = " ".join(f"{x},{y}" for x, y in map(place, path))
        dash = ' stroke-dasharray="14 10"' if delivery else ""
        parts.append(
            f'<polyline points="{points}" fill="none" stroke="{_BLUE}" stroke-width="5" '
            f'stroke-linejoin="round" opacity="0.7"{dash}/>'
        )
    spots = [place(home), *(place(s) for s in ordered)]
    taken = [(x - 17, y - 17, x + 17, y + 17) for x, y in spots]
    markers, names = [], []
    for number, store in enumerate(ordered, start=1):
        x, y = place(store)
        visit = store["id"] in route
        if number == 1:
            markers.append(
                f'<circle cx="{x}" cy="{y}" r="20" fill="none" stroke="{_YELLOW}" '
                'stroke-width="6"/>'
            )
        fill, ink = (_BLUE, "#fff") if visit else ("#fff", _BLUE)
        markers.append(
            f'<circle cx="{x}" cy="{y}" r="13" fill="{fill}" stroke="{_BLUE}" stroke-width="3"/>'
            f'<text x="{x}" y="{y + 6}" text-anchor="middle" font-weight="bold" '
            f'fill="{ink}">{number}</text>'
        )
    x, y = place(home)
    markers.append(
        f'<circle cx="{x}" cy="{y}" r="15" fill="{_YELLOW}" stroke="{_INK}" stroke-width="3"/>'
        f'<path d="M{x - 9} {y + 1}l9-9 9 9M{x - 6} {y - 1}v9h12v-9" fill="none" '
        f'stroke="{_INK}" stroke-width="2.5"/>'
    )
    # "You" and the stores to visit get first choice of where their names go.
    names.append(_label(x, y, "You", taken, bold=True))
    for store in sorted(ordered, key=lambda s: s["id"] not in route):
        names.append(_label(*place(store), store["name"], taken, store["id"] in route))
    parts += [*markers, *names]
    length = 0.5 if per_mile * 0.5 < WIDTH / 3 else 0.25
    bar = round(per_mile * length, 1)
    parts.append(
        f'<path d="M24 {HEIGHT - 30}v10h{bar}v-10" fill="none" stroke="{_INK}" stroke-width="2"/>'
        f'<text x="24" y="{HEIGHT - 36}" fill="{_INK}">{length:g} mi</text>'
        f'<text x="{WIDTH - 24}" y="34" text-anchor="end" fill="{_INK}">N ↑</text>'
    )
    svg = (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {WIDTH} {HEIGHT}" '
        f'width="{WIDTH}" height="{HEIGHT}" font-family="sans-serif" font-size="18">'
        f"{''.join(parts)}</svg>"
    )
    return "data:image/svg+xml;charset=utf-8," + quote(svg)


@dataclass(frozen=True)
class MapPicture:
    url: str
    note: str  # shown under the map


# (home, stores, route, delivery) -> picture. See map_url for the arguments.
MapDrawer = Callable[[dict, Sequence[dict], Sequence[str], bool], MapPicture]
_NOTE = "Not a street map: positions are to scale, lines and distances are straight."


def schematic(
    home: dict, stores: Sequence[dict], route: Sequence[str], delivery: bool = False
) -> MapPicture:
    """The drawer used when there is no map service."""
    return MapPicture(map_url(home, stores, route, delivery), _NOTE)
