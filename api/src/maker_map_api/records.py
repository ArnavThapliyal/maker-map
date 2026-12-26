from typing import Literal

# Pydantic (FastAPI response models) rejects typing.TypedDict before Python 3.12.
from typing_extensions import NotRequired, TypedDict

ShippingScope = Literal["international", "domestic_only", "single_state"]
FlagType = Literal["wrong_link", "dead_url", "wrong_scope", "other"]
FlagStatus = Literal["open", "rechecking", "resolved", "dismissed"]
SourceMethod = Literal[
    "quick_add", "web_search", "site_crawl", "ig_export", "manual_fix"
]
JobStatus = Literal["queued", "running", "done", "failed"]
DraftStatus = Literal["pending", "approved", "rejected"]
# What the collector decided a Quick-Add line really was, after the re-check.
ResolvedKind = Literal["handle", "social_url", "website", "unresolved"]


class Handle(TypedDict):
    platform: str
    username: str
    url: NotRequired[str]


class Location(TypedDict):
    city: str
    lat: NotRequired[float]
    lng: NotRequired[float]


class Source(TypedDict):
    url: str
    retrieved_at: str
    method: SourceMethod


class Flag(TypedDict):
    type: FlagType
    created_at: str
    status: FlagStatus
    id: NotRequired[int]
    note: NotRequired[str]


class EntityRecord(TypedDict):
    """Mirrors data/schema/entity.schema.json; only built from schema-valid input."""

    id: str
    entity_type: Literal["maker", "website_platform"]
    name: str
    origin_country: str
    shipping_scope: ShippingScope
    categories: list[str]
    sources: list[Source]
    handles: NotRequired[list[Handle]]
    origin_region: NotRequired[str]
    ships_to: NotRequired[list[str]]
    offering_summary: NotRequired[str]
    formats: NotRequired[list[str]]
    size_options: NotRequired[list[str]]
    price_tier: NotRequired[Literal["budget", "mid", "premium"]]
    bio: NotRequired[str]
    website: NotRequired[str]
    location: NotRequired[Location]
    link_confidence: NotRequired[float]
    flags: NotRequired[list[Flag]]
