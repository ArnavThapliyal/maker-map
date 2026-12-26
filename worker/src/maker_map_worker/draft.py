"""Build entity fields from fetched pages: JSON-LD, meta tags, ccTLD and shipping wording.

This is the no-LLM path; the LLM, when configured, fills or overrides these fields.
"""

import re
import unicodedata
from collections.abc import Iterator

import pycountry

from .api_client import JsonObject
from .extract import STORE_TYPES, PageData, all_items, organisation, type_names
from .fetch import host_of

# Country-code TLDs that are mostly sold as generic domains and say nothing about origin.
GENERIC_CCTLDS = {
    "io",
    "co",
    "me",
    "ai",
    "tv",
    "cc",
    "ly",
    "fm",
    "gg",
    "so",
    "to",
    "ws",
    "sh",
}
CCTLD_ALIASES = {"uk": "GB"}
TITLE_SEPARATORS = re.compile(r"\s+[|\-–—·:]\s+")
MAX_CATEGORIES = 5

_DOMESTIC = [
    re.compile(p, re.IGNORECASE)
    for p in (
        r"\b(?:do not|don't|cannot|can't|currently not|no longer) ship\w* (?:internationally|outside|abroad|overseas)",
        r"\bonly (?:ship|deliver)\w* (?:within|across|inside|in|to addresses in)\b",
        r"\b(?:ship|deliver)\w* (?:only )?(?:within|across|inside) (?:the )?[a-z ]{2,30}? only\b",
        r"\bdomestic (?:shipping|orders|delivery) only\b",
        r"\bno international (?:shipping|orders|delivery)\b",
    )
]
_INTERNATIONAL = [
    re.compile(p, re.IGNORECASE)
    for p in (
        r"\bship\w* (?:world ?wide|internationally|globally|across the world|to \d+ countries)",
        r"\b(?:international|worldwide|global) (?:shipping|delivery)\b",
        r"\bwe deliver (?:world ?wide|internationally)\b",
    )
]


def slug(text: str) -> str:
    ascii_text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "-", ascii_text.lower()).strip("-")


def country_code(value: object) -> str | None:
    if isinstance(value, dict):
        value = value.get("name") or value.get("addressCountry")
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        return pycountry.countries.lookup(value.strip()).alpha_2
    except LookupError:
        return None


def cctld_country(url: str) -> str | None:
    tld = host_of(url).rsplit(".", 1)[-1]
    if len(tld) != 2 or tld in GENERIC_CCTLDS:
        return None
    if tld in CCTLD_ALIASES:
        return CCTLD_ALIASES[tld]
    country = pycountry.countries.get(alpha_2=tld.upper())
    return country.alpha_2 if country else None


def _text(value: object) -> str | None:
    if isinstance(value, list):
        value = next((v for v in value if isinstance(v, str)), None)
    if isinstance(value, str) and value.strip():
        return " ".join(value.split())
    return None


def _address(org: JsonObject | None) -> JsonObject:
    if org is None:
        return {}
    address = org.get("address")
    if isinstance(address, list):
        address = next((a for a in address if isinstance(a, dict)), None)
    return address if isinstance(address, dict) else {}


def _walk(value: object) -> Iterator[JsonObject]:
    if isinstance(value, dict):
        yield value
        for child in value.values():
            yield from _walk(child)
    elif isinstance(value, list):
        for child in value:
            yield from _walk(child)


def shipping_destinations(pages: list[PageData]) -> list[str]:
    """Countries named in schema.org OfferShippingDetails.shippingDestination."""
    found: list[str] = []
    for node in _walk(all_items(pages)):
        destination = node.get("shippingDestination")
        for place in destination if isinstance(destination, list) else [destination]:
            if isinstance(place, dict):
                code = country_code(place.get("addressCountry"))
                if code and code not in found:
                    found.append(code)
    return found


def shipping_from_text(pages: list[PageData]) -> str | None:
    text = " ".join(page.text for page in pages)
    if any(p.search(text) for p in _DOMESTIC):
        return "domestic_only"
    if any(p.search(text) for p in _INTERNATIONAL):
        return "international"
    return None


def _categories(org: JsonObject | None, pages: list[PageData]) -> list[str]:
    raw: list[str] = []
    for key in ("category", "keywords", "knowsAbout"):
        value = org.get(key) if org else None
        if isinstance(value, str):
            raw.extend(value.split(","))
        elif isinstance(value, list):
            raw.extend(v for v in value if isinstance(v, str))
    if not raw:
        for page in pages:
            if page.meta.get("keywords"):
                raw.extend(page.meta["keywords"].split(","))
                break
    categories: list[str] = []
    for item in raw:
        cleaned = " ".join(item.lower().split())
        if cleaned and cleaned not in categories:
            categories.append(cleaned)
    return categories[:MAX_CATEGORIES]


def _name(org: JsonObject | None, pages: list[PageData]) -> str | None:
    if org and (name := _text(org.get("name"))):
        return name
    home = pages[0]
    if site_name := home.meta.get("og:site_name"):
        return site_name
    if home.title:
        return TITLE_SEPARATORS.split(home.title)[0].strip() or None
    return None


def heuristic_fields(pages: list[PageData]) -> JsonObject:
    """Fields the pages state outright; missing keys mean the pages do not say."""
    if not pages:
        return {}
    org = organisation(pages)
    address = _address(org)
    home = pages[0]
    fields: JsonObject = {}

    name = _name(org, pages)
    if name:
        fields["name"] = name
    fields["entity_type"] = (
        "website_platform" if org and type_names(org) & STORE_TYPES else "maker"
    )

    country = country_code(address.get("addressCountry")) or cctld_country(home.url)
    if country:
        fields["origin_country"] = country
    if region := _text(address.get("addressRegion")):
        fields["origin_region"] = region
    if city := _text(address.get("addressLocality")):
        fields["city"] = city

    destinations = shipping_destinations(pages)
    scope = shipping_from_text(pages)
    if destinations:
        fields["ships_to"] = destinations
        only_home = country is not None and destinations == [country]
        scope = scope or ("domestic_only" if only_home else "international")
    if scope:
        fields["shipping_scope"] = scope
        if scope == "domestic_only" and country and "ships_to" not in fields:
            fields["ships_to"] = [country]

    categories = _categories(org, pages)
    if categories:
        fields["categories"] = categories
    summary = _text(org.get("description")) if org else None
    summary = summary or home.meta.get("description") or home.meta.get("og:description")
    if summary:
        fields["offering_summary"] = summary
    return fields


def missing_required(fields: JsonObject) -> list[str]:
    required = ["name", "origin_country", "shipping_scope", "categories"]
    missing = [key for key in required if not fields.get(key)]
    if fields.get("shipping_scope") == "single_state" and not fields.get(
        "origin_region"
    ):
        missing.append("origin_region")
    return missing


def is_blank(value: object) -> bool:
    return value is None or value == "" or value == []


def merge_llm(heuristic: JsonObject, llm: JsonObject) -> JsonObject:
    """LLM values win where it gave one; empty or null LLM values keep the heuristic value."""
    merged = dict(heuristic)
    for key, value in llm.items():
        if not is_blank(value):
            merged[key] = value
    return merged


def hints(fields: JsonObject) -> str:
    return "\n".join(f"- {key}: {value}" for key, value in fields.items()) or "- none"


def pages_text(pages: list[PageData]) -> str:
    parts = []
    for page in pages:
        header = f"## {page.url}\n{page.title}\n{page.meta.get('description', '')}"
        parts.append(f"{header}\n{page.text}")
    return "\n\n".join(parts)
