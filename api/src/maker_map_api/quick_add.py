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
        return _website(domain, f"https://{domain}", text)

    return _handle(text, text)


def _handle(username: str, raw: str) -> dict[str, JsonValue]:
    if not USERNAME.match(username):
        raise QuickAddError(f"{raw!r} is not a handle, social URL or website")
    return {"input_kind": "handle", "raw": raw, "platform": None, "username": username}


def _website(domain: str, url: str, raw: str) -> dict[str, JsonValue]:
    return {"input_kind": "website", "raw": raw, "domain": domain, "url": url}


def _from_url(url: str, raw: str) -> dict[str, JsonValue]:
    parts = urlsplit(url)
    host = (parts.hostname or "").lower().removeprefix("www.").removeprefix("m.")
    if parts.scheme not in ("http", "https") or not DOMAIN.match(host):
        raise QuickAddError(f"{raw!r} is not a valid URL")

    platform = SOCIAL_HOSTS.get(host)
    segments = [s for s in parts.path.split("/") if s]
    if platform and segments:
        username = segments[0].removeprefix("@")
        if USERNAME.match(username):
            return {
                "input_kind": "social_url",
                "raw": raw,
                "platform": platform,
                "username": username,
                "url": url,
            }
    return _website(host, url, raw)
