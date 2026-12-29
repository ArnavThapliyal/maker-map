"""Natural-language query parsing: OpenAI-compatible LLM with deterministic rules fallback."""

from __future__ import annotations

import json
import re
import sqlite3
from typing import Literal

import httpx
from typing_extensions import TypedDict

from . import repository

ENTITY_TYPES = frozenset({"maker", "website_platform"})
SHIPPING_SCOPES = frozenset(
    {"international", "domestic_only", "single_state", "domestic"}
)
PRICE_TIERS = frozenset({"budget", "mid", "premium"})
COUNTRY_RE = re.compile(r"^[A-Z]{2}$")

NL_SEARCH_SCHEMA: dict[str, object] = {
    "type": "object",
    "additionalProperties": False,
    "required": [
        "keywords",
        "entity_type",
        "category",
        "shipping_scope",
        "origin_country",
        "price_tier",
        "format",
    ],
    "properties": {
        "keywords": {"type": ["string", "null"]},
        "entity_type": {
            "type": ["string", "null"],
            "enum": ["maker", "website_platform", None],
        },
        "category": {"type": ["string", "null"]},
        "shipping_scope": {
            "type": ["string", "null"],
            "enum": [
                "international",
                "domestic_only",
                "single_state",
                "domestic",
                None,
            ],
        },
        "origin_country": {"type": ["string", "null"], "pattern": "^[A-Z]{2}$"},
        "price_tier": {
            "type": ["string", "null"],
            "enum": ["budget", "mid", "premium", None],
        },
        "format": {"type": ["string", "null"]},
    },
}

SYSTEM_PROMPT = (
    "Extract search filters for an index of independent makers and specialty shops. "
    "Return JSON matching the schema. Put remaining product or brand search words in "
    "keywords (null if none). Use ISO 3166-1 alpha-2 uppercase codes for origin_country. "
    "Use shipping_scope='international' when the user wants worldwide shipping or does "
    "not care about import costs, and 'domestic' when they want local/domestic sellers."
)


class AppliedFilters(TypedDict):
    q: str | None
    entity_type: str | None
    category: str | None
    shipping_scope: str | None
    origin_country: str | None
    price_tier: str | None
    format: str | None


class ParseOutcome(TypedDict):
    filters: AppliedFilters
    parser: Literal["llm", "rules"]
    note: str | None


# Longest phrases first so multi-word phrases consume before single words.
_SCOPE_PHRASES: tuple[tuple[str, str], ...] = (
    ("don't care about import costs", "international"),
    ("dont care about import costs", "international"),
    ("don't care about import", "international"),
    ("dont care about import", "international"),
    ("ships internationally", "international"),
    ("ship internationally", "international"),
    ("ships worldwide", "international"),
    ("ship worldwide", "international"),
    ("worldwide", "international"),
    ("internationally", "international"),
    ("international", "international"),
    ("overseas", "international"),
    ("abroad", "international"),
    ("global", "international"),
    ("in my country", "domestic"),
    ("ships domestically", "domestic"),
    ("ship domestically", "domestic"),
    ("domestic only", "domestic"),
    ("domestically", "domestic"),
    ("domestic", "domestic"),
    ("locally", "domestic"),
    ("local", "domestic"),
)

_COUNTRY_PHRASES: tuple[tuple[str, str], ...] = (
    ("united states of america", "US"),
    ("united states", "US"),
    ("united kingdom", "GB"),
    ("new zealand", "NZ"),
    ("south korea", "KR"),
    ("the netherlands", "NL"),
    ("netherlands", "NL"),
    ("holland", "NL"),
    ("dutch", "NL"),
    ("india", "IN"),
    ("indian", "IN"),
    ("sweden", "SE"),
    ("swedish", "SE"),
    ("germany", "DE"),
    ("german", "DE"),
    ("france", "FR"),
    ("french", "FR"),
    ("italy", "IT"),
    ("italian", "IT"),
    ("spain", "ES"),
    ("spanish", "ES"),
    ("canada", "CA"),
    ("canadian", "CA"),
    ("australia", "AU"),
    ("australian", "AU"),
    ("aussie", "AU"),
    ("japan", "JP"),
    ("japanese", "JP"),
    ("singapore", "SG"),
    ("singaporean", "SG"),
    ("britain", "GB"),
    ("british", "GB"),
    ("england", "GB"),
    ("english", "GB"),
    ("scotland", "GB"),
    ("scottish", "GB"),
    ("america", "US"),
    ("american", "US"),
    ("usa", "US"),
    ("uk", "GB"),
    ("portugal", "PT"),
    ("portuguese", "PT"),
    ("poland", "PL"),
    ("polish", "PL"),
    ("denmark", "DK"),
    ("danish", "DK"),
    ("norway", "NO"),
    ("norwegian", "NO"),
    ("finland", "FI"),
    ("finnish", "FI"),
    ("ireland", "IE"),
    ("irish", "IE"),
    ("switzerland", "CH"),
    ("swiss", "CH"),
    ("austria", "AT"),
    ("austrian", "AT"),
    ("belgium", "BE"),
    ("belgian", "BE"),
    ("greece", "GR"),
    ("greek", "GR"),
    ("turkey", "TR"),
    ("turkish", "TR"),
    ("korea", "KR"),
    ("korean", "KR"),
    ("taiwan", "TW"),
    ("taiwanese", "TW"),
    ("thailand", "TH"),
    ("thai", "TH"),
    ("vietnam", "VN"),
    ("vietnamese", "VN"),
    ("indonesia", "ID"),
    ("indonesian", "ID"),
    ("mexico", "MX"),
    ("mexican", "MX"),
    ("brazil", "BR"),
    ("brazilian", "BR"),
    ("morocco", "MA"),
    ("moroccan", "MA"),
    ("uae", "AE"),
    ("dubai", "AE"),
)

_PRICE_PHRASES: tuple[tuple[str, str], ...] = (
    ("mid-range", "mid"),
    ("midrange", "mid"),
    ("mid range", "mid"),
    ("moderately priced", "mid"),
    ("moderate", "mid"),
    ("low-cost", "budget"),
    ("low cost", "budget"),
    ("inexpensive", "budget"),
    ("affordable", "budget"),
    ("budget", "budget"),
    ("cheap", "budget"),
    ("high-end", "premium"),
    ("high end", "premium"),
    ("upscale", "premium"),
    ("premium", "premium"),
    ("luxury", "premium"),
)

_STOPWORDS = frozenset(
    {
        "a",
        "about",
        "an",
        "and",
        "are",
        "around",
        "at",
        "buy",
        "by",
        "find",
        "for",
        "from",
        "get",
        "i",
        "in",
        "is",
        "looking",
        "me",
        "my",
        "near",
        "of",
        "on",
        "or",
        "please",
        "ship",
        "shipping",
        "ships",
        "that",
        "the",
        "to",
        "want",
        "who",
        "with",
    }
)


# A demonym that names a kind of product, not where the seller is.
_PRODUCT_COMPOUNDS = (
    "dutch oven",
    "french press",
    "french door",
    "french knot",
    "german silver",
    "italian charm",
    "swedish dishcloth",
    "spanish moss",
    "indian ink",
)
_LOCATION_PREPOSITION = re.compile(
    r"(?:\bin|\bfrom|\bmade in|\bbased in)\s+(?:the\s+)?$", re.I
)
# "us" is also a pronoun, so the US counts only as "US" or after a location word.
_LOCATED_US = re.compile(
    r"(?<!\w)(?:in|from|made in|based in)\s+(?:the\s+)?(?:us|usa)(?!\w)", re.I
)
_BARE_US = re.compile(r"(?<!\w)(?:US|USA)(?!\w)")


def _take_first(
    text: str,
    phrases: tuple[tuple[str, str], ...],
    prefer_after: re.Pattern[str] | None = None,
) -> tuple[str, str | None]:
    """Fill one facet from the phrase that appears first (or after "in"/"from").

    Only phrases meaning the chosen value are removed; a second, different country or
    price word stays in the keywords instead of silently disappearing.
    """
    protected = [
        (m.start(), m.end())
        for compound in _PRODUCT_COMPOUNDS
        for m in re.finditer(rf"(?<!\w){re.escape(compound)}(?!\w)", text, re.I)
    ]
    found: list[tuple[bool, int, str]] = []
    for phrase, value in phrases:
        for match in re.finditer(rf"(?<!\w){re.escape(phrase)}(?!\w)", text, re.I):
            if any(start <= match.start() < end for start, end in protected):
                continue
            preferred = bool(
                prefer_after and prefer_after.search(text[: match.start()])
            )
            found.append((not preferred, match.start(), value))
    if not found:
        return text, None
    value = min(found)[2]
    for phrase, phrase_value in phrases:
        if phrase_value == value:
            text = re.sub(
                rf"(?<!\w){re.escape(phrase)}(?!\w)",
                # Same-length blanks keep the protected spans' offsets valid.
                lambda m: (
                    m.group(0)
                    if any(start <= m.start() < end for start, end in protected)
                    else " " * len(m.group(0))
                ),
                text,
                flags=re.I,
            )
    return text, value


def _word_candidates(word: str) -> tuple[str, ...]:
    """The word, its snake_case form, and singular/plural variants, in that order.

    Stored facets are snake_case and often plural (decants, ceramics, made_to_order)
    while people and models write "decant", "ceramic" or "made to order".
    """
    low = re.sub(r"[\s-]+", "_", word.strip().lower())
    candidates = [low]
    if len(low) > 3 and low.endswith("ies"):
        candidates.append(low[:-3] + "y")
    if len(low) > 3 and low.endswith("s") and not low.endswith("ss"):
        candidates.append(low[:-1])
    if len(low) > 4 and low.endswith("es"):
        candidates.append(low[:-2])
    if len(low) > 2 and not low.endswith("s"):
        if low.endswith("y") and low[-2:-1] not in "aeiou":
            candidates.append(low[:-1] + "ies")
        candidates.extend([low + "s", low + "es"])
    return tuple(dict.fromkeys(candidates))


def _match_known_facet(value: str, known: dict[str, str]) -> str | None:
    for cand in _word_candidates(value):
        if cand in known:
            return known[cand]
    return None


def _append_words_to_q(q: str | None, extra: str) -> str | None:
    existing = re.findall(r"\w+", q) if q else []
    seen = {w.lower() for w in existing}
    for word in re.findall(r"\w+", extra):
        if word.lower() not in seen:
            existing.append(word)
            seen.add(word.lower())
    return " ".join(existing) or None


def _normalize_llm_facets(
    filters: AppliedFilters, conn: sqlite3.Connection | None
) -> AppliedFilters:
    if conn is None:
        return filters

    known_categories, known_formats = repository.known_facet_values(conn)
    q = filters["q"]

    category = filters["category"]
    if category is not None:
        matched_cat = _match_known_facet(category, known_categories)
        if matched_cat is not None:
            category = matched_cat
        else:
            q = _append_words_to_q(q, category)
            category = None

    format_val = filters["format"]
    if format_val is not None:
        matched_fmt = _match_known_facet(format_val, known_formats)
        if matched_fmt is not None:
            format_val = matched_fmt
        else:
            q = _append_words_to_q(q, format_val)
            format_val = None

    return {
        **filters,
        "q": q,
        "category": category,
        "format": format_val,
    }


def parse_with_rules(
    query: str, conn: sqlite3.Connection | None = None
) -> AppliedFilters:
    text = query.strip()
    shipping_scope: str | None = None
    origin_country: str | None = None
    price_tier: str | None = None

    text, shipping_scope = _take_first(text, _SCOPE_PHRASES)
    located_us = _LOCATED_US.search(text)
    if located_us:
        # A stated location beats a demonym ("french perfume in the US").
        origin_country = "US"
        text = text[: located_us.start()] + " " + text[located_us.end() :]
    else:
        text, origin_country = _take_first(
            text, _COUNTRY_PHRASES, prefer_after=_LOCATION_PREPOSITION
        )
        if origin_country is None and _BARE_US.search(text):
            origin_country = "US"
            text = _BARE_US.sub(" ", text)

    text, price_tier = _take_first(text, _PRICE_PHRASES)

    tokens = [t for t in re.findall(r"\w+", text) if t.lower() not in _STOPWORDS]

    category: str | None = None
    format_val: str | None = None
    if conn is not None and tokens:
        known_categories, known_formats = repository.known_facet_values(conn)
        remaining: list[str] = []
        for token in tokens:
            matched_facet = False
            if category is None and known_categories:
                matched_cat = _match_known_facet(token, known_categories)
                if matched_cat is not None:
                    category = matched_cat
                    matched_facet = True
            if not matched_facet and format_val is None and known_formats:
                matched_fmt = _match_known_facet(token, known_formats)
                if matched_fmt is not None:
                    format_val = matched_fmt
                    matched_facet = True
            if not matched_facet:
                remaining.append(token)
        tokens = remaining

    q = " ".join(tokens) or None

    return {
        "q": q,
        "entity_type": None,
        "category": category,
        "shipping_scope": shipping_scope,
        "origin_country": origin_country,
        "price_tier": price_tier,
        "format": format_val,
    }


def _clean_str(value: object, *, lower: bool = False) -> str | None:
    if not isinstance(value, str):
        return None
    stripped = value.strip()
    if not stripped:
        return None
    return stripped.lower() if lower else stripped


def _validate_llm_payload(raw: object) -> AppliedFilters | None:
    if not isinstance(raw, dict):
        return None

    entity_type = raw.get("entity_type")
    shipping_scope = raw.get("shipping_scope")
    origin_country = raw.get("origin_country")
    price_tier = raw.get("price_tier")

    return {
        "q": _clean_str(raw.get("keywords")),
        "entity_type": entity_type if entity_type in ENTITY_TYPES else None,
        "category": _clean_str(raw.get("category"), lower=True),
        "shipping_scope": (
            shipping_scope if shipping_scope in SHIPPING_SCOPES else None
        ),
        "origin_country": (
            origin_country
            if isinstance(origin_country, str) and COUNTRY_RE.match(origin_country)
            else None
        ),
        "price_tier": price_tier if price_tier in PRICE_TIERS else None,
        "format": _clean_str(raw.get("format"), lower=True),
    }


def _call_llm(
    query: str,
    *,
    base_url: str,
    model: str,
    api_key: str | None,
    timeout: float,
    transport: httpx.BaseTransport | None = None,
) -> tuple[AppliedFilters | None, str | None]:
    headers = {"Content-Type": "application/json"}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"

    body = {
        "model": model,
        "temperature": 0,
        "messages": [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": query},
        ],
        "response_format": {
            "type": "json_schema",
            "json_schema": {
                "name": "nl_search_filters",
                "strict": True,
                "schema": NL_SEARCH_SCHEMA,
            },
        },
    }

    try:
        with httpx.Client(timeout=timeout, transport=transport) as client:
            response = client.post(
                f"{base_url.rstrip('/')}/chat/completions",
                headers=headers,
                json=body,
            )
            response.raise_for_status()
            payload = response.json()
            content = payload["choices"][0]["message"]["content"]
            if isinstance(content, str):
                parsed_json = json.loads(content)
            else:
                parsed_json = content
    except httpx.TimeoutException:
        return None, "LLM unreachable: timed out"
    except httpx.HTTPStatusError as exc:
        return None, f"LLM unreachable: HTTP {exc.response.status_code}"
    except httpx.HTTPError:
        return None, "LLM unreachable: connection error"
    except (json.JSONDecodeError, KeyError, IndexError, TypeError, ValueError):
        return None, "LLM unreachable: invalid JSON"

    validated = _validate_llm_payload(parsed_json)
    if validated is None:
        return None, "LLM unreachable: invalid JSON"
    return validated, None


def parse_nl_query(
    query: str,
    *,
    base_url: str,
    model: str | None,
    api_key: str | None,
    timeout: float,
    transport: httpx.BaseTransport | None = None,
    conn: sqlite3.Connection | None = None,
) -> ParseOutcome:
    if not model:
        return {
            "filters": parse_with_rules(query, conn),
            "parser": "rules",
            "note": "No LLM configured",
        }

    llm_filters, failure_note = _call_llm(
        query,
        base_url=base_url,
        model=model,
        api_key=api_key,
        timeout=timeout,
        transport=transport,
    )
    if llm_filters is not None:
        normalized = _normalize_llm_facets(llm_filters, conn)
        if any(value is not None for value in normalized.values()):
            return {
                "filters": normalized,
                "parser": "llm",
                "note": None,
            }
        failure_note = "LLM returned no filters"

    return {
        "filters": parse_with_rules(query, conn),
        "parser": "rules",
        "note": failure_note or "LLM unreachable",
    }


_RELAX_ORDER: tuple[
    Literal[
        "format",
        "category",
        "price_tier",
        "entity_type",
        "shipping_scope",
        "origin_country",
    ],
    ...,
] = (
    "format",
    "category",
    "price_tier",
    "entity_type",
    "shipping_scope",
    "origin_country",
)

_FILTER_KEYS = _RELAX_ORDER


def to_entity_filters(
    applied: AppliedFilters, *, limit: int, offset: int
) -> repository.EntityFilters:
    return repository.EntityFilters(
        q=applied["q"],
        entity_type=applied["entity_type"],
        category=applied["category"],
        shipping_scope=applied["shipping_scope"],
        origin_country=applied["origin_country"],
        price_tier=applied["price_tier"],
        format=applied["format"],
        limit=limit,
        offset=offset,
    )


def _has_active_filters(applied: AppliedFilters) -> bool:
    return any(applied[k] is not None for k in _FILTER_KEYS)


def _append_note(existing: str | None, extra: str) -> str:
    clean_extra = extra.strip().rstrip(".")
    if not existing or not existing.strip():
        return clean_extra
    clean_existing = existing.strip().rstrip(".")
    return f"{clean_existing}. {clean_extra}"


def _prune_q_words(
    conn: sqlite3.Connection, applied: AppliedFilters
) -> tuple[str | None, list[str]]:
    """Keep only q words that individually match at least one row under current filters."""
    q = applied["q"]
    if not q:
        return None, []
    words = re.findall(r"\w+", q)
    if not words:
        return None, []

    kept: list[str] = []
    dropped: list[str] = []
    for word in words:
        probe = to_entity_filters({**applied, "q": word}, limit=1, offset=0)
        if repository.search_entities(conn, probe):
            kept.append(word)
        else:
            dropped.append(word)

    if not dropped:
        return q, []
    # Never drop every word if no other filter remains; that would return the whole index.
    if not kept and not _has_active_filters(applied):
        return q, []
    return (" ".join(kept) or None), dropped


def search_with_retries(
    conn: sqlite3.Connection,
    *,
    parsed: AppliedFilters,
    explicit: dict[str, str | None],
    initial_note: str | None,
    limit: int,
    offset: int,
) -> tuple[list[repository.EntityRecord], AppliedFilters, str | None]:
    applied: AppliedFilters = {
        "q": parsed["q"],
        "entity_type": explicit.get("entity_type") or parsed["entity_type"],
        "category": explicit.get("category") or parsed["category"],
        "shipping_scope": explicit.get("shipping_scope") or parsed["shipping_scope"],
        "origin_country": explicit.get("origin_country") or parsed["origin_country"],
        "price_tier": explicit.get("price_tier") or parsed["price_tier"],
        "format": explicit.get("format") or parsed["format"],
    }
    note = initial_note

    def page(filters: AppliedFilters) -> list[repository.EntityRecord] | None:
        """The requested page for these filters, or None when they match nothing at all.

        A later page past the last match is an empty page, not a reason to relax the
        query further; otherwise page 2 of one search would be page 1 of another.
        """
        found = repository.search_entities(
            conn, to_entity_filters(filters, limit=limit, offset=offset)
        )
        if found:
            return found
        if offset > 0 and repository.search_entities(
            conn, to_entity_filters(filters, limit=1, offset=0)
        ):
            return []
        return None

    results = page(applied)
    if results is not None:
        return results, applied, note

    # Retry 1: keep parsed + explicit filters, dropping q words that match nothing on their own.
    pruned_q, dropped = _prune_q_words(conn, applied)
    if dropped and pruned_q != applied["q"]:
        pruned_applied: AppliedFilters = {**applied, "q": pruned_q}
        pruned_results = page(pruned_applied)
        if pruned_results is not None:
            note = _append_note(note, f"Dropped unmatched words: {', '.join(dropped)}")
            return pruned_results, pruned_applied, note

    # Retry 2: relax one parser-only filter at a time in priority order before dropping all filters.
    for key in _RELAX_ORDER:
        if applied[key] is None or explicit.get(key) is not None:
            continue
        relaxed: AppliedFilters = {
            "q": applied["q"],
            "entity_type": None if key == "entity_type" else applied["entity_type"],
            "category": None if key == "category" else applied["category"],
            "shipping_scope": (
                None if key == "shipping_scope" else applied["shipping_scope"]
            ),
            "origin_country": (
                None if key == "origin_country" else applied["origin_country"]
            ),
            "price_tier": None if key == "price_tier" else applied["price_tier"],
            "format": None if key == "format" else applied["format"],
        }
        relaxed_results = page(relaxed)
        if relaxed_results is not None:
            note = _append_note(note, f"No exact matches; relaxed {key} filter")
            return relaxed_results, relaxed, note

        rel_pruned_q, rel_dropped = _prune_q_words(conn, relaxed)
        if rel_dropped and rel_pruned_q != relaxed["q"]:
            rel_pruned_applied: AppliedFilters = {**relaxed, "q": rel_pruned_q}
            rel_pruned_results = page(rel_pruned_applied)
            if rel_pruned_results is not None:
                note = _append_note(note, f"No exact matches; relaxed {key} filter")
                note = _append_note(
                    note, f"Dropped unmatched words: {', '.join(rel_dropped)}"
                )
                return rel_pruned_results, rel_pruned_applied, note

    # Retry 3: drop parser-only filters, keeping q + explicit filters (with word pruning).
    has_parser_only_filters = any(
        parsed[k] is not None and explicit.get(k) is None for k in _FILTER_KEYS
    )
    has_explicit_filters = any(explicit.get(k) is not None for k in _FILTER_KEYS)
    if not has_parser_only_filters or (
        applied["q"] is None and not has_explicit_filters
    ):
        return [], applied, note

    fallback: AppliedFilters = {
        "q": applied["q"],
        "entity_type": explicit.get("entity_type"),
        "category": explicit.get("category"),
        "shipping_scope": explicit.get("shipping_scope"),
        "origin_country": explicit.get("origin_country"),
        "price_tier": explicit.get("price_tier"),
        "format": explicit.get("format"),
    }
    note = _append_note(
        note, "No exact matches for parsed filters; retried with keywords only"
    )
    fallback_results = page(fallback)
    if fallback_results is not None:
        return fallback_results, fallback, note

    fb_pruned_q, fb_dropped = _prune_q_words(conn, fallback)
    if fb_dropped and fb_pruned_q != fallback["q"]:
        fb_pruned_applied: AppliedFilters = {**fallback, "q": fb_pruned_q}
        fb_pruned_results = page(fb_pruned_applied)
        if fb_pruned_results is not None:
            note = _append_note(
                note, f"Dropped unmatched words: {', '.join(fb_dropped)}"
            )
            return fb_pruned_results, fb_pruned_applied, note

    return [], fallback, note
