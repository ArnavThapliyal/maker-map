from typing import Annotated

from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel, Field

from .. import repository
from ..deps import Conn
from ..records import FlagStatus, FlagType

router = APIRouter(tags=["flags"])


class FlagIn(BaseModel):
    type: FlagType
    note: Annotated[str, Field(max_length=2000)] | None = None


class FlagStatusIn(BaseModel):
    status: FlagStatus


class FlagCreated(BaseModel):
    flag: repository.FlagRow
    job: repository.JobRow


@router.post("/entities/{entity_id}/flags", status_code=status.HTTP_201_CREATED)
def create_flag(conn: Conn, entity_id: str, body: FlagIn) -> FlagCreated:
    try:
        flag, job = repository.add_flag(conn, entity_id, body.type, body.note)
    except repository.NotFoundError:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND, f"entity {entity_id!r} not found"
        ) from None
    return FlagCreated(flag=flag, job=job)


@router.get("/flags")
def list_flags(
    conn: Conn, status: FlagStatus | None = None
) -> list[repository.FlagRow]:
    return repository.list_flags(conn, status)


@router.patch("/flags/{flag_id}")
def update_flag(conn: Conn, flag_id: int, body: FlagStatusIn) -> repository.FlagRow:
    try:
        return repository.set_flag_status(conn, flag_id, body.status)
    except repository.NotFoundError:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND, f"flag {flag_id} not found"
        ) from None
