"""City-level Nominatim lookups: at most one request per second, cached, skipped on error."""

import asyncio
import logging
import time

import httpx

log = logging.getLogger(__name__)

# Nominatim's usage policy allows an absolute maximum of one request per second.
MIN_INTERVAL = 1.0


class Geocoder:
    def __init__(self, base_url: str, client: httpx.AsyncClient) -> None:
        self._base = base_url.rstrip("/")
        self._http = client
        self._cache: dict[tuple[str, str], tuple[float, float] | None] = {}
        self._lock = asyncio.Lock()
        self._last = 0.0

    async def city(self, city: str, country: str) -> tuple[float, float] | None:
        if not self._base:
            return None
        key = (city.strip().lower(), country.upper())
        if key in self._cache:
            return self._cache[key]
        async with self._lock:
            delay = MIN_INTERVAL - (time.monotonic() - self._last)
            if delay > 0:
                await asyncio.sleep(delay)
            self._last = time.monotonic()
            coords = await self._lookup(city, country)
        self._cache[key] = coords
        return coords

    async def _lookup(self, city: str, country: str) -> tuple[float, float] | None:
        params = {
            "city": city,
            "countrycodes": country.lower(),
            "format": "jsonv2",
            "limit": 1,
        }
        try:
            response = await self._http.get(f"{self._base}/search", params=params)
            response.raise_for_status()
            hits = response.json()
        except (httpx.HTTPError, ValueError) as exc:
            log.warning("geocoding %s, %s skipped: %s", city, country, exc)
            return None
        if not isinstance(hits, list) or not hits or not isinstance(hits[0], dict):
            return None
        try:
            lat = float(hits[0]["lat"])
            lng = float(hits[0]["lon"])
        except (KeyError, TypeError, ValueError):
            return None
        # Two decimals is roughly 1 km: enough for a city pin, not a street address.
        return round(lat, 2), round(lng, 2)
