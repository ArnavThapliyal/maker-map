"""Parse Instagram Saved JSON and HTML exports into deduplicated @username handles."""

import json
from dataclasses import dataclass
from html.parser import HTMLParser
from urllib.parse import urlsplit

from .api_client import ApiClient, JobResult, QuickAddRejected
from .extract import social_platform, social_profile
from .resolve import BadInput

BATCH_SIZE = 100
_COLLECTION_KEYS = ("saved_saved_media", "saved_saved_collections")


@dataclass(frozen=True)
class ParsedExport:
    handles: list[str]
    skipped_non_profiles: int
    skipped_duplicates: int


class _HandleCollector:
    def __init__(self) -> None:
        self.handles: list[str] = []
        self.skipped_non_profiles = 0
        self.skipped_duplicates = 0
        self._seen: set[str] = set()

    def add(self, username: str) -> None:
        key = username.lower()
        if key in self._seen:
            self.skipped_duplicates += 1
            return
        self._seen.add(key)
        self.handles.append(username)

    def build(self) -> ParsedExport:
        return ParsedExport(
            handles=self.handles,
            skipped_non_profiles=self.skipped_non_profiles,
            skipped_duplicates=self.skipped_duplicates,
        )


class _AnchorParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.tag_count = 0
        self.hrefs: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.tag_count += 1
        if tag.lower() != "a":
            return
        for name, value in attrs:
            if name.lower() == "href" and value and value.strip():
                self.hrefs.append(value.strip())
                break


def _username_from_url(url: str) -> str | None:
    if social_platform(url) != "instagram":
        return None
    profile = social_profile(url)
    return profile[1] if profile is not None else None


def _extract_json_items(raw: object) -> list[dict[str, object]]:
    if isinstance(raw, list):
        items = raw
    elif isinstance(raw, dict):
        items = []
        found = False
        for key in _COLLECTION_KEYS:
            if key in raw:
                found = True
                section = raw[key]
                if not isinstance(section, list):
                    raise BadInput(f"{key!r} must be a list")
                items.extend(section)
        if not found:
            raise BadInput(
                "JSON export does not contain saved_saved_media or saved_saved_collections"
            )
    else:
        raise BadInput("JSON export must be an object or list")

    result: list[dict[str, object]] = []
    for item in items:
        if not isinstance(item, dict):
            raise BadInput("JSON export entry must be an object")
        result.append(item)
    return result


def _item_hrefs(item: dict[str, object]) -> list[str]:
    string_map = item.get("string_map_data")
    if string_map is None:
        return []
    if not isinstance(string_map, dict):
        raise BadInput("string_map_data must be an object")
    hrefs: list[str] = []
    for entry in string_map.values():
        if isinstance(entry, dict):
            href = entry.get("href")
            if isinstance(href, str) and href.strip():
                hrefs.append(href.strip())
    return hrefs


def _parse_json(content: str) -> ParsedExport:
    try:
        raw = json.loads(content)
    except json.JSONDecodeError as exc:
        raise BadInput(f"invalid JSON export: {exc}") from exc

    collector = _HandleCollector()
    for item in _extract_json_items(raw):
        hrefs = _item_hrefs(item)
        # Collection headers in saved_saved_collections carry Name.value and no href.
        if not hrefs:
            continue
        title = item.get("title")
        owner = title.strip().lstrip("@") if isinstance(title, str) else ""
        if owner:
            collector.add(owner)
            continue
        for href in hrefs:
            username = _username_from_url(href)
            if username:
                collector.add(username)
            else:
                collector.skipped_non_profiles += 1
    return collector.build()


def _parse_html(content: str) -> ParsedExport:
    parser = _AnchorParser()
    parser.feed(content)
    parser.close()
    if parser.tag_count == 0:
        raise BadInput("HTML export contains no HTML tags")

    collector = _HandleCollector()
    for href in parser.hrefs:
        if urlsplit(href).scheme.lower() not in ("http", "https"):
            continue
        username = _username_from_url(href)
        if username:
            collector.add(username)
        else:
            collector.skipped_non_profiles += 1
    return collector.build()


def parse_ig_export(content: str, filename: str = "") -> ParsedExport:
    """Parse an Instagram Saved JSON or HTML export into unique seller handles."""
    if not content.strip():
        raise BadInput("export content is empty")
    lower = filename.strip().lower()
    if lower.endswith(".json"):
        return _parse_json(content)
    if lower.endswith((".html", ".htm")):
        return _parse_html(content)
    stripped = content.lstrip()
    if stripped.startswith(("{", "[")):
        return _parse_json(content)
    if "<" in stripped:
        return _parse_html(content)
    raise BadInput("unsupported export format; expected .json or .html")


async def _send_batch(api: ApiClient, batch: list[str]) -> tuple[int, list[str]]:
    try:
        await api.quick_add(batch)
        return len(batch), []
    except QuickAddRejected as exc:
        if len(batch) == 1:
            return 0, [f"rejected {batch[0]}: {exc.reason}"]

    queued = 0
    rejected: list[str] = []
    for line in batch:
        try:
            await api.quick_add([line])
            queued += 1
        except QuickAddRejected as exc:
            rejected.append(f"rejected {line}: {exc.reason}")
    return queued, rejected


async def queue_handles(api: ApiClient, parsed: ParsedExport) -> JobResult:
    """Queue parsed handles via POST /quick-add in batches of at most 100."""
    queued = 0
    rejected: list[str] = []
    lines = [f"@{handle}" for handle in parsed.handles]
    for start in range(0, len(lines), BATCH_SIZE):
        batch = lines[start : start + BATCH_SIZE]
        batch_queued, batch_rejected = await _send_batch(api, batch)
        queued += batch_queued
        rejected.extend(batch_rejected)

    notes = [
        f"queued {queued} handles",
        f"skipped {parsed.skipped_non_profiles} links that are not profiles",
        f"skipped {parsed.skipped_duplicates} duplicates",
        *rejected,
    ]
    return {"resolved_kind": None, "evidence": [], "notes": notes}
