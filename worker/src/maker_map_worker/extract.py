"""Turn fetched HTML into links, metadata, structured data and main text."""

import logging
import re
from dataclasses import dataclass, field
from html.parser import HTMLParser
from urllib.parse import urljoin, urlsplit

import extruct
import trafilatura

from .api_client import JsonObject
from .fetch import Page, host_in, host_of

log = logging.getLogger(__name__)

# SOCIAL_HOSTS, NAME_PREFIXES and NOT_A_SELLER mirror api/src/maker_map_api/quick_add.py
# so a handle found on a crawled page matches the one Quick-Add stores.
SOCIAL_HOSTS = {
    "instagram.com": "instagram",
    "tiktok.com": "tiktok",
    "etsy.com": "etsy",
    "facebook.com": "facebook",
    "threads.net": "threads",
    "pinterest.com": "pinterest",
    "youtube.com": "youtube",
    "x.com": "x",
    "twitter.com": "x",
}
NAME_PREFIXES = {
    "etsy": {"shop"},
    # instagram.com/_u/<name> is the app-link form of a profile URL.
    "instagram": {"stories", "_u"},
    "youtube": {"c", "user"},
}
NOT_A_SELLER = {
    "instagram": {"p", "reel", "reels", "tv", "explore", "accounts", "highlights"},
    "tiktok": {"t", "tag", "discover", "video"},
    "etsy": {"listing", "market", "search", "c"},
    "facebook": {"profile.php", "groups", "events", "watch", "marketplace", "share"},
    "threads": {"t", "search"},
    "pinterest": {"pin", "search", "ideas"},
    "youtube": {"watch", "shorts", "playlist", "results", "channel"},
    "x": {"i", "home", "search", "hashtag", "intent"},
}
# Share buttons, embeds and site-policy links that crawled pages carry on every platform;
# Quick-Add never sees these because people paste profile links.
SITE_CHROME_SEGMENTS = {
    "share",
    "sharer",
    "sharer.php",
    "intent",
    "home",
    "hashtag",
    "search",
    "embed",
    "plugins",
    "dialog",
    "tr",
    "about",
    "legal",
    "privacy",
    "help",
    "login",
    "signup",
}
LINK_IN_BIO_HOSTS = ("linktr.ee", "beacons.ai", "lnk.bio", "bio.link", "campsite.bio")
USERNAME = re.compile(r"^[A-Za-z0-9._-]{1,64}$")
CRAWL_HINTS = ("about", "shipping", "delivery", "faq", "contact", "policy", "story")
STORE_TYPES = {
    "Store",
    "OnlineStore",
    "OnlineBusiness",
    "ClothingStore",
    "JewelryStore",
    "HomeGoodsStore",
}
ORG_TYPES = STORE_TYPES | {
    "Organization",
    "LocalBusiness",
    "Brand",
    "Corporation",
    "Person",
}
MAX_TEXT_CHARS = 6000


@dataclass(frozen=True)
class Link:
    url: str
    text: str


@dataclass
class PageData:
    url: str
    retrieved_at: str
    title: str = ""
    meta: dict[str, str] = field(default_factory=dict)
    links: list[Link] = field(default_factory=list)
    structured: list[JsonObject] = field(default_factory=list)
    text: str = ""

    @property
    def host(self) -> str:
        return host_of(self.url)


# Text inside these never belongs to a link label or the page title.
_HIDDEN_TAGS = frozenset({"script", "style", "svg", "template", "noscript"})


class _LinkMetaParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.title = ""
        self.meta: dict[str, str] = {}
        self.anchors: list[tuple[str, list[str]]] = []
        self._in_title = False
        self._title_done = False
        self._in_anchor = False
        self._hidden_depth = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        values = {name: value or "" for name, value in attrs}
        if tag in _HIDDEN_TAGS:
            self._hidden_depth += 1
        elif tag == "a":
            # A new <a> ends any unclosed one, as browsers do.
            self._in_anchor = bool(values.get("href"))
            if self._in_anchor:
                self.anchors.append((values["href"], []))
        elif tag == "title" and not self._title_done and not self._hidden_depth:
            self._in_title = True
        elif tag == "meta":
            key = (values.get("property") or values.get("name") or "").lower()
            if key and "content" in values:
                self.meta.setdefault(key, values["content"].strip())

    def handle_endtag(self, tag: str) -> None:
        if tag in _HIDDEN_TAGS:
            self._hidden_depth = max(0, self._hidden_depth - 1)
        elif tag == "a":
            self._in_anchor = False
        elif tag == "title" and self._in_title:
            self._in_title = False
            self._title_done = True

    def handle_data(self, data: str) -> None:
        if self._hidden_depth:
            return
        if self._in_title:
            self.title += data
        elif self._in_anchor:
            self.anchors[-1][1].append(data)


def parse_page(page: Page) -> PageData:
    parser = _LinkMetaParser()
    parser.feed(page.html)
    links: list[Link] = []
    seen: set[str] = set()
    for href, text in parser.anchors:
        absolute = urljoin(page.url, href.strip())
        if urlsplit(absolute).scheme not in ("http", "https") or absolute in seen:
            continue
        seen.add(absolute)
        links.append(Link(absolute, " ".join("".join(text).split())))
    return PageData(
        url=page.url,
        retrieved_at=page.retrieved_at,
        title=" ".join(parser.title.split()),
        meta=parser.meta,
        links=links,
        structured=_structured(page),
        text=(trafilatura.extract(page.html, url=page.url, favor_recall=True) or "")[
            :MAX_TEXT_CHARS
        ],
    )


def _structured(page: Page) -> list[JsonObject]:
    data = extruct.extract(
        page.html,
        base_url=page.url,
        syntaxes=["json-ld", "microdata"],
        uniform=True,
        errors="log",
    )
    items: list[JsonObject] = []
    for syntax in ("json-ld", "microdata"):
        for item in data.get(syntax, []):
            if not isinstance(item, dict):
                continue
            graph = item.get("@graph")
            if isinstance(graph, list):
                items.extend(node for node in graph if isinstance(node, dict))
            else:
                items.append(item)
    return items


def social_platform(url: str) -> str | None:
    """The platform of a social URL, subdomains (m., mobile.) included."""
    host = host_of(url)
    for social, platform in SOCIAL_HOSTS.items():
        if host == social or host.endswith(f".{social}"):
            return platform
    return None


def social_profile(url: str) -> tuple[str, str] | None:
    """The (platform, username) a profile URL points to, or None for other links."""
    platform = social_platform(url)
    if platform is None:
        return None
    segments = [s for s in urlsplit(url).path.split("/") if s]
    if segments and segments[0] in NAME_PREFIXES.get(platform, set()):
        segments = segments[1:]
    if not segments:
        return None
    first = segments[0]
    if first in NOT_A_SELLER[platform] or first.lower() in SITE_CHROME_SEGMENTS:
        return None
    username = first.removeprefix("@")
    return (platform, username) if USERNAME.match(username) else None


def is_link_in_bio(url: str) -> bool:
    return host_in(url, LINK_IN_BIO_HOSTS)


def is_social_or_bio(url: str) -> bool:
    return social_platform(url) is not None or is_link_in_bio(url)


def profiles(data: PageData) -> set[tuple[str, str]]:
    found = {p for link in data.links if (p := social_profile(link.url))}
    for item in data.structured:
        same_as = item.get("sameAs")
        urls = same_as if isinstance(same_as, list) else [same_as]
        found.update(p for u in urls if isinstance(u, str) and (p := social_profile(u)))
    return found


def external_sites(data: PageData) -> list[str]:
    """Links to other hosts that are not social or link-in-bio pages: candidate seller sites."""
    sites: list[str] = []
    hosts: set[str] = {data.host}
    for link in data.links:
        host = host_of(link.url)
        if host in hosts or is_social_or_bio(link.url):
            continue
        hosts.add(host)
        sites.append(link.url)
    return sites


def links_to_host(data: PageData, host: str) -> bool:
    return any(host_of(link.url) == host for link in data.links)


def crawl_targets(data: PageData, limit: int) -> list[str]:
    """Same-site about, shipping, FAQ and contact pages."""
    targets: list[str] = []
    for link in data.links:
        if host_of(link.url) != data.host or link.url.split("#")[0] == data.url:
            continue
        label = f"{urlsplit(link.url).path} {link.text}".lower()
        if any(hint in label for hint in CRAWL_HINTS) and link.url not in targets:
            targets.append(link.url)
        if len(targets) >= limit:
            break
    return targets


def type_names(item: JsonObject) -> set[str]:
    raw = item.get("@type")
    names = raw if isinstance(raw, list) else [raw]
    return {str(n).rsplit("/", 1)[-1] for n in names if n}


def organisation(pages: list[PageData]) -> JsonObject | None:
    for data in pages:
        for item in data.structured:
            if type_names(item) & ORG_TYPES:
                return item
    return None


def all_items(pages: list[PageData]) -> list[JsonObject]:
    return [item for data in pages for item in data.structured]
