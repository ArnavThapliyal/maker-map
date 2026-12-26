# Roadmap

Development happens in six stages (0–5). Each stage ends with something you can run and check.

| Stage | Scope | Exit criteria |
|---|---|---|
| 0 | README, licence, roadmap, architecture, references, data policy, entity schema, feature plans, skeleton folders | Docs complete; the schema validates the example records |
| 1 | Core data and local API: SQLite storage with FTS5, schema validation on ingest, CRUD for makers and platforms, Quick-Add queue and flag endpoints | The three example records load cleanly; the API serves filtered lists and accepts flag writes |
| 2 | Dashboard and views in `web/`: search and discovery dashboard, Websites view (International vs single-country / single-state), entity detail drawer, Quick-Add inbox, flag queue, secondary MapLibre view | The local flow works end to end without editing the database by hand; flagging updates a record's status |
| 3 | Collector and enrichment in `worker/`: Dockerised worker with SearXNG, Crawl4AI/Playwright and BYO LLM extraction; de-duplication and confidence scoring; optional Instagram "Saved" export import | Pasting a handle or URL creates a draft record for review, with source URLs and `retrieved_at` |
| 4 | BYO-LLM ranking and duty estimator: natural-language query to filters and ranking (local LM Studio or an API key); clearly labelled rough duty, VAT and courier estimate | NL queries (e.g. India decants vs international woodcraft) rank the expected entities first; the duty view shows each step with its assumptions and data dates |
| 5 | Polish, verification and demo: Compose health checks, schema and API smoke tests, link and flag clean-up pass, short dashboard walkthrough video | A fresh clone boots from the docs, passes validation and matches the demo video |

## Status

- Stage 0: done.
- Stage 1: done. The API is in `api/`; see [api/README.md](../api/README.md).
- Stage 2/3 contract: done. CORS for the dashboard, the worker job API and draft review are in the API; see [architecture.md](architecture.md#job-lifecycle).
- Stage 2: done. The dashboard is in `web/`; see [web/README.md](../web/README.md).
- Stage 3: done. The collector is in `worker/`; `docker compose up --build` runs it with the API, dashboard and SearXNG. Quick-Add to draft to approval, and flag to re-verify to approve or reject, were run end to end in Compose, and `api/tests/integration/` covers the same loop over HTTP. The Instagram "Saved" export import landed in Stage 4.
- Stage 4: done. Natural-language search (`POST /search/nl`) parses queries with your LLM or a rule-based fallback; the duty estimator (`POST /duty/estimate`, data in `data/duty/`) sits in the entity drawer; recently viewed records show on the dashboard; an Instagram "Saved" export uploaded on the Quick-Add page becomes Quick-Add items. See features [01](features/01-dashboard-and-search.md), [03](features/03-quick-add-and-collector.md) and [06](features/06-duty-estimator.md).
