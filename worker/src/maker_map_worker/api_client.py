"""HTTP client for the maker-map API; the worker never opens the SQLite file."""

from dataclasses import dataclass
from typing import Literal, NotRequired, TypedDict

import httpx

JsonObject = dict[str, object]
ResolvedKind = Literal["handle", "social_url", "website", "unresolved"]
SourceMethod = Literal[
    "quick_add", "web_search", "site_crawl", "ig_export", "manual_fix"
]

# Planned kinds (link_check) stay queued until a worker supports them.
SUPPORTED_KINDS = ("quick_add", "reverify", "ig_export_import")


class Evidence(TypedDict):
    url: str
    method: SourceMethod
    retrieved_at: str


class JobResult(TypedDict):
    resolved_kind: NotRequired[ResolvedKind | None]
    evidence: list[Evidence]
    notes: list[str]
    draft: NotRequired[JsonObject]


@dataclass(frozen=True)
class Job:
    id: int
    kind: str
    payload: JsonObject
    attempts: int


class JobLost(Exception):
    """The API no longer considers this worker the owner of the job (404 or 409)."""


class DraftRejected(Exception):
    def __init__(self, detail: object) -> None:
        super().__init__(f"API rejected the draft: {detail}")
        self.detail = detail


class QuickAddRejected(Exception):
    def __init__(self, reason: str, detail: object = None) -> None:
        super().__init__(reason)
        self.reason = reason
        self.detail = detail


class ApiClient:
    def __init__(
        self, base_url: str, worker_id: str, client: httpx.AsyncClient
    ) -> None:
        self._base = base_url.rstrip("/")
        self._worker_id = worker_id
        self._http = client

    async def claim(self) -> Job | None:
        response = await self._http.post(
            f"{self._base}/jobs/claim",
            json={"worker_id": self._worker_id, "kinds": list(SUPPORTED_KINDS)},
        )
        if response.status_code == httpx.codes.NO_CONTENT:
            return None
        response.raise_for_status()
        body = response.json()
        payload = body.get("payload")
        return Job(
            id=int(body["id"]),
            kind=str(body["kind"]),
            payload=payload if isinstance(payload, dict) else {},
            attempts=int(body.get("attempts", 1)),
        )

    async def heartbeat(self, job_id: int) -> None:
        await self._job_call(job_id, "heartbeat", {"worker_id": self._worker_id})

    async def complete(self, job_id: int, result: JobResult) -> JsonObject:
        body = {"worker_id": self._worker_id, "result": result}
        response = await self._http.post(
            f"{self._base}/jobs/{job_id}/complete", json=body
        )
        if response.status_code == httpx.codes.UNPROCESSABLE_ENTITY:
            raise DraftRejected(response.json().get("detail"))
        self._raise_for_job(response, job_id)
        return response.json()

    async def fail(self, job_id: int, error: str, retryable: bool) -> None:
        body = {
            "worker_id": self._worker_id,
            "error": error[:4000],
            "retryable": retryable,
        }
        await self._job_call(job_id, "fail", body)

    async def get_entity(self, entity_id: str) -> JsonObject | None:
        response = await self._http.get(f"{self._base}/entities/{entity_id}")
        if response.status_code == httpx.codes.NOT_FOUND:
            return None
        response.raise_for_status()
        return response.json()

    async def search_entities(self, query: str) -> list[JsonObject]:
        response = await self._http.get(
            f"{self._base}/entities", params={"q": query, "limit": 20}
        )
        response.raise_for_status()
        body = response.json()
        return [item for item in body if isinstance(item, dict)]

    async def quick_add(self, items: list[str]) -> list[JsonObject]:
        response = await self._http.post(
            f"{self._base}/quick-add", json={"items": items}
        )
        if response.status_code == httpx.codes.UNPROCESSABLE_ENTITY:
            detail = _parse_detail(response)
            raise QuickAddRejected(_format_rejection(detail, response.text), detail)
        response.raise_for_status()
        body = response.json()
        return [item for item in body if isinstance(item, dict)]

    async def _job_call(self, job_id: int, action: str, body: JsonObject) -> None:
        response = await self._http.post(
            f"{self._base}/jobs/{job_id}/{action}", json=body
        )
        self._raise_for_job(response, job_id)

    @staticmethod
    def _raise_for_job(response: httpx.Response, job_id: int) -> None:
        if response.status_code in (httpx.codes.NOT_FOUND, httpx.codes.CONFLICT):
            raise JobLost(f"job {job_id}: {response.text}")
        response.raise_for_status()


def _parse_detail(response: httpx.Response) -> object:
    try:
        body = response.json()
    except ValueError:
        return response.text
    return body.get("detail", body) if isinstance(body, dict) else body


def _format_rejection(detail: object, fallback: str) -> str:
    if isinstance(detail, list):
        messages = [
            str(item.get("message") or item.get("msg") or item)
            for item in detail
            if isinstance(item, dict)
        ]
        if messages:
            return "; ".join(messages)
    if isinstance(detail, str) and detail:
        return detail
    return fallback or "HTTP 422"
