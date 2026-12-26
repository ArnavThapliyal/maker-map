# Roadmap

Development happens in five stages. Each stage ends with something you can run and check.

| Stage | Scope | Exit criteria |
|---|---|---|
| 0 | README, licence, roadmap, architecture, references, data policy, entity schema, feature plans, skeleton folders | Docs complete; the schema validates the example records |
| 1 | Docker Compose stack, SQLite schema with FTS5, FastAPI CRUD and keyword search, dashboard with filters (category, shipping scope, origin country, price tier, formats), entity detail card | `docker compose up`, then a search returns results from fixture records |
| 2 | Quick-Add inbox and collector worker: paste an IG handle or URL → web search → resolve linked site and socials → LLM extraction → record with sources and `link_confidence` | Pasting a handle or URL produces a sourced record with no manual tagging |
| 3 | Natural-language search (BYO LLM turns the query into filters plus search terms, then results are ranked), Websites view (International vs single-country/state), in-app flagging and re-verification queue | The example queries in the README return the expected entities; a flag triggers a re-check job |
| 4 | Map view (MapLibre, city level), optional import-duty estimator, Instagram "Saved" export import, demo video in README; vector search if FTS5 falls short | Map and estimator work end to end; video linked from the README |

## Stage 0 checklist

- [x] README and AGPL-3.0 licence
- [x] Architecture and Compose service layout
- [x] Open-source references per feature
- [x] Data policy
- [x] Entity schema with examples
- [x] Feature plans 01–07
- [x] Skeleton folders `api/`, `web/`, `worker/`, `var/`
