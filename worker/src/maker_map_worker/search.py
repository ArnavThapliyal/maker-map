"""SearXNG JSON search; failures surface as SearchUnavailable so the pipeline can degrade."""

from dataclasses import dataclass

import httpx


class SearchUnavailable(Exception):
    pass


@dataclass(frozen=True)
class SearchResult:
    url: str
    title: str
    content: str

    def mentions(self, needle: str) -> bool:
        text = f"{self.url} {self.title} {self.content}".lower()
        return needle.lower() in text


class SearxClient:
    def __init__(self, base_url: str, client: httpx.AsyncClient) -> None:
        self._base = base_url.rstrip("/")
        self._http = client

    @property
    def enabled(self) -> bool:
        return bool(self._base)

    async def search(self, query: str) -> list[SearchResult]:
        if not self.enabled:
            raise SearchUnavailable("SEARXNG_URL is not set")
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
