# web

React + Vite + TypeScript dashboard for the maker-map API. It uses React Router (declarative mode), TanStack Query and MapLibre GL JS with OpenFreeMap tiles. Feature specs: [docs/features/](../docs/features/).

## Views

| Route | What it does |
|---|---|
| `/` | Search: keyword box plus facets (entity type, category, shipping scope, origin country, price tier, format). Filters live in the URL query string. Results are cards with a "flagged" badge for open flags. With "Natural language" ticked, the query goes to `POST /search/nl` and the filters it applied show as removable pills; if that call fails, the query runs as a keyword search with a notice. A "Recently viewed" strip lists the last records opened. |
| `/websites` | `website_platform` entities in two tabs: International (`shipping_scope=international`) and Domestic (`shipping_scope=domestic`, grouped by country, then region for state-limited stores, with your country first). |
| `/map` | MapLibre map of the current search results with clustered, scope-coloured points; entities without coordinates are listed beside it. Loaded on demand. |
| `/quick-add` | Paste handles or URLs, one per line. Per-line 422 errors are shown against the line. "Import IG Saved export" uploads a `.json` or `.html` export (5 MB at most). Lists `quick_add` and `ig_export_import` jobs with their notes (polling while any is queued or running) and pending Quick-Add drafts, each with a field-by-field diff and approve/reject. |
| `/flags` | Flags grouped by status with dismiss/reopen, and pending re-verify drafts (drafts with a `flag_id`). |

Any view opens the entity drawer through the `entity` query key (`?entity=<id>`). The drawer shows the full record, a flag dialog that calls `POST /entities/{id}/flags`, and a collapsed import-duty estimator (`src/components/DutyEstimator.tsx`). Opening it records a view with `POST /recent`.

## Code layout

- `src/api/client.ts`: the only module that calls the API; turns error bodies into `ApiError` with `status` and `issues`.
- `src/api/types.ts`: types mirroring `data/schema/entity.schema.json` and the API row shapes.
- `src/search.ts`: URL query string to filters, and the drawer state.
- `src/map/maplibre.ts`: the only module that imports MapLibre; tests mock it.
- `src/pages/`, `src/components/`: views and shared pieces; tests sit next to the files they cover.

## Configuration

`VITE_API_URL` sets the API base URL (default `http://localhost:8000`). It is read in the browser, so it must be reachable from your machine. Set it in the shell, for example `VITE_API_URL=http://localhost:8000 npm run dev`. The API allows CORS from `http://localhost:5173` only, so keep the dev server on that port.

## Commands

Run from `web/` with Node 24 or later:

```
npm ci          # install from package-lock.json
npm run dev     # dev server on http://localhost:5173
npm test        # Vitest + Testing Library, single run
npm run lint    # oxlint, then tsc -b type check
npm run build   # type check and production build into dist/
```

`web/Dockerfile` runs the dev server on `0.0.0.0:5173` in a Node 26 image:

```
docker build -t maker-map-web .
docker run --rm -p 5173:5173 maker-map-web
```

With the API running on port 8000 (see [api/README.md](../api/README.md)) the dashboard is at http://localhost:5173. From the repo root, `docker compose up --build` runs it together with the API, worker and SearXNG, and starts it once the API is healthy.
