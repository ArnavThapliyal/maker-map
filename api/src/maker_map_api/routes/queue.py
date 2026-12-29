from typing import Annotated

from fastapi import APIRouter, HTTPException, Response, status
from pydantic import BaseModel, Field, JsonValue

from .. import repository
from ..deps import Conn, Validator
from ..quick_add import QuickAddError, normalise
from ..records import JobStatus, ResolvedKind, SourceMethod
from ..validation import ValidationIssue, require_valid

router = APIRouter(tags=["queue"])


MAX_IG_EXPORT_BYTES = 5 * 1024 * 1024
# JSON escaping can grow the export inside the request body; refuse anything far larger
# before it is read and parsed.
MAX_IG_REQUEST_BYTES = 4 * MAX_IG_EXPORT_BYTES

WorkerId = Annotated[str, Field(min_length=1, max_length=200)]


class QuickAddIn(BaseModel):
    items: Annotated[list[str], Field(min_length=1, max_length=100)]


class IgExportImportIn(BaseModel):
    filename: Annotated[str, Field(min_length=1, max_length=255)]
    # A character is at least one UTF-8 byte, so this bounds the parsed string too.
    content: Annotated[str, Field(max_length=MAX_IG_EXPORT_BYTES)]


class ClaimIn(BaseModel):
    worker_id: WorkerId
    kinds: list[str] | None = None


class WorkerIn(BaseModel):
    worker_id: WorkerId


class Evidence(BaseModel):
    url: str
    method: SourceMethod
    retrieved_at: str


class JobResult(BaseModel):
    resolved_kind: ResolvedKind | None = None
    evidence: list[Evidence] = []
    notes: list[str] = []
    # A full entity record; validated against the entity schema, not by Pydantic.
    draft: JsonValue = None


class CompleteIn(BaseModel):
    worker_id: WorkerId
    result: JobResult


class FailIn(BaseModel):
    worker_id: WorkerId
    error: Annotated[str, Field(min_length=1, max_length=4000)]
    retryable: bool


class JobCompleted(BaseModel):
    job: repository.JobRow
    draft: repository.DraftRow | None


def _job_error(
    exc: repository.NotFoundError | repository.JobOwnershipError,
) -> HTTPException:
    if isinstance(exc, repository.NotFoundError):
        return HTTPException(status.HTTP_404_NOT_FOUND, f"job {exc} not found")
    return HTTPException(status.HTTP_409_CONFLICT, str(exc))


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


@router.post("/imports/instagram-saved", status_code=status.HTTP_201_CREATED)
def import_instagram_saved(conn: Conn, body: IgExportImportIn) -> repository.JobRow:
    issues: list[ValidationIssue] = []
    filename = body.filename.strip()
    lower_name = filename.lower()
    if not lower_name.endswith((".json", ".html")) or not filename.rsplit(".", 1)[0]:
        issues.append(
            {
                "path": "$.filename",
                "message": "filename must end in .json or .html",
            }
        )

    byte_len = len(body.content.encode("utf-8"))
    if byte_len < 1 or byte_len > MAX_IG_EXPORT_BYTES:
        issues.append(
            {
                "path": "$.content",
                "message": f"content must be between 1 byte and {MAX_IG_EXPORT_BYTES} bytes",
            }
        )

    if issues:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, detail=issues)

    payload: JsonValue = {"filename": filename, "content": body.content}
    job = repository.enqueue_jobs(conn, "ig_export_import", [payload])[0]
    return {**job, "payload": repository.without_upload(job["kind"], job["payload"])}


@router.get("/jobs")
def list_jobs(
    conn: Conn, kind: str | None = None, status: JobStatus | None = None
) -> list[repository.JobRow]:
    return repository.list_jobs(conn, kind, status)


# Returning a bare Response skips the response model, which is how 204 is sent.
@router.post(
    "/jobs/claim",
    response_model=repository.JobRow,
    responses={204: {"description": "No job to claim"}},
)
def claim_job(conn: Conn, body: ClaimIn) -> repository.JobRow | Response:
    job = repository.claim_job(conn, body.worker_id, body.kinds)
    if job is None:
        return Response(status_code=status.HTTP_204_NO_CONTENT)
    return job


@router.post("/jobs/{job_id}/heartbeat")
def heartbeat_job(conn: Conn, job_id: int, body: WorkerIn) -> repository.JobRow:
    try:
        return repository.heartbeat_job(conn, job_id, body.worker_id)
    except (repository.NotFoundError, repository.JobOwnershipError) as exc:
        raise _job_error(exc) from None


@router.post("/jobs/{job_id}/complete")
def complete_job(
    conn: Conn, validator: Validator, job_id: int, body: CompleteIn
) -> JobCompleted:
    draft = None
    if body.result.draft is not None:
        draft = require_valid(validator, body.result.draft, at="$.result.draft")
    try:
        job, created = repository.complete_job(
            conn, job_id, body.worker_id, body.result.model_dump(mode="json"), draft
        )
    except (repository.NotFoundError, repository.JobOwnershipError) as exc:
        raise _job_error(exc) from None
    return JobCompleted(job=job, draft=created)


@router.post("/jobs/{job_id}/fail")
def fail_job(conn: Conn, job_id: int, body: FailIn) -> repository.JobRow:
    try:
        return repository.fail_job(
            conn, job_id, body.worker_id, body.error, body.retryable
        )
    except (repository.NotFoundError, repository.JobOwnershipError) as exc:
        raise _job_error(exc) from None
