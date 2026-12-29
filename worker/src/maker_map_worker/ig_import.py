"""Parse Instagram Saved JSON and HTML exports into deduplicated @username handles."""

import json
import re
from dataclasses import dataclass
from html.parser import HTMLParser
from urllib.parse import urlsplit

import httpx

from .api_client import ApiClient, JobResult, QuickAddRejected
from .extract import social_platform, social_profile
from .resolve import BadInput

BATCH_SIZE = 100
_COLLECTION_KEYS = ("saved_saved_media", "saved_saved_collections")
IG_USERNAME = re.compile(r"^[A-Za-z0-9._]{1,30}$")
_POST_OR_REEL_SEGMENTS = frozenset({"p", "reel", "reels", "tv"})
_STOP_ANCESTORS = frozenset({"html", "body", "main", "ul", "ol", "table", "tbody"})
_IGNORED_TEXT_TAGS = frozenset(
    # Meta's HTML export puts each card's owner in an <h2>, so h2 text is kept.
    {"head", "title", "script", "style", "a", "h1", "h3", "h4", "h5", "h6"}
)
_VOID_TAGS = frozenset(
    {
        "area",
        "base",
        "br",
        "col",
        "embed",
        "hr",
        "img",
        "input",
        "link",
        "meta",
        "param",
        "source",
        "track",
        "wbr",
    }
)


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


class _Element:
    def __init__(self, tag: str, parent: "_Element | None" = None) -> None:
        self.tag = tag
        self.parent = parent
        self.children: list[_Element | str] = []
        self.anchor_count = 0


class _HtmlExportParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.tag_count = 0
        self.root = _Element("document")
        self._stack: list[_Element] = [self.root]
        self.anchors: list[tuple[str, _Element]] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        lower = tag.lower()
        self.tag_count += 1
        if lower in _VOID_TAGS:
            return
        parent = self._stack[-1]
        node = _Element(lower, parent)
        parent.children.append(node)
        self._stack.append(node)
        if lower != "a":
            return
        for name, value in attrs:
            if name.lower() == "href" and value and value.strip():
                self.anchors.append((value.strip(), node))
                cur: _Element | None = node
                while cur is not None:
                    cur.anchor_count += 1
                    cur = cur.parent
                break

    def handle_endtag(self, tag: str) -> None:
        lower = tag.lower()
        for idx in range(len(self._stack) - 1, 0, -1):
            if self._stack[idx].tag == lower:
                del self._stack[idx:]
                break

    def handle_data(self, data: str) -> None:
        if any(el.tag in _IGNORED_TEXT_TAGS for el in self._stack):
            return
        current = self._stack[-1]
        if current.children and isinstance(current.children[-1], str):
            current.children[-1] += data
        else:
            current.children.append(data)


def _is_valid_username(text: str) -> bool:
    return bool(IG_USERNAME.match(text)) and any(c.isalpha() for c in text)


def _username_from_url(url: str) -> str | None:
    if social_platform(url) != "instagram":
        return None
    profile = social_profile(url)
    if profile is None:
        return None
    return profile[1] if _is_valid_username(profile[1]) else None


def _is_post_or_reel_url(url: str) -> bool:
    if social_platform(url) != "instagram":
        return False
    segments = [s for s in urlsplit(url).path.split("/") if s]
    return bool(segments) and segments[0] in _POST_OR_REEL_SEGMENTS


def _entry_block(anchor: _Element) -> _Element:
    block = anchor
    cur = anchor.parent
    while cur is not None and cur.tag not in _STOP_ANCESTORS and cur.tag != "document":
        if cur.anchor_count > 1:
            break
        block = cur
        cur = cur.parent
    return block


def _preceding_texts(node: _Element, stop_at: _Element) -> tuple[list[str], bool]:
    texts: list[str] = []
    for child in node.children:
        if child is stop_at:
            return texts, True
        if isinstance(child, str):
            cleaned = child.strip()
            if cleaned:
                texts.append(cleaned)
        else:
            sub_texts, found = _preceding_texts(child, stop_at)
            texts.extend(sub_texts)
            if found:
                return texts, True
    return texts, False


_HEADINGS = frozenset({"h1", "h2", "h3", "h4", "h5", "h6"})


def _link_row(anchor: _Element) -> _Element | None:
    """The lowest element that holds the link next to something else, such as a label."""
    node = anchor.parent
    while node is not None:
        elements = [child for child in node.children if isinstance(child, _Element)]
        has_text = any(
            isinstance(child, str) and child.strip() for child in node.children
        )
        if has_text or len(elements) > 1:
            return node
        node = node.parent
    return None


def _holds(node: _Element, anchor: _Element) -> bool:
    current: _Element | None = anchor
    while current is not None:
        if current is node:
            return True
        current = current.parent
    return False


def _starts_with_heading(row: _Element, anchor: _Element) -> bool:
    for child in row.children:
        if isinstance(child, str):
            if child.strip():
                return False
            continue
        if _holds(child, anchor):
            return False
        return child.tag in _HEADINGS
    return False


def _unwrap(block: _Element, anchor: _Element) -> _Element:
    """Step down through wrappers to the card: the first element with more than one part.

    Exports wrap each card in any number of containers (list items, sections, divs)
    that hold nothing else. The row that holds the link is entered only when a heading
    leads it, which makes it the card; otherwise its first text is a label such as
    "Saved on" or "Gespeichert", never the owner.
    """
    row = _link_row(anchor)
    while True:
        elements = [child for child in block.children if isinstance(child, _Element)]
        has_text = any(
            isinstance(child, str) and child.strip() for child in block.children
        )
        if has_text or len(elements) != 1 or elements[0] is anchor:
            return block
        if elements[0] is row and not _starts_with_heading(row, anchor):
            return block
        block = elements[0]


def _owner_before_anchor(anchor: _Element) -> str | None:
    """The username in the card header, before the part that holds the link.

    Only text from earlier siblings counts: the label next to the link ("Saved on",
    or one word in other languages, such as "Gespeichert") is not an owner.
    """
    block = _unwrap(_entry_block(anchor), anchor)
    header: list[str] = []
    for child in block.children:
        if child is anchor:
            break
        if isinstance(child, str):
            if child.strip():
                header.append(child.strip())
            continue
        texts, found = _preceding_texts(child, anchor)
        if found:
            break
        header.extend(texts)
    return next((text for text in header if _is_valid_username(text)), None)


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
        if owner and _is_valid_username(owner):
            collector.add(owner)
            continue
        # A title that is not a username (a caption, a localised label) still leaves the
        # links to try.
        for href in hrefs:
            username = _username_from_url(href)
            if username:
                collector.add(username)
            else:
                collector.skipped_non_profiles += 1
    return collector.build()


def _parse_html(content: str) -> ParsedExport:
    parser = _HtmlExportParser()
    parser.feed(content)
    parser.close()
    if parser.tag_count == 0:
        raise BadInput("HTML export contains no HTML tags")

    collector = _HandleCollector()
    for href, anchor in parser.anchors:
        if urlsplit(href).scheme.lower() not in ("http", "https"):
            continue
        username = _username_from_url(href)
        if username is None and _is_post_or_reel_url(href):
            username = _owner_before_anchor(anchor)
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


async def queue_handles(api: ApiClient, parsed: ParsedExport) -> JobResult:
    """Queue parsed handles via POST /quick-add in batches of at most 100."""
    queued = 0
    rejected: list[str] = []
    stopped_note: str | None = None
    lines = [f"@{handle}" for handle in parsed.handles]

    for start in range(0, len(lines), BATCH_SIZE):
        batch = lines[start : start + BATCH_SIZE]
        try:
            await api.quick_add(batch)
            queued += len(batch)
            continue
        except httpx.HTTPError as exc:
            # Propagate if nothing was queued yet so a retry does not duplicate work.
            if queued == 0:
                raise
            remaining = len(lines) - start
            stopped_note = (
                f"stopped early: {type(exc).__name__}: {exc}; "
                f"{remaining} handles not queued"
            )
            break
        except QuickAddRejected as exc:
            if len(batch) == 1:
                rejected.append(f"rejected {batch[0]}: {exc.reason}")
                continue

        for offset, line in enumerate(batch):
            try:
                await api.quick_add([line])
                queued += 1
            except QuickAddRejected as exc:
                rejected.append(f"rejected {line}: {exc.reason}")
            except httpx.HTTPError as exc:
                if queued == 0:
                    raise
                remaining = len(lines) - (start + offset)
                stopped_note = (
                    f"stopped early: {type(exc).__name__}: {exc}; "
                    f"{remaining} handles not queued"
                )
                break
        if stopped_note is not None:
            break

    notes = [
        f"queued {queued} handles",
        f"skipped {parsed.skipped_non_profiles} links that are not profiles",
        f"skipped {parsed.skipped_duplicates} duplicates",
        *rejected,
    ]
    if stopped_note is not None:
        notes.append(stopped_note)
    return {"resolved_kind": None, "evidence": [], "notes": notes}
