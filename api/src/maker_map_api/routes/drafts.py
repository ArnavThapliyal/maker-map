from typing import Annotated

from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel, Field

from .. import repository
from ..deps import Conn
from ..records import DraftStatus, EntityRecord

router = APIRouter(prefix="/drafts", tags=["drafts"])


class DraftDetail(BaseModel):
    draft: repository.DraftRow
    # The published record the draft would replace, for the review diff.
    current: EntityRecord | None


class RejectIn(BaseModel):
    note: Annotated[str, Field(max_length=2000)] | None = None


def _not_found(draft_id: int) -> HTTPException:
    return HTTPException(status.HTTP_404_NOT_FOUND, f"draft {draft_id} not found")


def _conflict(exc: repository.ConflictError) -> HTTPException:
    return HTTPException(status.HTTP_409_CONFLICT, str(exc))


@router.get("")
def list_drafts(
    conn: Conn, status: DraftStatus | None = None
) -> list[repository.DraftRow]:
    return repository.list_drafts(conn, status)


@router.get("/{draft_id}")
def get_draft(conn: Conn, draft_id: int) -> DraftDetail:
    try:
        draft = repository.get_draft(conn, draft_id)
    except repository.NotFoundError:
        raise _not_found(draft_id) from None
    current = None
    target = draft["target_entity_id"]
    if target is not None:
        try:
            current = repository.get_entity(conn, target)
        except repository.NotFoundError:
            # The target was deleted after the draft was made; approving will 409.
            current = None
    return DraftDetail(draft=draft, current=current)


@router.post("/{draft_id}/approve")
def approve_draft(conn: Conn, draft_id: int) -> EntityRecord:
    try:
        return repository.approve_draft(conn, draft_id)
    except repository.NotFoundError:
        raise _not_found(draft_id) from None
    except repository.ConflictError as exc:
        raise _conflict(exc) from None


@router.post("/{draft_id}/reject")
def reject_draft(conn: Conn, draft_id: int, body: RejectIn) -> repository.DraftRow:
    try:
        return repository.reject_draft(conn, draft_id, body.note)
    except repository.NotFoundError:
        raise _not_found(draft_id) from None
    except repository.ConflictError as exc:
        raise _conflict(exc) from None
