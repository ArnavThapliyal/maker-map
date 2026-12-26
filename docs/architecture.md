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

The Docker Compose file is written in Stage 1. Its layout:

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

Jobs live in a `jobs` table: `id, kind, payload, status, attempts, error, created_at, updated_at`.

```
queued → running → done
                 ↘ failed  (retried with backoff up to N attempts, then left failed with error)
```

Job kinds:
- `quick_add`: resolve a pasted handle or URL into an entity (feature 03).
- `reverify`: re-run the collector steps related to a flag (feature 04).
- `link_check`: periodic dead-URL check.
- `ig_export_import`: process an Instagram "Saved" export (Stage 4).

The worker claims a job with a single `UPDATE ... WHERE status='queued' ... RETURNING` statement, so two workers can't take the same job.

## Search path

1. The dashboard sends the raw query and any active filters to `GET /search`.
2. If an LLM is configured, the API asks it for structured output (filters and keywords) against a fixed JSON schema. If no LLM is configured, or the call fails, it uses the raw query as keywords.
3. SQLite runs FTS5 `MATCH` with the filters as `WHERE` clauses, ordered by `bm25()` and boosted by `link_confidence`.
4. The API returns the results along with the filters it used, so the UI can show and edit them.
