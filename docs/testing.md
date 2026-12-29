# Testing

How this repo is tested, the fixtures to reuse, and the traps earlier audits found. The general rules for picking cases are in `~/.claude/skills/generate-tests/references/test-types.md`. This page adds what is specific to maker-map.

## Commands

| Part | Tests | Lint and types |
|---|---|---|
| api | `cd api && uv run pytest -q` | `uv run ruff check` |
| worker | `cd worker && uv run pytest -q` | `uv run ruff check` |
| web | `cd web && npm test` | `npm run lint` (oxlint and `tsc -b`) |

There is no CI, so these commands are the gate before a commit. `worker/scripts/llm_smoke.py` calls a real LM Studio model and is run by hand. Its parsing is unit-tested in `worker/tests/test_llm_smoke.py`.

## Fixtures to reuse

- **api** (`api/tests/conftest.py`):
  - `client` is a `TestClient` on a fresh SQLite file per test. Use it for 422 and 404 tests, which need no data.
  - `seeded` adds the three example records.
  - `queue_one` and `claim` drive the job queue.
  - `new_maker` gives a valid record to edit.
- **api integration** (`api/tests/integration/`): the collector and re-check loop over HTTP, using a draft the real worker produced (`api/tests/integration/fixtures/worker_draft.json`).
- **worker** (`worker/tests/conftest.py`):
  - `web` is a respx router for every outbound request. `serve_site`, `search_results` and `no_existing_entities` add the common routes.
  - `public_dns` is autouse and makes every host resolve to a public address. Override it to test private or changing answers.
  - `rig` wires a `Fetcher` and the job handlers to the mocks.
  - HTML fixtures live in `worker/tests/fixtures/`, including a real-layout Instagram export, `worker/tests/fixtures/ig_saved_real.html`.
- **worker integration** (`worker/tests/integration/test_browser_guard.py`): a real headless Chromium renders a hostile page and a local server counts any connection that reaches it. It needs the Playwright browser installed (`uv run playwright install chromium`) and takes a few seconds.
- **web** (`web/src/test/utils.tsx`):
  - `mockFetch` handles 204 and `Request` objects. `calls` reads back what was sent.
  - `renderPage` mounts inside a router and shows the URL in `data-testid="location"`.
  - `entity` builds a record.

## Tools in use

- **pytest with respx** for all worker HTTP. Hand-written fixture files only: this repo ships no scraped data (`docs/data-policy.md`).
- **Hypothesis** property tests in `api/tests/test_properties.py`, covering the FTS query builder and Quick-Add normalising.
- **Vitest with Testing Library** (role and label queries, user-event). No DOM snapshots or pixel diffs: layouts change and the map is a WebGL canvas.

## Known traps

Each of these was missed once and later found by an audit. A change in the same area needs a test for it.

- **Address checks in the worker** (`worker/src/maker_map_worker/fetch.py`):
  - Test every way a fetch can leave the process: httpx requests, each redirect hop, robots.txt, the headless browser's requests, its websockets, service workers and popups.
  - Test every IPv6 form that carries an IPv4 address: mapped, compatible, NAT64, 6to4, Teredo.
  - Test that a DNS answer that changes between the check and the connect is still blocked.
  - Test that a host with several addresses still loads when the first one is down.
- **API middleware** (`api/src/maker_map_api/main.py`):
  - The middleware added last runs first.
  - Test error responses (413, 422) for the CORS header a browser from `http://localhost:5173` needs, not only for the status code.
- **Site identity:** two sites match only on the same host and path. A platform root like https://ko-fi.com/ must not match a seller under it. Test both directions, and `www.` and trailing slashes.
- **Instagram HTML import** (`worker/src/maker_map_worker/ig_import.py`): test the real export layout and also cards with zero, one, two and many wrappers, and other label languages. A headerless entry that is only a label and a link cannot be told apart from a header and a link; its label is read as the owner.
- **Natural-language parser** (`api/src/maker_map_api/nl.py`): include look-alikes, such as the pronoun "us" next to the country "US", "dutch oven" and "french press". Test paging past the end of each relaxed search stage.
- **Job queue** (`api/src/maker_map_api/repository.py`): test outcomes that arrive late, such as a job finishing or failing after its flag was closed, or a lease expiring on the last attempt. Assert the stored rows, not only the response.
- **Record drawer** (`web/src/components/EntityDrawer.tsx`): test opening, closing, reopening the same record, and switching records, and check `console.error` for React key warnings.

## Not covered yet

These were recommended by the test research (`.swarm/artifacts/test-review.md`, section 4) and are not in the repo:

- A small Playwright end-to-end suite against the running stack (search, flag, Quick-Add, approve a draft). It is the only layer that sees CORS, real request encoding and the map's WebGL mount.
- `vitest-axe` checks on `FlagDialog`, `EntityDrawer` and the search page.
- Page tests for `WebsitesPage` and `FlagsPage`.
- A capped Schemathesis run against the API's OpenAPI spec, checking for no 500s.
