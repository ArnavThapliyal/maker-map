# maker-map

A local-first, self-hosted discovery engine for small sellers and makers: solo woodworkers, metalworkers, perfumers, beekeepers, electronics builders, jewellers and small-team shops worldwide.

maker-map indexes the **people and stores**, not their products. A record holds a seller's bio, socials, website, city, shipping scope and a short summary of what they offer (categories, formats, sizes, price tier). You click out to their site to browse and buy.

> Status: **Stage 1**. The local API and database work; the dashboard arrives in Stage 2. See [docs/roadmap.md](docs/roadmap.md).

## What it is for

Finding a seller again, quickly, and finding new ones across borders.

| You type | You should get |
|---|---|
| `cheap perfume india` | A domestic Indian decant store offering 5/10/20/100 ml in decants, retail packs and partials |
| `handmade wood furniture, don't care about import costs` | A Swedish woodworker who ships internationally |
| `that ring maker on IG` | A solo Instagram jeweller, found again by handle |

These are illustrations of the intended behaviour, not shipped data.

## Planned features

- **Dashboard and search**: natural-language search (bring your own LLM) plus filters for category, shipping scope, origin country, price tier and offering formats. See [docs/features/01-dashboard-and-search.md](docs/features/01-dashboard-and-search.md).
- **Websites view**: platforms and stores split into *International* and *Single-country / single-state*. See [02](docs/features/02-websites-view.md).
- **Quick-Add and collector**: paste an Instagram handle or a URL; a background worker searches the open web, resolves linked sites and socials, extracts the record with an LLM and adds it. You don't tag anything by hand. See [03](docs/features/03-quick-add-and-collector.md).
- **Flagging and verification**: flag a wrong link, dead URL or wrong shipping scope from the dashboard; the record goes to a re-verification queue. See [04](docs/features/04-flagging-and-verification.md).
- **Map view**: a secondary view with city-level locations on MapLibre. See [05](docs/features/05-map-view.md).
- **Import-duty estimator**: an optional, rough estimate of duty and tax when ordering from abroad. See [06](docs/features/06-duty-estimator.md).

The record format is described in [docs/features/07-entity-data-schema.md](docs/features/07-entity-data-schema.md) and [data/schema/entity.schema.json](data/schema/entity.schema.json).

## How it runs

There is no hosted version. Clone the repo and run it on your own machine:

- `web`: React + Vite dashboard
- `api`: Python FastAPI over a single SQLite file (FTS5 search)
- `worker`: collector using SearXNG, Crawl4AI/Playwright and your LLM
- `searxng`: self-hosted metasearch

Details are in [docs/architecture.md](docs/architecture.md).

### Quick start

The API runs today; the dashboard comes in Stage 2.

```sh
docker compose up --build api
docker compose exec api uv run --no-sync python -m maker_map_api.load /app/data/schema/examples/maker.json
curl 'http://localhost:8000/entities?q=oak'
```

API docs are at http://localhost:8000/docs. For a local run without Docker, and for tests, see [api/README.md](api/README.md).

### Bring your own LLM

The plan is for any OpenAI-compatible endpoint to work: OpenAI, OpenRouter, or a local model in [LM Studio](https://lmstudio.ai). From inside Docker, LM Studio is reached at `http://host.docker.internal:1234/v1`. You'll configure the endpoint, key and model locally, and your key stays on your machine.

## Demo

A short demo video of the dashboard will be linked here in Stage 5.

## Data and privacy

maker-map stores only public business information, at city level, with a source URL on every record. It does not log in to Instagram or scrape it. The database stays on your machine, and this repo ships no scraped data. See [docs/data-policy.md](docs/data-policy.md).

## Open-source references

Each feature builds on open-source projects, listed with their licences in [docs/references.md](docs/references.md).

## License

[GNU Affero General Public License v3.0](LICENSE).
