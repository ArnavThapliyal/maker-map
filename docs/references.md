# Open-source references

Each feature builds on the projects below. Check each project's own licence before you vendor or redistribute it.

| Area | Project | Licence | Used for |
|---|---|---|---|
| API | [FastAPI](https://github.com/fastapi/fastapi) | MIT | HTTP API |
| API | [Uvicorn](https://github.com/encode/uvicorn) | BSD-3-Clause | ASGI server |
| DB / search | [SQLite FTS5](https://www.sqlite.org/fts5.html) | Public domain | Full-text search with bm25 ranking |
| DB / search | [sqlite-vec](https://github.com/asg017/sqlite-vec) | MIT / Apache-2.0 | Vector search, later if needed |
| Frontend | [React](https://github.com/facebook/react) | MIT | UI |
| Frontend | [Vite](https://github.com/vitejs/vite) | MIT | Dev server and build |
| Frontend | [React Router](https://github.com/remix-run/react-router) | MIT | Client routing |
| Frontend | [TanStack Query](https://github.com/TanStack/query) | MIT | API data fetching and caching |
| Map | [MapLibre GL JS](https://github.com/maplibre/maplibre-gl-js) | BSD-3-Clause | Map view, clustering |
| Map | [OpenFreeMap](https://github.com/hyperknot/openfreemap) | MIT (code); OSM data ODbL | Free vector tiles |
| Web search | [SearXNG](https://github.com/searxng/searxng) | AGPL-3.0 | Self-hosted metasearch for the collector |
| Crawling | [Crawl4AI](https://github.com/unclecode/crawl4ai) | Apache-2.0 | Renders pages whose HTML is an empty JavaScript shell; plain pages are fetched with httpx and their text extracted with trafilatura |
| Crawling | [Playwright for Python](https://github.com/microsoft/playwright-python) | Apache-2.0 | JS-rendered pages |
| Extraction | [trafilatura](https://github.com/adbar/trafilatura) | Apache-2.0 | Main-text extraction |
| Extraction | [extruct](https://github.com/scrapinghub/extruct) | BSD-3-Clause | schema.org JSON-LD / microdata (Organization, Offer, shipping) |
| LLM | [OpenAI Chat Completions API](https://platform.openai.com/docs/api-reference/chat) | API spec | Common protocol for every provider |
| LLM | [LM Studio](https://lmstudio.ai/docs) | Free app; local server | Local OpenAI-compatible endpoint |
| Geocoding | [Nominatim](https://nominatim.org) | GPL-2.0 (software); OSM data ODbL | City-level geocoding; 1 request/second [usage policy](https://operations.osmfoundation.org/policies/nominatim/) |
| Countries | [pycountry](https://github.com/pycountry/pycountry) | LGPL-2.1 | ISO 3166 country codes |
| Duty data | [datasets/harmonized-system](https://github.com/datasets/harmonized-system) | ODC-PDDL | HS chapters and codes |
| Duty data | [World Bank WITS](https://wits.worldbank.org) | Open data terms | MFN tariff averages by HS chapter |
| Duty data | [WTO Tariff & Trade Data](https://ttd.wto.org) | WTO terms | Cross-check for tariff rates |
| Currency | [Frankfurter](https://github.com/lineofflight/frankfurter) | MIT | ECB exchange rates |
| Validation | [JSON Schema](https://json-schema.org) | Spec | Entity schema |
| Validation | [jsonschema (Python)](https://github.com/python-jsonschema/jsonschema) | MIT | Validation in api and worker |
| Packaging | [Docker Compose](https://github.com/docker/compose) | Apache-2.0 | Local stack |
| Packaging | [uv](https://github.com/astral-sh/uv) | MIT / Apache-2.0 | Python environments |
