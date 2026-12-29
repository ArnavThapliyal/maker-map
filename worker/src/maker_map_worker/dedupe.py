"""Find an existing entity for the same seller so the draft reuses its id."""

from .api_client import ApiClient, JsonObject
from .fetch import host_of, same_site
from .resolve import Handle, same_handle


def entity_handles(entity: JsonObject) -> list[Handle]:
    raw = entity.get("handles")
    found: list[Handle] = []
    for item in raw if isinstance(raw, list) else []:
        if isinstance(item, dict):
            platform, username = item.get("platform"), item.get("username")
            if isinstance(platform, str) and isinstance(username, str):
                found.append((platform, username))
    return found


def matches(entity: JsonObject, handles: list[Handle], website: str | None) -> bool:
    website_value = entity.get("website")
    if (
        website
        and isinstance(website_value, str)
        and same_site(website_value, website)
    ):
        return True
    return any(same_handle(a, b) for a in entity_handles(entity) for b in handles)


async def find_existing(
    api: ApiClient, handles: list[Handle], website: str | None, name: str | None
) -> str | None:
    queries = [username for _, username in handles]
    if website:
        queries.append(host_of(website))
    if name:
        queries.append(name)
    seen: set[str] = set()
    for query in queries:
        if query in seen:
            continue
        seen.add(query)
        for entity in await api.search_entities(query):
            entity_id = entity.get("id")
            if isinstance(entity_id, str) and matches(entity, handles, website):
                return entity_id
    return None
