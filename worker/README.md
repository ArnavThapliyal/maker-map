# worker

Collector worker. It claims `quick_add`, `reverify` and `ig_export_import` jobs from the API over HTTP, resolves the pasted handle or URL through the open web, and submits a schema-valid draft record for review. It never opens the SQLite file. Design: [docs/features/03-quick-add-and-collector.md](../docs/features/03-quick-add-and-collector.md) and [docs/features/04-flagging-and-verification.md](../docs/features/04-flagging-and-verification.md); job API shapes: [docs/architecture.md](../docs/architecture.md#job-lifecycle).

## What a job does

`quick_add`:
1. Re-checks the Quick-Add guess and reports `result.resolved_kind` (`src/maker_map_worker/resolve.py`). A `name.word` handle whose domain answers DNS and HTTP 200 becomes a website. Bare handles are treated as Instagram usernames.
2. Searches SearXNG for the handle (`"name"` and `"name" platform`). If SearXNG is unreachable, a job that has a website to start from continues and adds a `search unavailable` note; a bare handle is retried instead (see below).
3. Fetches the seller site's home page plus up to four about, shipping, FAQ or contact pages, and the handle's link-in-bio pages (Linktree, Beacons, lnk.bio, bio.link). instagram.com is never fetched (`src/maker_map_worker/fetch.py`).
4. Extracts main text with trafilatura, JSON-LD and microdata with extruct, and social and link-in-bio links from the HTML (`src/maker_map_worker/extract.py`).
5. Builds fields from structured data, meta tags, the ccTLD and shipping wording (`src/maker_map_worker/draft.py`). With `LLM_MODEL` set, an OpenAI-compatible model fills or overrides them through a JSON-schema response format built from the entity schema (`src/maker_map_worker/llm.py`). If the model fails or returns invalid output, the structured-data fields are used and a note says so.
6. Scores `link_confidence`: 0.9 when the handle's link-in-bio points to the site and the site links back, 0.6 for one direction, 0.3 when only search results connect them (`src/maker_map_worker/score.py`).
7. Looks for an existing entity with the same handle, or the same website host and path, through `GET /entities?q=` and reuses its id (`src/maker_map_worker/dedupe.py`).
8. Geocodes the city through Nominatim, at most one request a second, cached, rounded to two decimals; failures are skipped (`src/maker_map_worker/geocode.py`).
9. Validates the draft against `data/schema/entity.schema.json` and sends it with `POST /jobs/{id}/complete`. When name, country, shipping scope or categories cannot be determined, it completes with notes and no draft.

`reverify` fetches the record with `GET /entities/{id}` and runs only the steps for the flag type (`src/maker_map_worker/collector.py`):
- `wrong_link`: re-crawls the site, keeps handles the site or the handle's link-in-bio confirms, drops the rest.
- `dead_url`: re-fetches the website; if it is still dead, searches for the first handle and proposes the site it finds.
- `wrong_scope`: re-extracts `shipping_scope` and `ships_to`.
- `other`: re-runs extraction with the flag note added to the LLM prompt and overlays the result on the current record.

The draft never includes `flags`, keeps the current `sources` and appends new ones. When nothing changes, the job completes without a draft, which reopens the flag.

`ig_export_import` reads an Instagram "Saved" export uploaded from the Quick-Add page (`src/maker_map_worker/ig_import.py`):
- JSON (`saved_saved_media`, `saved_saved_collections`): each item's `title` is the post owner's username; without one, a profile link in `string_map_data.*.href` is used.
- HTML: a profile link gives its username; for a post or reel link, the owner is the first username-shaped text in the entry's header, before the part that holds the link. A label inside the link's own row, such as "Saved on" or "Gespeichert", is not read. Containers that hold only one card, at any depth, are looked through; the row that holds the link counts as the card only when a heading leads it. An entry that has no header and is itself just a label and a link looks the same as a header and a link, so its label is read as the owner (`src/maker_map_worker/ig_import.py`).
- Post, reel and highlight links never become Quick-Add lines (the profile rules in `src/maker_map_worker/extract.py`), names that are not valid usernames are skipped, and duplicates collapse case-insensitively.
- Handles go to `POST /quick-add` as `@username` lines, 100 per request. A batch the API rejects with 422 is retried one line at a time and the rejected lines are skipped. A network or server error stops the import at that batch and the job still completes, so a retry never queues the earlier batches twice.
- The job's `result.notes` read `queued N handles`, `skipped M links that are not profiles`, `skipped K duplicates`, one `rejected @x: <reason>` per rejected line, and `stopped early: ...` when it stopped. A file that cannot be parsed fails the job without retry.

## Job handling

`src/maker_map_worker/loop.py` claims with `kinds: ["quick_add", "reverify", "ig_export_import"]`, renews the lease with a heartbeat every 60 seconds while working, and stops work without reporting when the API answers 404 or 409. A site that does not load, or that robots.txt rules out, does not fail the job: it completes as `unresolved` or without a draft, with a note. The exception is a bare handle while SearXNG is unreachable: search is the only way to resolve it, so the job fails as retryable and is requeued (`src/maker_map_worker/resolve.py`). Failures are reported with `POST /jobs/{id}/fail`:
- retryable: network and HTTP errors while talking to the API during the job;
- not retryable: bad payloads, an unknown job kind or flag type, a deleted entity, a draft the API rejects with 422, and unexpected errors.

When there is no job (204), the loop waits 2 seconds, doubling up to 30. SIGTERM and SIGINT let the current job finish, then exit.

Fetching uses a generic user agent, follows up to five redirects itself so each hop is checked against robots.txt, the instagram.com block and the address check, obeys robots.txt, waits one second between requests to the same host, times out after 15 seconds, and retries transport errors and 5xx twice with backoff. Pages that look rendered by JavaScript are re-fetched with Crawl4AI when the `browser` extra is installed (it is in the Docker image). Only http and https URLs whose host resolves to a public address are fetched, so a pasted or redirected URL cannot reach the API, SearXNG, LM Studio on the host or the local network. The check runs again on the address each connection actually opens, so a domain cannot answer with a public address for the check and a private one for the connection, and IPv6 forms that carry an IPv4 address (mapped, translated, compatible, NAT64, 6to4, Teredo) are judged by that IPv4 address. When a host has several public addresses, each is tried in turn. The browser opens no connections of its own: every request it makes, including each redirect hop, is fetched through the same checked client; WebSockets are refused; pages cannot register service workers; and Chromium runs with a proxy that does not exist and with WebRTC UDP and QUIC off, so anything it would open by itself fails. Responses that are not HTML or plain text, or are larger than 5 MB, are refused (`src/maker_map_worker/fetch.py`). An API error while claiming or reporting is logged and retried on the next poll instead of stopping the worker (`src/maker_map_worker/loop.py`).

## Configuration

| Variable | Default | Meaning |
|---|---|---|
| `MAKER_MAP_API` | `http://localhost:8000` | API base URL |
| `SEARXNG_URL` | `http://searxng:8080` | SearXNG base URL; empty disables search |
| `LLM_BASE_URL` | `http://host.docker.internal:1234/v1` | OpenAI-compatible endpoint (LM Studio by default) |
| `LLM_MODEL` | empty | Model name; empty means no-LLM mode |
| `LLM_API_KEY` | empty | Sent as a bearer token when set |
| `LLM_TIMEOUT` | `120` | Seconds to wait for one extraction call; must be a positive number or the worker exits at start |
| `NOMINATIM_URL` | `https://nominatim.openstreetmap.org` | Geocoder; empty disables geocoding |
| `WORKER_ID` | hostname and process id | Identifies this worker on claimed jobs |
| `MAKER_MAP_SCHEMA` | `data/schema/entity.schema.json` in the repo root | Entity schema used to validate drafts |
| `BROWSER_FALLBACK` | `1` | `0` turns off the Crawl4AI fallback |

## Run

From `worker/`, with the API running:

```sh
uv run python -m maker_map_worker          # loop until stopped
uv run python -m maker_map_worker --once   # process at most one job, then exit
```

Docker image (Playwright base image, Chromium included):

```sh
docker build -t maker-map-worker worker
```

The container needs the repo's `data/` folder mounted read-only at `/app/data` for the schema.

With Docker Compose, from the repo root, `docker compose up --build` runs the worker next to the API and SearXNG with that mount and `MAKER_MAP_API=http://api:8000`. `LLM_BASE_URL`, `LLM_MODEL` and `LLM_API_KEY` come from your shell or a `.env` file; with `LLM_MODEL` empty the worker logs `llm=off (structured data only)` at start. Follow its jobs with `docker compose logs -f worker`.

## SearXNG

`searxng/settings.yml` enables the `json` output format and turns the rate limiter off, for an instance reachable only by the worker. `searxng/limiter.toml` exists only so SearXNG does not warn about a missing file at start. Compose mounts both read-only and passes `SEARXNG_SECRET`, which overrides `server.secret_key`; set it to a random value, for example the output of `openssl rand -hex 32`. When you run SearXNG another way, replace `server.secret_key` in the file instead.

## Test

```sh
uv run pytest -q
uv run ruff check
uv sync --extra browser && uvx pyright --pythonpath .venv/bin/python src
```

Tests use no network: `respx` fakes the API, SearXNG, the LLM and sites, served from the HTML files in `tests/fixtures/`. `tests/test_llm.py` runs a `quick_add` job through the collector against a fake OpenAI-compatible server, checks the JSON-schema request, and covers the fallback after invalid JSON, a 500 and a timeout. Pyright needs the `browser` extra installed to resolve the lazy Crawl4AI import.

## Check your LLM

`scripts/llm_smoke.py` sends a bundled sample page through the extractor and prints the fields the model returned, or the error, exiting non-zero on failure:

```sh
uv run python scripts/llm_smoke.py --model <model id>              # LM Studio at http://localhost:1234/v1
uv run python scripts/llm_smoke.py --base-url <url> --model <id> --api-key <key>
```

`--base-url`, `--model`, `--api-key` and `--timeout` default to `LLM_BASE_URL`, `LLM_MODEL`, `LLM_API_KEY` and `LLM_TIMEOUT`.
