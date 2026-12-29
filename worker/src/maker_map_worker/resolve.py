"""Re-check the Quick-Add guess and resolve handles and websites through the open web.

Rules: docs/features/03-quick-add-and-collector.md, "Re-checking the input guess".
"""

import asyncio
import logging
import re
import socket
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from urllib.parse import urlsplit

from .api_client import Evidence, JsonObject, ResolvedKind, SourceMethod
from .config import Settings
from .extract import (
    PageData,
    crawl_targets,
    external_sites,
    is_link_in_bio,
    is_social_or_bio,
    links_to_host,
    parse_page,
    profiles,
    social_profile,
)
from .fetch import Fetcher, FetchError, Page, entry_url, host_of, now_iso
from .search import SearchResult, SearchUnavailable, SearxClient

log = logging.getLogger(__name__)

Handle = tuple[str, str]
DnsLookup = Callable[[str], Awaitable[bool]]

# Any-length last label: the API's 2-6 letter cut-off is only its first guess.
NAME_DOT_WORD = re.compile(r"^(?:[A-Za-z0-9-]+\.)+[A-Za-z]{2,}$")
MAX_BIO_PAGES = 2
MAX_SEARCH_SITES = 2
PROFILE_URLS = {
    "instagram": "https://www.instagram.com/{}/",
    "tiktok": "https://www.tiktok.com/@{}",
    "etsy": "https://www.etsy.com/shop/{}",
    "facebook": "https://www.facebook.com/{}",
    "threads": "https://www.threads.net/@{}",
    "pinterest": "https://www.pinterest.com/{}/",
    "youtube": "https://www.youtube.com/@{}",
    "x": "https://x.com/{}",
}


class BadInput(ValueError):
    """The job payload can never succeed; reported as a non-retryable failure."""


async def system_dns_lookup(domain: str) -> bool:
    try:
        await asyncio.get_running_loop().getaddrinfo(
            domain, 443, type=socket.SOCK_STREAM
        )
    except (socket.gaierror, UnicodeError):
        return False
    return True


def profile_url(handle: Handle) -> str | None:
    template = PROFILE_URLS.get(handle[0])
    return template.format(handle[1]) if template else None


def same_handle(a: Handle, b: Handle) -> bool:
    return a[0] == b[0] and a[1].lower() == b[1].lower()


@dataclass
class Resolution:
    resolved_kind: ResolvedKind
    handle: Handle | None = None
    pages: list[PageData] = field(default_factory=list)
    site_profiles: set[Handle] = field(default_factory=set)
    bio_confirmed: set[Handle] = field(default_factory=set)
    search_confirmed: set[Handle] = field(default_factory=set)
    evidence: list[Evidence] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    search_outage: str | None = None

    @property
    def website(self) -> str | None:
        # The first page is the seller's entry point: keep its path, since a shop on a
        # shared platform (ko-fi.com/<name>) is identified by it.
        return entry_url(self.pages[0].url) if self.pages else None

    def links_handle(self, handle: Handle) -> bool:
        return any(same_handle(handle, h) for h in self.site_profiles)

    def bio_links_site(self, handle: Handle) -> bool:
        return any(same_handle(handle, h) for h in self.bio_confirmed)

    def confirmed(self, handle: Handle) -> bool:
        known = self.site_profiles | self.bio_confirmed | self.search_confirmed
        return any(same_handle(handle, h) for h in known)

    def add_evidence(self, url: str, method: SourceMethod, retrieved_at: str) -> None:
        if all(item["url"] != url for item in self.evidence):
            self.evidence.append(
                {"url": url, "method": method, "retrieved_at": retrieved_at}
            )


class Resolver:
    def __init__(
        self,
        settings: Settings,
        fetcher: Fetcher,
        search: SearxClient,
        dns_lookup: DnsLookup = system_dns_lookup,
    ) -> None:
        self._settings = settings
        self._fetcher = fetcher
        self._search = search
        self._dns_lookup = dns_lookup

    async def quick_add(self, payload: JsonObject) -> Resolution:
        kind = payload.get("input_kind")
        raw = str(payload.get("raw") or "").strip()
        if kind == "website":
            url = payload.get("url") or f"https://{payload.get('domain')}"
            return await self.from_website(str(url), "website")
        if kind == "handle":
            username = _required(payload, "username")
            if NAME_DOT_WORD.match(raw):
                home = await self._domain_answers(raw.lower())
                if home is not None:
                    resolution = await self.from_website(home.url, "website", home=home)
                    resolution.notes.append(
                        f"{raw!r} answers DNS and HTTP 200, so it was treated as a website"
                    )
                    return resolution
            platform = payload.get("platform")
            resolution = await self.from_handle(
                (str(platform) if platform else "instagram", username), "handle"
            )
            if not platform:
                resolution.notes.append(
                    "bare handle assumed to be an Instagram username"
                )
            return resolution
        if kind == "social_url":
            platform = _required(payload, "platform")
            username = _required(payload, "username")
            if platform == "linktree":
                return await self.from_bio_page(str(payload.get("url")), "social_url")
            return await self.from_handle((platform, username), "social_url")
        raise BadInput(f"unknown input_kind {kind!r}")

    async def from_website(
        self,
        url: str,
        kind: ResolvedKind,
        home: Page | None = None,
        handle: Handle | None = None,
        confirm_links: bool = True,
    ) -> Resolution:
        """Crawl the site; with `confirm_links`, also search for the handle's link-in-bio."""
        resolution = Resolution(resolved_kind=kind, handle=handle)
        try:
            await self._crawl_site(url, resolution, home)
        except FetchError as exc:
            resolution.resolved_kind = "unresolved"
            resolution.notes.append(f"website did not load: {exc}")
            return resolution
        if resolution.handle is None:
            resolution.handle = _primary(resolution.site_profiles)
        if confirm_links:
            await self._confirm_bio_links(resolution)
        return resolution

    async def from_handle(self, handle: Handle, kind: ResolvedKind) -> Resolution:
        resolution = Resolution(resolved_kind=kind, handle=handle)
        results = await self._search_handle(handle, resolution)
        if not results and resolution.search_outage is not None:
            # Search is the only way to resolve a bare handle; requeue rather than
            # settle the job as unresolved while SearXNG is down or still starting.
            raise FetchError(
                f"search for {handle[1]!r}", resolution.search_outage, retryable=True
            )
        sites: list[str] = []
        for result in [r for r in results if is_link_in_bio(r.url)][:MAX_BIO_PAGES]:
            bio = await self._fetch_parsed(result.url, resolution)
            if bio is not None and _bio_belongs_to(bio, handle):
                resolution.search_confirmed.add(handle)
                sites.extend(external_sites(bio))
        from_bio = bool(sites)
        if not sites:
            sites = _sites_from_search(results, handle)
            if sites:
                resolution.add_evidence(sites[0], "web_search", now_iso())
        for site in sites[:MAX_SEARCH_SITES]:
            try:
                await self._crawl_site(site, resolution)
            except FetchError as exc:
                resolution.notes.append(f"candidate site did not load: {exc}")
                continue
            if from_bio:
                resolution.bio_confirmed.add(handle)
            break
        if not resolution.confirmed(handle) and not resolution.pages:
            resolution.resolved_kind = "unresolved"
            resolution.notes.append(
                f"nothing on the open web links to {handle[0]} handle {handle[1]!r}"
            )
        return resolution

    async def from_bio_page(self, url: str, kind: ResolvedKind) -> Resolution:
        resolution = Resolution(resolved_kind=kind)
        bio = await self._fetch_parsed(url, resolution)
        if bio is None:
            resolution.resolved_kind = "unresolved"
            return resolution
        handles = profiles(bio)
        resolution.handle = _primary(handles)
        for site in external_sites(bio)[:MAX_SEARCH_SITES]:
            try:
                await self._crawl_site(site, resolution)
            except FetchError as exc:
                resolution.notes.append(f"linked site did not load: {exc}")
                continue
            resolution.bio_confirmed.update(handles)
            break
        if not resolution.pages:
            resolution.resolved_kind = "unresolved"
            resolution.notes.append(
                "the link-in-bio page links to no reachable website"
            )
        return resolution

    async def site_alive(self, url: str) -> tuple[bool, str]:
        try:
            page = await self._fetcher.get(url, render=False)
        except FetchError as exc:
            return False, exc.reason
        return True, f"HTTP {page.status}"

    async def _domain_answers(self, domain: str) -> Page | None:
        if not await self._dns_lookup(domain):
            return None
        try:
            page = await self._fetcher.get(f"https://{domain}/")
        except FetchError:
            return None
        return page if page.status == 200 else None

    async def _crawl_site(
        self, url: str, resolution: Resolution, home: Page | None = None
    ) -> None:
        """Fetch the home page (raising FetchError if it fails) and its about/shipping pages."""
        page = home or await self._fetcher.get(url)
        # Three HTML parses per page: keep them off the loop so heartbeats stay on time.
        data = await asyncio.to_thread(parse_page, page)
        resolution.pages = [data]
        resolution.add_evidence(data.url, "site_crawl", data.retrieved_at)
        for target in crawl_targets(data, self._settings.max_pages_per_site - 1):
            extra = await self._fetch_parsed(target, resolution)
            if extra is not None:
                resolution.pages.append(extra)
        for item in resolution.pages:
            resolution.site_profiles.update(profiles(item))

    async def confirm_bio_links(self, resolution: Resolution, handle: Handle) -> None:
        """Check one more of the record's handles against the crawled site."""
        await self._confirm_bio_links(resolution, handle)

    async def _confirm_bio_links(
        self, resolution: Resolution, handle: Handle | None = None
    ) -> None:
        """Find the handle's link-in-bio page and check that it points back to the site."""
        handle = handle or resolution.handle
        if handle is None or not resolution.pages:
            return
        site_host = resolution.pages[0].host
        bio_urls = [
            link.url
            for data in resolution.pages
            for link in data.links
            if is_link_in_bio(link.url)
        ]
        results = await self._search_handle(handle, resolution)
        bio_urls.extend(r.url for r in results if is_link_in_bio(r.url))
        for result in results:
            profile = social_profile(result.url)
            if (
                profile is not None
                and same_handle(profile, handle)
                and result.mentions(site_host)
            ):
                resolution.bio_confirmed.add(handle)
                resolution.add_evidence(result.url, "web_search", now_iso())
        for url in list(dict.fromkeys(bio_urls))[:MAX_BIO_PAGES]:
            bio = await self._fetch_parsed(url, resolution)
            if (
                bio is not None
                and _bio_belongs_to(bio, handle)
                and links_to_host(bio, site_host)
            ):
                resolution.bio_confirmed.add(handle)

    async def _search_handle(
        self, handle: Handle, resolution: Resolution
    ) -> list[SearchResult]:
        results: list[SearchResult] = []
        for query in (f'"{handle[1]}"', f'"{handle[1]}" {handle[0]}'):
            for result in await self._run_search(query, resolution):
                if result.url not in {r.url for r in results}:
                    results.append(result)
        for result in results:
            profile = social_profile(result.url)
            if profile is not None and same_handle(profile, handle):
                resolution.search_confirmed.add(handle)
                resolution.add_evidence(result.url, "web_search", now_iso())
        return results

    async def _run_search(
        self, query: str, resolution: Resolution
    ) -> list[SearchResult]:
        try:
            return await self._search.search(query)
        except SearchUnavailable as exc:
            if exc.transient and resolution.search_outage is None:
                resolution.search_outage = str(exc)
            note = f"search unavailable: {exc}"
            if note not in resolution.notes:
                resolution.notes.append(note)
            return []

    async def _fetch_parsed(self, url: str, resolution: Resolution) -> PageData | None:
        try:
            page = await self._fetcher.get(url)
        except FetchError as exc:
            log.info("skipped %s", exc)
            return None
        data = await asyncio.to_thread(parse_page, page)
        resolution.add_evidence(data.url, "site_crawl", data.retrieved_at)
        return data


def _required(payload: JsonObject, key: str) -> str:
    value = payload.get(key)
    if not isinstance(value, str) or not value:
        raise BadInput(f"payload is missing {key!r}")
    return value


def _primary(handles: set[Handle]) -> Handle | None:
    if not handles:
        return None
    return min(handles, key=lambda h: (h[0] != "instagram", h[0], h[1].lower()))


def _bio_belongs_to(bio: PageData, handle: Handle) -> bool:
    """A link-in-bio page is the handle's if it links to the profile or is named after it."""
    if any(same_handle(handle, h) for h in profiles(bio)):
        return True
    segments = [s for s in urlsplit(bio.url).path.split("/") if s]
    return bool(segments) and segments[0].removeprefix("@").lower() == handle[1].lower()


MIN_HANDLE_CHARS = 3
# Second-level labels under a country code ("myshop.co.uk"), cut along with the TLD.
_SECOND_LEVEL = {"co", "com", "org", "net", "ac", "gov", "edu", "ltd", "plc"}


def _site_name(url: str) -> str:
    """The host without www., its TLD and any second-level label: "myshop.co.uk" -> "myshop"."""
    labels = host_of(url).split(".")[:-1]
    if len(labels) > 1 and labels[-1] in _SECOND_LEVEL:
        labels = labels[:-1]
    return ".".join(labels)


def _sites_from_search(results: list[SearchResult], handle: Handle) -> list[str]:
    """Non-social search hits that mention the handle, or whose host spells it."""
    squashed = re.sub(r"[._-]", "", handle[1].lower())
    # Very short handles (@co, @in) would match the TLD or any host.
    if len(squashed) < MIN_HANDLE_CHARS:
        return []
    sites: list[str] = []
    for result in results:
        if is_social_or_bio(result.url):
            continue
        name = _site_name(result.url)
        if result.mentions(handle[1]) or squashed in re.sub(r"[._-]", "", name):
            sites.append(result.url)
    return sites
