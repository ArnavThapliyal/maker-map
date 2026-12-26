from typing import Annotated

from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel, Field, JsonValue

from .. import repository
from ..deps import Conn
from ..quick_add import QuickAddError, normalise
from ..records import JobStatus
from ..validation import ValidationIssue

router = APIRouter(tags=["queue"])


class QuickAddIn(BaseModel):
    items: Annotated[list[str], Field(min_length=1, max_length=100)]


@router.post("/quick-add", status_code=status.HTTP_201_CREATED)
def quick_add(conn: Conn, body: QuickAddIn) -> list[repository.JobRow]:
    payloads: list[JsonValue] = []
    issues: list[ValidationIssue] = []
    for index, item in enumerate(body.items):
        try:
            payloads.append(normalise(item))
        except QuickAddError as exc:
            issues.append({"path": f"$.items[{index}]", "message": str(exc)})
    if issues:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, detail=issues)
    return repository.enqueue_jobs(conn, "quick_add", payloads)


@router.get("/jobs")
def list_jobs(
    conn: Conn, kind: str | None = None, status: JobStatus | None = None
) -> list[repository.JobRow]:
    return repository.list_jobs(conn, kind, status)
