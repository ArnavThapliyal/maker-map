"""City-level Nominatim lookups: at most one request per second, cached, skipped on error."""

import logging

import httpx

from .fetch import Throttle

log = logging.getLogger(__name__)

# Nominatim's usage policy allows an absolute maximum of one request per second.
MIN_INTERVAL = 1.0
# The worker runs for weeks; keep memory bounded.
MAX_CACHED = 1000


class Geocoder:
    def __init__(self, base_url: str, client: httpx.AsyncClient) -> None:
        self._base = base_url.rstrip("/")
        self._http = client
        self._cache: dict[tuple[str, str], tuple[float, float] | None] = {}
        self._throttle = Throttle(MIN_INTERVAL)

    async def city(self, city: str, country: str) -> tuple[float, float] | None:
        if not self._base:
            return None
        key = (city.strip().lower(), country.upper())
        if key in self._cache:
            return self._cache[key]
        await self._throttle.wait()
        try:
            coords = await self._lookup(city, country)
        except (httpx.HTTPError, ValueError) as exc:
            # Not cached: a timeout or 429 now says nothing about the next lookup.
            log.warning("geocoding %s, %s skipped: %s", city, country, exc)
            return None
        if len(self._cache) >= MAX_CACHED:
            self._cache.pop(next(iter(self._cache)))
        self._cache[key] = coords
        return coords

    async def _lookup(self, city: str, country: str) -> tuple[float, float] | None:
        params = {
            "city": city,
            "countrycodes": country.lower(),
            "format": "jsonv2",
            "limit": 1,
        }
        response = await self._http.get(f"{self._base}/search", params=params)
        response.raise_for_status()
        hits = response.json()
        if not isinstance(hits, list) or not hits or not isinstance(hits[0], dict):
            return None
        try:
            lat = float(hits[0]["lat"])
            lng = float(hits[0]["lon"])
        except (KeyError, TypeError, ValueError):
            return None
        # Two decimals is roughly 1 km: enough for a city pin, not a street address.
        return round(lat, 2), round(lng, 2)
