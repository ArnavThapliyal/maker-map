"""Turn a pasted Quick-Add line into a job payload for the Stage 3 collector."""

import re
from urllib.parse import urlsplit

from pydantic import JsonValue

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
    "linktr.ee": "linktree",
}
# Path segments that come before the seller's name, e.g. etsy.com/shop/<name>.
NAME_PREFIXES = {
    "etsy": {"shop"},
    # instagram.com/_u/<name> is the app-link form of a profile URL.
    "instagram": {"stories", "_u"},
    "youtube": {"c", "user"},
}
# First path segments that point at a post, listing or app page rather than a seller.
NOT_A_SELLER = {
    "instagram": {"p", "reel", "reels", "tv", "explore", "accounts"},
    "tiktok": {"t", "tag", "discover", "video"},
    "etsy": {"listing", "market", "search", "c"},
    "facebook": {"profile.php", "groups", "events", "watch", "marketplace", "share"},
    "threads": {"t", "search"},
    "pinterest": {"pin", "search", "ideas"},
    "youtube": {"watch", "shorts", "playlist", "results", "channel"},
    "x": {"i", "home", "search", "hashtag", "intent"},
    "linktree": set(),
}
USERNAME = re.compile(r"^[A-Za-z0-9._-]{1,64}$")
DOMAIN = re.compile(r"^(?:[A-Za-z0-9-]+\.)+[A-Za-z]{2,}$")
# A bare "name.word" is ambiguous (handle or domain). Treat it as a domain only when the
# last label looks like a TLD by length; the collector re-checks either way.
MAX_TLD_LENGTH = 6


class QuickAddError(ValueError):
    pass


def normalise(item: str) -> dict[str, JsonValue]:
    text = item.strip()
    if not text:
        raise QuickAddError("item is blank")

    if text.startswith("@"):
        return _handle(text[1:], text)

    if "://" in text or "/" in text:
        url = text if "://" in text else f"https://{text}"
        return _from_url(url, text)

    if DOMAIN.match(text) and len(text.rsplit(".", 1)[1]) <= MAX_TLD_LENGTH:
        domain = text.lower()
        if _platform(domain) is not None:
            raise QuickAddError(_NO_SELLER.format(raw=text))
        return _website(domain, f"https://{domain}", text)

    return _handle(text, text)


_NO_SELLER = (
    "{raw!r} links to a post or page, not a seller; paste their profile link or @handle"
)


def _platform(host: str) -> str | None:
    """The social platform a host belongs to, subdomains (m., mobile.) included."""
    for social, platform in SOCIAL_HOSTS.items():
        if host == social or host.endswith(f".{social}"):
            return platform
    return None


def _handle(username: str, raw: str) -> dict[str, JsonValue]:
    if not USERNAME.match(username):
        raise QuickAddError(f"{raw!r} is not a handle, social URL or website")
    return {"input_kind": "handle", "raw": raw, "platform": None, "username": username}


def _website(domain: str, url: str, raw: str) -> dict[str, JsonValue]:
    return {"input_kind": "website", "raw": raw, "domain": domain, "url": url}


def _from_url(url: str, raw: str) -> dict[str, JsonValue]:
    try:
        parts = urlsplit(url)
    except ValueError:
        # urlsplit rejects an unbalanced "[" as a malformed IPv6 host.
        raise QuickAddError(f"{raw!r} is not a valid URL") from None
    host = (parts.hostname or "").lower().removeprefix("www.")
    if parts.scheme not in ("http", "https") or not DOMAIN.match(host):
        raise QuickAddError(f"{raw!r} is not a valid URL")

    platform = _platform(host)
    if platform is None:
        return _website(host, url, raw)
    # A social site is never the seller's website: without a profile in the path
    # there is nobody to look up.
    segments = [s for s in parts.path.split("/") if s]
    if segments and segments[0] in NAME_PREFIXES.get(platform, set()):
        segments = segments[1:]
    if not segments or segments[0] in NOT_A_SELLER[platform]:
        raise QuickAddError(_NO_SELLER.format(raw=raw))
    username = segments[0].removeprefix("@")
    if not USERNAME.match(username):
        raise QuickAddError(_NO_SELLER.format(raw=raw))
    return {
        "input_kind": "social_url",
        "raw": raw,
        "platform": platform,
        "username": username,
        "url": url,
    }
