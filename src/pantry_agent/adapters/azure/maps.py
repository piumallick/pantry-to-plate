"""Travel times from the Azure Maps Route Matrix API (version 2025-01-01).

If Maps can't answer, we fall back to a rough estimate rather than fail: a
shopping plan with approximate times is better than no plan.
Public transport isn't offered by this API, so it always uses the estimate.
"""

from __future__ import annotations

import logging
import time
from collections.abc import Callable, Sequence

import httpx

from pantry_agent.core.domain.optimizer import HOME, EstimatedMinutes
from pantry_agent.core.ports import GeoPoint, Store, TravelMode, TravelTimeProvider

log = logging.getLogger(__name__)

_URL = "https://atlas.microsoft.com/route/matrix"
_MODES = {TravelMode.DRIVE: "driving", TravelMode.WALK: "walking"}
_CACHE_SECONDS = 30 * 60  # traffic changes; stores don't move
_CACHE_LIMIT = 10_000


class AzureMapsTravel:
    def __init__(
        self,
        key: str,
        fallback: TravelTimeProvider,
        *,
        transport: httpx.BaseTransport | None = None,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._http = httpx.Client(headers={"subscription-key": key}, timeout=5, transport=transport)
        self._fallback = fallback
        self._clock = clock
        self._cache: dict[tuple, tuple[float, dict]] = {}

    def minutes(self, origin: GeoPoint, stores: Sequence[Store], mode: TravelMode):
        estimate = self._fallback.minutes(origin, stores, mode)
        if mode not in _MODES or not stores:
            return estimate
        points = {HOME: origin} | {s.id: s.location for s in stores}
        key = (mode, tuple((n, round(p.lat, 3), round(p.lon, 3)) for n, p in points.items()))
        cached = self._cache.get(key)
        if cached and self._clock() - cached[0] < _CACHE_SECONDS:
            return cached[1]
        try:
            real = self._matrix(list(points), list(points.values()), _MODES[mode])
        except (httpx.HTTPError, KeyError, IndexError, TypeError, ValueError) as error:
            log.warning("Azure Maps unavailable (%s); using estimates", type(error).__name__)
            return estimate  # not cached, so we try again next time
        if len(self._cache) >= _CACHE_LIMIT:
            self._cache.clear()
        result = {**estimate, **real}  # estimate fills any pair Maps couldn't route
        if estimate.keys() - real.keys():
            result = EstimatedMinutes(result)
        self._cache[key] = (self._clock(), result)
        return result

    def _matrix(self, names: list[str], points: list[GeoPoint], mode: str) -> dict:
        coordinates = [[p.lon, p.lat] for p in points]  # GeoJSON: longitude first
        body = {
            "type": "FeatureCollection",
            "features": [
                {
                    "type": "Feature",
                    "geometry": {"type": "MultiPoint", "coordinates": coordinates},
                    "properties": {"pointType": kind},
                }
                for kind in ("origins", "destinations")
            ],
            "travelMode": mode,
        }
        if mode == "driving":
            body |= {"departAt": "now", "traffic": "live"}
        response = self._http.post(
            _URL,
            params={"api-version": "2025-01-01"},
            json=body,
            headers={"Content-Type": "application/geo+json"},
        )
        response.raise_for_status()
        return {
            (names[c["originIndex"]], names[c["destinationIndex"]]): c.get(
                "durationTrafficInSeconds", c["durationInSeconds"]
            )
            / 60
            for c in response.json()["properties"]["matrix"]
            if c["statusCode"] == 200 and c["originIndex"] != c["destinationIndex"]
        }
