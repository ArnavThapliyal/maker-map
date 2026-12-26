# api

FastAPI service over a single SQLite file: entity CRUD, keyword and natural-language search, recently viewed records, the Quick-Add job queue and Instagram export upload, the worker job API (claim, heartbeat, complete, fail), draft review, flags and the import-duty estimator. Every entity write is validated against `data/schema/entity.schema.json`.

## Run

With Docker, from the repo root:

```sh
docker compose up --build api
```

That starts the API alone; `docker compose up --build` also starts the dashboard, worker and SearXNG. Compose checks `GET /health` and starts `web` and `worker` once the API is healthy.

Locally, from `api/` (needs [uv](https://github.com/astral-sh/uv)):

```sh
uv run uvicorn --factory maker_map_api.main:create_app --port 8000
```

Interactive API docs are served at http://localhost:8000/docs.

## Load records

```sh
uv run python -m maker_map_api.load ../data/schema/examples/*.json
```

Inside the container:

```sh
docker compose exec api uv run --no-sync python -m maker_map_api.load /app/data/schema/examples/maker.json
```

The loader validates each file, upserts the valid ones, prints `N loaded, M failed`, and exits with 1 if any file failed.

## Configuration

| Variable | Default |
|---|---|
| `MAKER_MAP_DB` | `maker-map.db` in the repo's `var/` folder (created on first run) |
| `MAKER_MAP_SCHEMA` | `data/schema/entity.schema.json` in the repo root |
| `MAKER_MAP_DUTY_DIR` | `data/duty/` in the repo root: the duty estimator's snapshots |
| `LLM_BASE_URL` | `http://localhost:1234/v1` (LM Studio); Compose sets `http://host.docker.internal:1234/v1` |
| `LLM_MODEL` | empty: NL search uses the rule-based parser |
| `LLM_API_KEY` | empty; sent as a bearer token when set |
| `LLM_TIMEOUT` | `20` seconds per NL parse; a non-positive or non-numeric value falls back to 20 |

## Test

```sh
uv run pytest
```

`tests/integration/` drives the app as a fake worker over HTTP: Quick-Add to an approved, searchable entity, and the flag re-verify loop through approve, reject and a run that finds nothing new. Its draft fixture is a record the worker produced from `worker/tests/fixtures/site`.

## Layout

- `src/maker_map_api/main.py`: app factory and route mounting
- `src/maker_map_api/routes/`: one module each for entities, flags, the job queue and Instagram upload, drafts, NL search, recently viewed, and duty
- `src/maker_map_api/nl.py`: NL query parsing (LLM or rules) and the zero-result retries
- `src/maker_map_api/duty.py`: loads `data/duty/` and computes estimates
- `src/maker_map_api/repository.py`: all SQL
- `src/maker_map_api/schema.sql`: tables and the FTS5 index
- `src/maker_map_api/db.py`: connections and migrations, including columns added to existing databases
- `src/maker_map_api/quick_add.py`: turns pasted handles and URLs into job payloads
- `src/maker_map_api/load.py`: JSON file loader

Endpoints are listed in [docs/architecture.md](../docs/architecture.md#api-endpoints). The API allows browser requests from the Vite dev server at `http://localhost:5173`.
