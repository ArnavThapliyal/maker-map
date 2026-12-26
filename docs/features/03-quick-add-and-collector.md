# 03 Quick-Add and collector

Stage: queue API in 1, inbox UI in 2, collector and Instagram export import in 3.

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
- If a matching entity already exists (same website domain or handle), the job updates that record instead of creating a duplicate.

Collector pipeline (worker):
1. **Normalise input**: work out the platform and username, or the domain.
2. **Search**: query SearXNG for the handle or domain (for example `"veter.atelier"`, `"veter.atelier" instagram`, `site:<domain>`).
3. **Resolve links**: fetch candidate pages: the seller's website, link-in-bio pages (Linktree and similar), and shop pages on other platforms. Collect the social links and the website link found on each.
4. **Fetch site content**: home, about, shipping/FAQ and contact pages using Crawl4AI (Playwright for pages that need JavaScript). Extract the main text with trafilatura, and schema.org JSON-LD (Organization, Offer, shipping details) with extruct.
5. **LLM extraction**: send the fetched text to the LLM with a JSON-schema response format that matches the entity schema. The prompt tells it to leave a field empty when the text does not support it.
6. **Cross-link and score**: set `link_confidence`: high when the handle's link-in-bio points to the site *and* the site links back to the handle, medium for a one-way link, low when the match comes only from search results.
7. **Geocode**: send the city and country to Nominatim (at most 1 request/second, cached), storing only city-level coordinates.
8. **Validate and upsert**: validate against `data/schema/entity.schema.json`; write the entity and its `sources[]`, and update FTS5.

Politeness: obey each site's robots rules, rate-limit each domain, use a generic user agent, set timeouts, and retry with backoff.

## Instagram constraints

Instagram blocks most logged-out access, and its terms forbid automated collection. Headless scraping of profiles breaks often and risks account and IP bans. So the collector:
- does **not** log in to Instagram or fetch instagram.com profile pages;
- resolves handles through the open web: search engine results, link-in-bio pages, and the seller's own site linking to the handle;
- in Stage 3, imports your own Instagram "Saved" list from Meta's *Download your information* export (JSON). Each saved account becomes a Quick-Add item.

When nothing links to a handle on the open web, the record keeps the handle with low `link_confidence`, and the inbox says what could not be resolved.

## Data used / produced

All entity fields; `sources[].method` is `quick_add`, `web_search` or `site_crawl` (`ig_export` for imports).

## API

Implemented (Stage 1):
- `POST /quick-add` with `{items: string[]}` returns the queued jobs. Their payloads say whether each line was read as a handle, a social URL or a website.
- `GET /jobs?kind=quick_add`

Planned:
- `POST /import/instagram-saved` (Stage 3)

## References

SearXNG, Crawl4AI, Playwright, trafilatura, extruct, Nominatim, pycountry, jsonschema, LM Studio / OpenAI-compatible APIs. See [../references.md](../references.md).

## Out of scope

Crawling product catalogues, logging in to any platform, bulk discovery crawls without user-provided seeds (possible later as "find similar sellers").

## Open questions

- Which SearXNG engines give the best results for handles? This needs testing.
- What maximum number of pages per seller keeps LLM costs and local inference time reasonable?
