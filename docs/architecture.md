# Architecture

maker-map runs entirely on your machine. The only outside calls are to the websites being collected, to the search engines SearXNG queries, to Nominatim for geocoding, and to your LLM endpoint if it is remote.

## Components

| Component | Tech | Responsibility |
|---|---|---|
| `web` | React + Vite, React Router (library mode), TanStack Query, MapLibre GL JS | Dashboard, Websites view, Map view, Quick-Add inbox, flag dialogs, settings |
| `api` | Python FastAPI (uv) | Search and ranking, NL query parsing via the LLM, entity CRUD, flags, the job queue and draft review; the only process that opens the database |
| `worker` | Python, Crawl4AI / Playwright, trafilatura, extruct | Claims collector and re-verification jobs from the API and submits draft records |
| `searxng` | SearXNG | Self-hosted metasearch for the collector, so no search API key is needed |
| Database | SQLite (WAL mode), one file in `var/` | Entities, FTS5 index, flags, jobs |
| LLM | Any OpenAI-compatible endpoint (outside Compose) | Query parsing and field extraction |

## Compose services

`docker-compose.yml` defines four services; `docker compose up --build` starts them all:

```
web      React/Vite dev server       host :5173  → api at http://localhost:8000 (called from the browser)
api      FastAPI                     host :8000  → ./var (maker-map.db) read-write, ./data read-only
worker   collector (Playwright img)  no ports    → api at http://api:8000, searxng, LLM; ./data read-only
searxng  SearXNG (pinned tag)        internal :8080 only; worker/searxng/settings.yml read-only
```

- `api` has a health check on `GET /health` (a Python one-liner, as the slim image has no curl); `web` and `worker` start once it is healthy.
- `worker` gets `LLM_BASE_URL`, `LLM_MODEL` and `LLM_API_KEY` from the shell or a `.env` file, maps `host.docker.internal` to the host gateway so LM Studio on the host is reachable on Linux too, and has 60 seconds to finish its current job on `docker compose stop`.
- `searxng` takes its secret key from `SEARXNG_SECRET`, which overrides `server.secret_key` in the mounted settings file.

Only `api` opens the SQLite file; the worker reads and writes through the HTTP endpoints below, so there is one writer and one place that validates records. The LLM is reached through `host.docker.internal` (LM Studio on the host) or over the internet (hosted APIs).

## Data flow

```mermaid
flowchart LR
    user([User]) --> web
    web -->|REST| api
    api -->|NL query → filters| llm[(LLM endpoint)]
    api <--> db[(SQLite + FTS5)]
    api -->|insert job| db
    worker -->|claim job, submit draft| api
    worker --> searxng[SearXNG]
    worker --> sites[Seller sites, link-in-bio pages]
    worker -->|extract fields| llm
    worker --> nominatim[Nominatim]
    web -->|approve draft| api
```

## Job lifecycle

Jobs live in the `jobs` table: `id, kind, payload, status, attempts, error, result, claimed_by, lease_expires_at, created_at, updated_at`. The API enqueues `quick_add` and `reverify` jobs; a worker claims them over HTTP (`api/src/maker_map_api/routes/queue.py`).

```
queued → running → done      (result stored; a draft is created if the worker sent one)
           │   ↘ queued      (retryable failure, fewer than 3 attempts)
           ↘ failed          (non-retryable failure, 3rd attempt, or lease expired on the 3rd attempt)
```

- `POST /jobs/claim` takes the oldest job that is `queued`, or `running` with an expired lease, in one `UPDATE … RETURNING`, so two workers can't take the same job. Each claim adds 1 to `attempts` and sets a 10-minute lease.
- The worker renews the lease with `POST /jobs/{id}/heartbeat` while it works. A worker that stops renewing loses the job to the next claim.
- Heartbeat, complete and fail answer 409 unless the job is `running` under the caller's `worker_id`.

Job kinds:
- `quick_add`: resolve a pasted handle or URL into a draft entity (feature 03).
- `reverify`: re-run the collector steps related to a flag (feature 04).
- `link_check`: periodic dead-URL check (planned).
- `ig_export_import`: process an Instagram "Saved" export (planned).

## Drafts

Collector output never goes straight into `entities`. `POST /jobs/{id}/complete` validates `result.draft` against the entity schema and stores it in `drafts` with status `pending`. The draft's `target_entity_id` is the entity it would replace:
1. the `entity_id` of a `reverify` job;
2. otherwise an entity with the same id, the same handle (platform and username), or the same website host (ignoring `www.`);
3. otherwise none, and approving creates a new entity.

Approving writes the record in one transaction (under the target's id when there is one), keeps the entity's existing flags, and resolves the linked flag. Rejecting leaves the entity unchanged and reopens the linked flag. Search and `GET /entities` never show pending drafts.

## API endpoints

Implemented in `api/src/maker_map_api/routes/`. Validation failures return 422 with `detail: [{path, message}]`. CORS allows the Vite dev server origins `http://localhost:5173` and `http://127.0.0.1:5173` (`api/src/maker_map_api/config.py`).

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
| `POST /jobs/claim` | `{"worker_id", "kinds"?}`; 200 with the job, now `running`, or 204 when nothing is claimable. Claiming a `reverify` job moves its flag to `rechecking`. |
| `POST /jobs/{id}/heartbeat` | `{"worker_id"}`; renews the lease. 404 if missing, 409 if not owned. |
| `POST /jobs/{id}/complete` | `{"worker_id", "result": {"resolved_kind"?, "evidence": [{url, method, retrieved_at}], "notes": [], "draft"?}}`; 200 with `{job, draft}`. An invalid draft is 422 with paths under `$.result.draft` and the job stays running. A `reverify` job completed without a draft reopens its flag. |
| `POST /jobs/{id}/fail` | `{"worker_id", "error", "retryable"}`; requeues if retryable and under 3 attempts, otherwise `failed` and the linked flag reopens. |
| `GET /drafts` | Filter: `status` (`pending`, `approved`, `rejected`) |
| `GET /drafts/{id}` | `{draft, current}`, where `current` is the target entity, for a diff |
| `POST /drafts/{id}/approve` | 200 with the published entity; 409 on a handle or id conflict, a deleted target, or a draft already reviewed |
| `POST /drafts/{id}/reject` | `{"note"?}`; 200 with the rejected draft; 409 if already reviewed |

Quick-Add classifies each line as `handle`, `social_url` or `website` (`api/src/maker_map_api/quick_add.py`). A bare `name.word` counts as a website only when the last part is 2–6 letters, so `scentira.in` is a website and `veter.atelier` is a handle. Social links are read as the seller's profile, including `etsy.com/shop/<name>` and `instagram.com/stories/<name>`; links to a post, reel, listing or video are rejected with a hint to paste the profile link or @handle instead, because they don't name the seller. The collector re-checks this guess and reports what it found in `result.resolved_kind` (see feature 03).

## Search path

Keyword search, as implemented in Stage 1:
1. `GET /entities?q=...` splits the query into words and quotes each one, so user input can't be read as FTS5 operators. A query with no words is ignored.
2. SQLite runs FTS5 `MATCH` (all words must match; porter stemming, so `decant` finds `decants`) with the filters as `WHERE` clauses. Results are ordered by `bm25()`, then by `link_confidence`, then by name.

Natural-language search (Stage 4) will put an LLM step in front: the API asks the LLM for structured output (filters and keywords) against a fixed JSON schema, falls back to plain keywords if no LLM is configured or the call fails, and returns the filters it used so the UI can show and edit them.
