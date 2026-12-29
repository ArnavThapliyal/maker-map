"""SearXNG JSON search; failures surface as SearchUnavailable so the pipeline can degrade."""

import re
from dataclasses import dataclass

import httpx


class SearchUnavailable(Exception):
    """Search failed; `transient` is False when search is switched off, not broken."""

    def __init__(self, reason: str, transient: bool = True) -> None:
        super().__init__(reason)
        self.transient = transient


@dataclass(frozen=True)
class SearchResult:
    url: str
    title: str
    content: str

    def mentions(self, needle: str) -> bool:
        """The needle as a whole word in the title or snippet: @co must not match
        "company". The URL is left out, where every host part (www, com) is a word."""
        if not needle:
            return False
        text = f"{self.title} {self.content}".lower()
        word = rf"(?<![a-z0-9]){re.escape(needle.lower())}(?![a-z0-9])"
        return re.search(word, text) is not None


class SearxClient:
    def __init__(self, base_url: str, client: httpx.AsyncClient) -> None:
        self._base = base_url.rstrip("/")
        self._http = client

    async def search(self, query: str) -> list[SearchResult]:
        if not self._base:
            raise SearchUnavailable("SEARXNG_URL is not set", transient=False)
        try:
            response = await self._http.get(
                f"{self._base}/search", params={"q": query, "format": "json"}
            )
            response.raise_for_status()
            body = response.json()
        except httpx.HTTPError as exc:
            raise SearchUnavailable(f"{type(exc).__name__}: {exc}") from exc
        except ValueError as exc:
            raise SearchUnavailable(f"invalid JSON from SearXNG: {exc}") from exc
        results = body.get("results") if isinstance(body, dict) else None
        if not isinstance(results, list):
            return []
        found: list[SearchResult] = []
        for item in results:
            if not isinstance(item, dict) or not isinstance(item.get("url"), str):
                continue
            found.append(
                SearchResult(
                    url=item["url"],
                    title=str(item.get("title") or ""),
                    content=str(item.get("content") or ""),
                )
            )
        return found
