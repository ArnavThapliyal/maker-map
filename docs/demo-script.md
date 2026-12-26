# Demo video script

A walkthrough of the dashboard, about 85 seconds long. The recording is in `docs/media/demo.gif` and `docs/media/demo.mp4` and is shown in the README; it draws a cursor with a ripple on each click, and the few seconds spent waiting for the worker play at 4× speed. Each step lists what to do and what should be on screen.

## Setup

1. Load a small model in LM Studio, for example `lms load google/gemma-4-e4b`.
2. Start the stack with it: `LLM_MODEL=google/gemma-4-e4b docker compose up -d --build`.
3. Load the example records: `docker compose exec api sh -c 'uv run --no-sync python -m maker_map_api.load /app/data/schema/examples/*.json'`.
4. Have your own Instagram "Saved" export file ready (JSON or HTML), or use `worker/tests/fixtures/ig_saved.json`.
5. Open http://localhost:5173 in a 1280×800 window.

## Shots

| Time | Do | On screen |
|---|---|---|
| 0–17 s | Dashboard: tick "Natural language", type `handmade wood furniture, don't care about import costs`, press "Search" | Pills for keywords, entity type, category and shipping scope; the note names the dropped words; Example Oak Workshop is the only card |
| 17–21 s | Remove the "Shipping scope" pill | The search re-runs with the remaining filters |
| 21–27 s | Open Websites, switch from International to Domestic | Example Global Handmade Market under International; Example Decant Store under Domestic, grouped under IN |
| 27–49 s | Search `oak`, open Example Oak Workshop, scroll to "Import duty estimator" and expand it; destination India, item value 250, shipping 40, currency SEK; press "Estimate duty" and scroll through the result | Each step with its source link: HS chapter 44, SEK to INR rate, CIF value, 10% MFN duty, 18% IGST, total |
| 49–52 s | Scroll back up and close the drawer | "Recently viewed" shows Example Oak Workshop (SE) |
| 52–64 s | Quick-Add: press "Choose File" under "Import IG Saved export" and pick `worker/tests/fixtures/ig_saved.json`, then paste `@some.maker` and press "Add to queue" | The import job's outcome reads "queued 3 handles" and the three handles appear as jobs, followed by the `@some.maker` job |
| 64–76 s | Search `decant`, open Example Decant Store, "Flag this record", choose a reason, submit; open Flags | "Flag saved. A re-verify job is queued"; the flag queue lists the open flags |
| 76–86 s | Open Map and zoom in with the scroll wheel | Points for the records with coordinates, coloured by shipping scope, and the record without a location listed beside the map |

## Notes

- Without an LLM, the first shot still works: the note says "No LLM configured" and the same record comes first.
- Turn off notifications and close other tabs; the example records are placeholders, so no real seller appears.
