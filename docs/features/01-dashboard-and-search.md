# 01 Dashboard and search

Stage: keyword search API in 1, dashboard in 2, natural-language search and recently viewed in 4.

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
- With "Natural language" ticked, the query goes to `POST /search/nl` (`api/src/maker_map_api/nl.py`):
  1. With `LLM_MODEL` set, the API asks the LLM for strict JSON-schema output `{keywords, entity_type, category, shipping_scope, origin_country, price_tier, format}` within `LLM_TIMEOUT` seconds. Invalid fields are dropped. A category or format that no entity uses goes back into the keywords. "Don't care about import costs" maps to `shipping_scope: international`; "cheap" maps to `price_tier: budget`.
  2. Without an LLM, or when the call fails, times out or returns no filters, a rule-based parser runs instead. It maps country names and demonyms to `origin_country` (a country after "in", "from", "made in" or "based in", with or without "the", wins over a bare demonym; "US" counts when written in capitals or after one of those words, so the pronoun "us" stays a keyword; and product names such as "dutch oven" or "french press" stay keywords), price words to `price_tier`, shipping phrases to `shipping_scope`, and the first word that names a category or format already in the index to that filter, singular or plural ("decant" finds `decants`). Each filter takes one value; a second country or price word stays in the keywords. It drops stopwords and keeps the rest as keywords. A note under the search box says why the LLM was skipped.
  3. Filters ticked in the sidebar override the parsed ones. Changing a sidebar filter while "Natural language" is ticked re-runs the natural-language search with it.
  4. SQLite runs FTS5 `MATCH` on the keywords plus `WHERE` filters, ranked with records that have an open or rechecking flag last, then by `bm25()`, then `link_confidence`, then name. Each keyword is quoted, so query text can't act as FTS5 syntax.
  5. When nothing matches, the API retries: first without keywords that match no record under the filters; then relaxing one parsed filter at a time (format, category, price tier, entity type, shipping scope, origin country); then keywords only. The note names what was dropped. Paging stays with the first search that matches anything: a later page (`offset` above 0) past its last match comes back empty instead of relaxing the query further.
- The filters that ran come back as `applied_filters` and show as pills. Removing a pill re-runs the plain `GET /entities` search with the remaining filters, which returns the same list the NL search would.
- If `POST /search/nl` itself fails, the dashboard runs the query as a keyword search and says so.
- Keyword results come 50 at a time; a "Show more" button under a full page asks for 50 more (up to 200, the API maximum). Changing a filter starts again from the first 50. The map loads up to 200 records.
- Opening a record keeps what was typed in the search box. Escape closes the flag dialog first, then the record.
- A "Recently viewed" strip above the results lists the last records opened in the drawer. It is kept in the database, so it survives restarts.

## Data used

Entity fields from [07-entity-data-schema.md](07-entity-data-schema.md). FTS5 indexes `name`, handles' `username`, `bio`, `offering_summary`, `categories`, `formats`. Recently viewed records are rows in `recent_views`, removed with their entity.

## API

- `GET /entities?q=&entity_type=&category=&shipping_scope=&origin_country=&price_tier=&format=&limit=&offset=`: keyword search plus filters, returns a list of records
- `GET /entities/{id}`
- `POST /search/nl` `{query, filters?, limit?, offset?}`: returns `{results, applied_filters, parser, note}`. `parser` is `llm` or `rules`; `applied_filters` always has the keys `q`, `entity_type`, `category`, `shipping_scope`, `origin_country`, `price_tier` and `format`, null when unused.
- `POST /recent` `{entity_id}`: 204, or 404 for an unknown entity. Viewing a record again moves it to the front; the latest 50 are kept.
- `GET /recent?limit=` (1–50, default 10): the most recently viewed records, newest first.

## References

SQLite FTS5 (bm25), FastAPI, React, TanStack Query, the OpenAI-compatible structured output convention. See [../references.md](../references.md).

## Out of scope

Product-level search, prices of individual items, user accounts.

## Open questions

- Does a small local model in LM Studio parse filters reliably, or should a fixed prompt with few-shot examples be the default? With `google/gemma-4-e4b`, "handmade wood furniture, don't care about import costs" parsed to category furniture and international shipping.
- Should we add synonym expansion (e.g. "scent" → "perfume", "fragrance") in FTS or leave it to the LLM?
