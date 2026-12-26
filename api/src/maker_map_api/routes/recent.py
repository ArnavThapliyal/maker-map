from typing import Annotated

from fastapi import APIRouter, HTTPException, Query, Response, status
from pydantic import BaseModel, Field

from .. import repository
from ..deps import Conn
from ..records import EntityRecord

router = APIRouter(prefix="/recent", tags=["recent"])


class RecentIn(BaseModel):
    entity_id: Annotated[str, Field(min_length=1)]


@router.post("", status_code=status.HTTP_204_NO_CONTENT)
def add_recent(conn: Conn, body: RecentIn) -> Response:
    try:
        repository.record_recent_view(conn, body.entity_id)
    except repository.NotFoundError:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND, f"entity {body.entity_id!r} not found"
        ) from None
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("")
def list_recent(
    conn: Conn, limit: Annotated[int, Query(ge=1, le=50)] = 10
) -> list[EntityRecord]:
    return repository.list_recent_views(conn, limit)
