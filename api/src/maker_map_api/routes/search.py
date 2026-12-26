from typing import Annotated, Literal

from fastapi import APIRouter
from pydantic import BaseModel, Field, field_validator

from .. import config, nl
from ..deps import Conn, LlmTransport
from ..records import EntityRecord
from .entities import ScopeFilter

router = APIRouter(prefix="/search", tags=["search"])


class SearchFiltersIn(BaseModel):
    entity_type: Literal["maker", "website_platform"] | None = None
    category: str | None = None
    shipping_scope: ScopeFilter | None = None
    origin_country: Annotated[str | None, Field(pattern="^[A-Z]{2}$")] = None
    price_tier: Literal["budget", "mid", "premium"] | None = None
    format: str | None = None

    @field_validator("category", "format", mode="before")
    @classmethod
    def _blank_to_none(cls, value: object) -> object:
        if isinstance(value, str) and not value.strip():
            return None
        return value


class SearchNlIn(BaseModel):
    query: Annotated[str, Field(min_length=1, max_length=500)]
    filters: SearchFiltersIn | None = None
    limit: Annotated[int, Field(ge=1, le=200)] = 50
    offset: Annotated[int, Field(ge=0)] = 0

    @field_validator("query")
    @classmethod
    def _require_non_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("query must not be blank")
        return value


class SearchNlOut(BaseModel):
    results: list[EntityRecord]
    applied_filters: nl.AppliedFilters
    parser: Literal["llm", "rules"]
    note: str | None


@router.post("/nl")
def search_nl(
    conn: Conn, transport: LlmTransport, body: SearchNlIn
) -> SearchNlOut:
    outcome = nl.parse_nl_query(
        body.query,
        base_url=config.llm_base_url(),
        model=config.llm_model(),
        api_key=config.llm_api_key(),
        timeout=config.llm_timeout(),
        transport=transport,
        conn=conn,
    )
    explicit = body.filters.model_dump() if body.filters is not None else {}
    results, applied, note = nl.search_with_retries(
        conn,
        parsed=outcome["filters"],
        explicit=explicit,
        initial_note=outcome["note"],
        limit=body.limit,
        offset=body.offset,
    )
    return SearchNlOut(
        results=results,
        applied_filters=applied,
        parser=outcome["parser"],
        note=note,
    )
