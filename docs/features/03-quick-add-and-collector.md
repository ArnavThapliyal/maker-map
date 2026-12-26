# 03 Quick-Add and collector

Stage: queue API in 1, inbox UI in 2, collector in 3, Instagram export import in 4.

## Goal

Build the index without manual data entry. You paste a handle or URL, and the worker produces a complete, sourced record.

## User stories

- I paste `veter.atelier` (an Instagram handle) and get a record with the seller's website, other socials, bio, offerings and shipping scope.
- I paste `scentira.in` and get a store record with its sizes, formats and shipping scope.
- I see the progress and outcome of each pasted item in an inbox.

## Behaviour

Quick-Add inbox:
- Accepts one item per line: a bare handle, `@handle`, an Instagram or other social URL, or a website/domain.
- Each item becomes a `quick_add` job. The inbox shows its status (queued, running, done, failed) and links to the resulting record.
- The worker's result becomes a pending draft. The inbox shows it next to the current record, if one matches (same id, handle or website host), and you approve or reject it. Approving a matched draft replaces that record instead of creating a duplicate. See [Drafts](../architecture.md#drafts).

Collector pipeline (worker):
1. **Normalise input**: work out the platform and username, or the domain.
2. **Search**: query SearXNG for the handle or domain (for example `"veter.atelier"`, `"veter.atelier" instagram`, `site:<domain>`).
3. **Resolve links**: fetch candidate pages: the seller's website, link-in-bio pages (Linktree and similar), and shop pages on other platforms. Collect the social links and the website link found on each.
4. **Fetch site content**: home, about, shipping/FAQ and contact pages using Crawl4AI (Playwright for pages that need JavaScript). Extract the main text with trafilatura, and schema.org JSON-LD (Organization, Offer, shipping details) with extruct.
5. **LLM extraction**: send the fetched text to the LLM with a JSON-schema response format that matches the entity schema. The prompt tells it to leave a field empty when the text does not support it.
6. **Cross-link and score**: set `link_confidence`: high when the handle's link-in-bio points to the site *and* the site links back to the handle, medium for a one-way link, low when the match comes only from search results.
7. **Geocode**: send the city and country to Nominatim (at most 1 request/second, cached), storing only city-level coordinates.
8. **Submit a draft**: send the record to `POST /jobs/{id}/complete`. The API validates it against `data/schema/entity.schema.json` and stores it as a pending draft; nothing is published until you approve it.

Politeness: obey each site's robots rules, rate-limit each domain, use a generic user agent, set timeouts, and retry with backoff.

Running it: `docker compose up --build` starts the worker with SearXNG and the API (see [architecture.md](../architecture.md#compose-services)). In a Compose run, pasting a test site built from `worker/tests/fixtures/site` produced a pending draft within about seven seconds, with `link_confidence` 0.6 (the site links to its Instagram handle; no link-in-bio page links back), and the same record is the fixture in `api/tests/integration/fixtures/worker_draft.json`.

## Re-checking the input guess

The API's Quick-Add guess (`handle`, `social_url` or `website`, from `api/src/maker_map_api/quick_add.py`) is only a starting point. The worker confirms or corrects it and reports `result.resolved_kind`:
- `handle`: search for the handle on the open web. If the raw text has the form `name.word` and that domain answers DNS and HTTP 200, treat it as a website instead.
- `website`: fetch the site, follow its link-in-bio and social links, and record which handles it links to.
- `social_url`: the platform and username come from the URL; confirm them with a search hit or a link from the seller's site.
- `unresolved`: nothing on the open web confirms the input. The job completes with notes and no draft, or with a low-confidence draft that keeps only the handle.

Every page that resolves something adds an `evidence` entry `{url, method, retrieved_at}`; the draft's `sources[]` come from these. `link_confidence` follows step 6: 0.9 for a two-way link, 0.6 for a one-way link, 0.3 when the match comes only from search results.

## Instagram constraints

Instagram blocks most logged-out access, and its terms forbid automated collection. Headless scraping of profiles breaks often and risks account and IP bans. So the collector:
- does **not** log in to Instagram or fetch instagram.com profile pages;
- resolves handles through the open web: search engine results, link-in-bio pages, and the seller's own site linking to the handle;
- imports your own Instagram "Saved" list from Meta's *Download your information* export (JSON or HTML). The owner of each saved post, and each saved profile link, becomes a Quick-Add item; post and reel links themselves are never queued. Upload the file on the Quick-Add page; the worker's `ig_export_import` job reports how many handles it queued and what it skipped (see [worker/README.md](../../worker/README.md#what-a-job-does)).

When nothing links to a handle on the open web, the record keeps the handle with low `link_confidence`, and the inbox says what could not be resolved.

## Data used / produced

All entity fields; `sources[].method` is `quick_add`, `web_search` or `site_crawl`. Handles from an Instagram export go through Quick-Add like pasted ones, so their sources use the same methods.

## API

Implemented (Stage 1):
- `POST /quick-add` with `{items: string[]}` returns the queued jobs. Their payloads say whether each line was read as a handle, a social URL or a website.
- `GET /jobs?kind=quick_add`

Implemented for the worker: `POST /jobs/claim`, `POST /jobs/{id}/heartbeat`, `POST /jobs/{id}/complete`, `POST /jobs/{id}/fail`, and draft review at `/drafts`. Shapes are in [architecture.md](../architecture.md#api-endpoints).

Instagram export (Stage 4):
- `POST /imports/instagram-saved` with `{filename, content}` (a `.json` or `.html` file, up to 5 MB) returns 201 with the queued `ig_export_import` job.
- That response and `GET /jobs?kind=ig_export_import` show the payload shortened to `{filename, size}`; the file itself is only sent to the worker that claims the job.

## References

SearXNG, Crawl4AI, Playwright, trafilatura, extruct, Nominatim, pycountry, jsonschema, LM Studio / OpenAI-compatible APIs. See [../references.md](../references.md).

## Out of scope

Crawling product catalogues, logging in to any platform, bulk discovery crawls without user-provided seeds (possible later as "find similar sellers").

## Open questions

- Which SearXNG engines give the best results for handles? This needs testing.
- What maximum number of pages per seller keeps LLM costs and local inference time reasonable?
