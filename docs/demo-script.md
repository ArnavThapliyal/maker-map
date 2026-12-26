# Demo video script

A walkthrough of the dashboard, about one minute long. The recording is in `docs/media/demo.gif` and `docs/media/demo.mp4` and is shown in the README. Each step lists what to do and what should be on screen.

## Setup

1. Load a small model in LM Studio, for example `lms load google/gemma-4-e4b`.
2. Start the stack with it: `LLM_MODEL=google/gemma-4-e4b docker compose up -d --build`.
3. Load the example records: `docker compose exec api sh -c 'uv run --no-sync python -m maker_map_api.load /app/data/schema/examples/*.json'`.
4. Have your own Instagram "Saved" export file ready (JSON or HTML), or use `worker/tests/fixtures/ig_saved.json`.
5. Open http://localhost:5173 in a 1280×800 window.

## Shots

| Time | Do | On screen |
|---|---|---|
| 0–16 s | Dashboard: tick "Natural language", type `handmade wood furniture, don't care about import costs`, press Enter | Pills for keywords, entity type, category and shipping scope; the note names the dropped words; Example Oak Workshop is the only card |
| 16–19 s | Remove the "Shipping scope" pill | The search re-runs with the remaining filters |
| 19–25 s | Open Websites, switch from International to Domestic | Example Global Handmade Market under International; Example Decant Store under Domestic, grouped under IN |
| 25–40 s | Search `oak`, open Example Oak Workshop, expand "Import duty estimator"; destination India, item value 250, shipping 40, currency SEK; press "Estimate duty" | Each step with its source link: HS chapter 44, SEK to INR rate, CIF value, 10% MFN duty, 18% IGST, total |
| 40–43 s | Close the drawer | "Recently viewed" shows Example Oak Workshop (SE) |
| 43–55 s | Quick-Add: upload `worker/tests/fixtures/ig_saved.json` with "Import IG Saved export", then paste `@some.maker` and press "Add to queue" | The import job's outcome reads "queued 3 handles" and the three handles appear as jobs, followed by the `@some.maker` job |
| 55–62 s | Search `decant`, open Example Decant Store, "Flag this record", choose a reason, submit; open Flags | "Flag saved. A re-verify job is queued"; the flag queue lists the open flags |
| 62–69 s | Open Map | Points for the records with coordinates, coloured by shipping scope, and the record without a location listed beside the map |

## Notes

- Without an LLM, the first shot still works: the note says "No LLM configured" and the same record comes first.
- Turn off notifications and close other tabs; the example records are placeholders, so no real seller appears.
