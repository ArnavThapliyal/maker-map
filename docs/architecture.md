# Architecture

maker-map runs entirely on your machine. The only outside calls are to the websites being collected, to the search engines SearXNG queries, to Nominatim for geocoding, and to your LLM endpoint if it is remote.

## Components

| Component | Tech | Responsibility |
|---|---|---|
| `web` | React + Vite, React Router (library mode), TanStack Query, MapLibre GL JS | Dashboard, Websites view, Map view, Quick-Add inbox, flag dialogs, settings |
| `api` | Python FastAPI (uv) | Search and ranking, NL query parsing via the LLM, entity CRUD, flags, enqueueing jobs |
| `worker` | Python, Crawl4AI / Playwright, trafilatura, extruct | Runs collector and re-verification jobs |
| `searxng` | SearXNG | Self-hosted metasearch for the collector, so no search API key is needed |
| Database | SQLite (WAL mode), one file in `var/` | Entities, FTS5 index, flags, jobs |
| LLM | Any OpenAI-compatible endpoint (outside Compose) | Query parsing and field extraction |

## Compose services

`docker-compose.yml` currently defines only `api`. The full layout, with services added in Stages 2–3:

```
web      React/Vite dashboard        host :5173  → api
api      FastAPI                     host :8000  → sqlite volume, LLM endpoint
worker   collector (Playwright img)  no ports    → polls jobs table; calls searxng, LLM, sqlite volume
searxng  SearXNG                     internal :8080 only
volume   ./var  (maker-map.db)       mounted into api and worker
```

`api` and `worker` share the SQLite file. WAL mode lets the API keep reading while the worker writes. The LLM is reached through `host.docker.internal` (LM Studio on the host) or over the internet (hosted APIs).

## Data flow

```mermaid
flowchart LR
    user([User]) --> web
    web -->|REST| api
    api -->|NL query → filters| llm[(LLM endpoint)]
    api <--> db[(SQLite + FTS5)]
    api -->|insert job| db
    worker -->|poll jobs| db
    worker --> searxng[SearXNG]
    worker --> sites[Seller sites, link-in-bio pages]
    worker -->|extract fields| llm
    worker --> nominatim[Nominatim]
    worker -->|upsert entity + sources| db
```

## Job lifecycle

Jobs live in a `jobs` table: `id, kind, payload, status, attempts, error, created_at, updated_at`. In Stage 1 the API only enqueues `quick_add` and `reverify` jobs; nothing processes them until the Stage 3 worker exists.

```
queued → running → done
                 ↘ failed  (retried with backoff up to N attempts, then left failed with error)
```

Job kinds:
- `quick_add`: resolve a pasted handle or URL into an entity (feature 03).
- `reverify`: re-run the collector steps related to a flag (feature 04).
- `link_check`: periodic dead-URL check.
- `ig_export_import`: process an Instagram "Saved" export (Stage 3).

The worker claims a job with a single `UPDATE ... WHERE status='queued' ... RETURNING` statement, so two workers can't take the same job.

## API endpoints

Implemented in `api/src/maker_map_api/routes/`. Validation failures return 422 with `detail: [{path, message}]`.

| Method and path | Behaviour |
|---|---|
| `GET /health` | `{"status": "ok"}` |
| `GET /entities` | Filters: `q`, `entity_type`, `category`, `shipping_scope`, `origin_country`, `price_tier`, `format`, `limit` (1–200, default 50), `offset`. `shipping_scope=domestic` matches `domestic_only` and `single_state`. |
| `GET /entities/{id}` | One record, or 404 |
| `POST /entities` | Validates against the schema; 201, 409 if the id or a handle is already taken |
| `PUT /entities/{id}` | Full replace after validation; 404 if missing, 422 if the body id differs |
| `DELETE /entities/{id}` | 204; removes handles, sources, flags and the search row |
| `POST /quick-add` | `{"items": [...]}`, 1–100 non-blank lines; 201 with one queued `quick_add` job per item. If any line is unusable, the whole batch is rejected (422) and nothing is queued. |
| `GET /jobs` | Filters: `kind`, `status` |
| `POST /entities/{id}/flags` | `{"type", "note"?}`; 201 with the open flag and its queued `reverify` job |
| `GET /flags` | Filter: `status`; each flag includes `entity_id` and `entity_name` |
| `PATCH /flags/{id}` | `{"status"}`: `open`, `rechecking`, `resolved` or `dismissed` |

Quick-Add classifies each line as `handle`, `social_url` or `website` (`api/src/maker_map_api/quick_add.py`). A bare `name.word` counts as a website only when the last part is 2–6 letters, so `scentira.in` is a website and `veter.atelier` is a handle. The collector re-checks this guess.

## Search path

Keyword search, as implemented in Stage 1:
1. `GET /entities?q=...` splits the query into words and quotes each one, so user input can't be read as FTS5 operators. A query with no words is ignored.
2. SQLite runs FTS5 `MATCH` (all words must match; porter stemming, so `decant` finds `decants`) with the filters as `WHERE` clauses. Results are ordered by `bm25()`, then by `link_confidence`, then by name.

Natural-language search (Stage 4) will put an LLM step in front: the API asks the LLM for structured output (filters and keywords) against a fixed JSON schema, falls back to plain keywords if no LLM is configured or the call fails, and returns the filters it used so the UI can show and edit them.
