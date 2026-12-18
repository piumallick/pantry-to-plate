"""Street maps from the Azure Maps static image API (version 2024-04-01).

The server fetches the picture and embeds it in the screen, so the key never
reaches the client. Azure Maps is sent the stores' positions and the shopper's,
rounded to about 100 m.

If it can't answer, the plain drawing is used instead: a simpler map is better
than no store screen.
"""

from __future__ import annotations

import base64
import logging
import threading
import time
from collections import OrderedDict
from collections.abc import Callable, Sequence
from math import asinh, atan, degrees, pi, radians, sinh, tan

import httpx

from pantry_agent.core.ui.maps import HEIGHT, MARGIN, WIDTH, MapPicture, nearest_first, schematic

log = logging.getLogger(__name__)

_URL = "https://atlas.microsoft.com/map/static"
_NOTE = (
    "Map: Azure Maps. Yellow is you, blue pins are on the route, 1 is nearest. "
    "Lines and distances are straight, not driving directions."
)
_TILE = 512  # Azure Maps zoom levels are for 512 px tiles
_MAX_ZOOM = 15
_CACHE_SECONDS = 60 * 60
_CACHE_LIMIT = 128  # pictures are large
_RETRY_SECONDS = 60  # after a failure, don't make every screen wait for a timeout
_BLUE, _NEAREST, _OTHER, _YOU = "0E51A1", "A4420A", "5F6061", "FFD54A"


def _world(lon: float, lat: float) -> tuple[float, float]:
    """Web Mercator, with the whole world from 0 to 1."""
    return (lon + 180) / 360, (1 - asinh(tan(radians(lat))) / pi) / 2


def viewport(points: Sequence[dict]) -> tuple[float, float, int]:
    """(longitude, latitude, zoom) that fits every point inside the margins."""
    xs, ys = zip(*(_world(p["lon"], p["lat"]) for p in points), strict=True)
    zoom = _MAX_ZOOM
    while zoom > 0 and (
        (max(xs) - min(xs)) * _TILE * 2**zoom > WIDTH - 2 * MARGIN
        or (max(ys) - min(ys)) * _TILE * 2**zoom > HEIGHT - 2 * MARGIN
    ):
        zoom -= 1
    x, y = (max(xs) + min(xs)) / 2, (max(ys) + min(ys)) / 2
    return x * 360 - 180, degrees(atan(sinh(pi * (1 - 2 * y)))), zoom


def _at(point: dict) -> str:
    return f"{point['lon']:.5f} {point['lat']:.5f}"  # longitude first


def map_params(
    home: dict, stores: Sequence[dict], route: Sequence[str], delivery: bool
) -> list[tuple[str, str]]:
    ordered = nearest_first(home, stores)
    lon, lat, zoom = viewport([home, *ordered])
    params = [
        ("api-version", "2024-04-01"),
        ("tilesetId", "microsoft.base.road"),
        ("center", f"{lon:.5f},{lat:.5f}"),
        ("zoom", str(zoom)),
        ("width", str(WIDTH)),
        ("height", str(HEIGHT)),
    ]
    by_id = {s["id"]: s for s in ordered}
    stops = [by_id[i] for i in route if i in by_id]
    if stops:
        line = [stops[0], home] if delivery else [home, *stops, home]
        params.append(("path", f"lc{_BLUE}|lw4|la0.8||" + "|".join(map(_at, line))))
    # One `pins` per colour. Later ones are drawn on top.
    groups: dict[str, list[str]] = {_OTHER: [], _NEAREST: [], _BLUE: []}
    for number, store in enumerate(ordered, start=1):
        colour = _BLUE if store["id"] in route else _NEAREST if number == 1 else _OTHER
        groups[colour].append(f"'{number}'{_at(store)}")
    for colour, pins in groups.items():
        if pins:
            params.append(("pins", f"default|co{colour}|lcFFFFFF||" + "|".join(pins)))
    params.append(("pins", f"default|co{_YOU}|lc1B1F24||'You'{_at(home)}"))
    return params


class AzureStaticMap:
    """A MapDrawer (see core.ui.maps)."""

    def __init__(
        self,
        key: str,
        *,
        transport: httpx.BaseTransport | None = None,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._http = httpx.Client(
            headers={"subscription-key": key, "Accept": "image/jpeg"},
            timeout=5,
            transport=transport,
        )
        self._clock = clock
        self._cache: OrderedDict[tuple, tuple[float, str]] = OrderedDict()
        self._guard = threading.Lock()
        self._failed_at: float | None = None

    def __call__(
        self, home: dict, stores: Sequence[dict], route: Sequence[str], delivery: bool = False
    ) -> MapPicture:
        params = map_params(home, stores, route, delivery)
        key = tuple(params)
        now = self._clock()
        with self._guard:
            cached = self._cache.get(key)
            if cached and now - cached[0] < _CACHE_SECONDS:
                self._cache.move_to_end(key)
                return MapPicture(cached[1], _NOTE)
            if self._failed_at is not None and now - self._failed_at < _RETRY_SECONDS:
                return schematic(home, stores, route, delivery)
        try:
            url = self.fetch(params)
        except (httpx.HTTPError, ValueError) as error:
            # The type and status only: a full error could carry positions.
            status = getattr(getattr(error, "response", None), "status_code", "")
            log.warning("Azure Maps image unavailable (%s %s)", type(error).__name__, status)
            self._failed_at = now
            return schematic(home, stores, route, delivery)
        with self._guard:
            self._failed_at = None
            self._cache[key] = (now, url)
            while len(self._cache) > _CACHE_LIMIT:
                self._cache.popitem(last=False)
        return MapPicture(url, _NOTE)

    def fetch(self, params: list[tuple[str, str]]) -> str:
        """The picture as a data: URL. Raises if the service doesn't send one."""
        response = self._http.get(_URL, params=params)
        response.raise_for_status()
        kind = response.headers.get("content-type", "").split(";")[0]
        if kind not in ("image/jpeg", "image/png"):
            raise ValueError(f"expected an image, got {kind!r}")
        return f"data:{kind};base64,{base64.b64encode(response.content).decode()}"
