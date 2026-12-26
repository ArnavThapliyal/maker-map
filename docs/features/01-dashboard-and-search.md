# 01 Dashboard and search

Stage: keyword search API in 1, dashboard in 2, natural-language search in 4.

## Goal

The dashboard is the main screen. It lets you find a seller again, or find a new one, from a rough description in a few seconds.

## User stories

- I type "cheap perfume india" and get domestic Indian decant stores, with their sizes and formats visible on the card.
- I type "handmade wood furniture, don't care about import costs" and get woodworkers anywhere who ship internationally.
- I remember only "a ring maker on IG" and find the seller through the categories, the handle and a recently viewed list.
- I narrow results with filters without retyping my query.

## Behaviour

- One search box above a facet sidebar: category, shipping scope, origin country, price tier, formats. Results appear as cards.
- A card shows: name, entity type, handles (IG and others), website, city and country, shipping scope badge, a one-line offering summary, formats, size options, price tier, and a "flagged" badge if the record has open flags. Clicking a card opens the full record with bio and sources.
- Natural-language path, when an LLM is configured:
  1. The API sends the query to the LLM, asking for structured output that matches a fixed JSON schema: `{keywords, categories[], origin_country?, shipping_scope?, ships_to?, price_tier?, formats[]}`. "Don't care about import costs" maps to no `ships_to` restriction; "cheap" maps to `price_tier: budget`.
  2. The parsed filters appear as editable chips. Facets the user picks override the LLM's chips.
  3. SQLite runs FTS5 `MATCH` on the keywords plus `WHERE` filters, ranked by `bm25()` and boosted by `link_confidence`.
- Without an LLM, or if the call fails or times out, the raw query runs as FTS5 keywords and a note says that NL parsing was skipped.
- A recently viewed list is kept in the database, so it survives restarts.

## Data used

Entity fields from [07-entity-data-schema.md](07-entity-data-schema.md). FTS5 indexes `name`, handles' `username`, `bio`, `offering_summary`, `categories`, `formats`.

## API

Implemented (Stage 1):
- `GET /entities?q=&entity_type=&category=&shipping_scope=&origin_country=&price_tier=&format=&limit=&offset=`: keyword search plus filters, returns a list of records
- `GET /entities/{id}`

Planned:
- Stage 4: an NL search response that also returns `applied_filters` and `nl_parsed`
- Stage 2: `GET /recent`

## References

SQLite FTS5 (bm25), FastAPI, React, TanStack Query, the OpenAI-compatible structured output convention. See [../references.md](../references.md).

## Out of scope

Product-level search, prices of individual items, user accounts.

## Open questions

- Does a local 7–8B model in LM Studio parse filters reliably, or should a smaller fixed prompt with few-shot examples be the default?
- Should we add synonym expansion (e.g. "scent" → "perfume", "fragrance") in FTS or leave it to the LLM?
