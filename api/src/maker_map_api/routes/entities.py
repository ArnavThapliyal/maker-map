from typing import Annotated, Literal, cast

from fastapi import APIRouter, Body, HTTPException, Query, Response, status
from pydantic import JsonValue

from .. import repository
from ..deps import Conn, Validator
from ..records import EntityRecord
from ..validation import validate_record

router = APIRouter(prefix="/entities", tags=["entities"])

ScopeFilter = Literal["international", "domestic_only", "single_state", "domestic"]


def _validated(validator: Validator, body: JsonValue) -> EntityRecord:
    issues = validate_record(validator, body)
    if issues:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, detail=issues)
    # Safe: the body has just passed the entity JSON schema that EntityRecord mirrors.
    return cast(EntityRecord, body)


@router.get("")
def list_entities(
    conn: Conn,
    q: str | None = None,
    entity_type: Literal["maker", "website_platform"] | None = None,
    category: str | None = None,
    shipping_scope: ScopeFilter | None = None,
    origin_country: Annotated[str | None, Query(pattern="^[A-Z]{2}$")] = None,
    price_tier: Literal["budget", "mid", "premium"] | None = None,
    format: str | None = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> list[EntityRecord]:
    filters = repository.EntityFilters(
        q=q,
        entity_type=entity_type,
        category=category,
        shipping_scope=shipping_scope,
        origin_country=origin_country,
        price_tier=price_tier,
        format=format,
        limit=limit,
        offset=offset,
    )
    return repository.search_entities(conn, filters)


@router.get("/{entity_id}")
def get_entity(conn: Conn, entity_id: str) -> EntityRecord:
    try:
        return repository.get_entity(conn, entity_id)
    except repository.NotFoundError:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND, f"entity {entity_id!r} not found"
        ) from None


@router.post("", status_code=status.HTTP_201_CREATED)
def create_entity(
    conn: Conn, validator: Validator, body: Annotated[JsonValue, Body()]
) -> EntityRecord:
    record = _validated(validator, body)
    try:
        return repository.create_entity(conn, record)
    except repository.ConflictError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from None


@router.put("/{entity_id}")
def replace_entity(
    conn: Conn, validator: Validator, entity_id: str, body: Annotated[JsonValue, Body()]
) -> EntityRecord:
    record = _validated(validator, body)
    if record["id"] != entity_id:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=[
                {
                    "path": "$.id",
                    "message": f"body id {record['id']!r} does not match path id {entity_id!r}",
                }
            ],
        )
    try:
        return repository.replace_entity(conn, record)
    except repository.NotFoundError:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND, f"entity {entity_id!r} not found"
        ) from None
    except repository.ConflictError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from None


@router.delete("/{entity_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_entity(conn: Conn, entity_id: str) -> Response:
    try:
        repository.delete_entity(conn, entity_id)
    except repository.NotFoundError:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND, f"entity {entity_id!r} not found"
        ) from None
    return Response(status_code=status.HTTP_204_NO_CONTENT)
