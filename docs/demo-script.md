# Demo video script

A 30–60 second walkthrough of the dashboard for the README's demo link. Each step lists what to do and what should be on screen.

## Setup

1. Load a small model in LM Studio, for example `lms load google/gemma-4-e4b`.
2. Start the stack with it: `LLM_MODEL=google/gemma-4-e4b docker compose up -d --build`.
3. Load the example records: `docker compose exec api sh -c 'uv run --no-sync python -m maker_map_api.load /app/data/schema/examples/*.json'`.
4. Have your own Instagram "Saved" export file ready (JSON or HTML), or use `worker/tests/fixtures/ig_saved.json`.
5. Open http://localhost:5173 in a 1280×800 window.

## Shots

| Time | Do | On screen |
|---|---|---|
| 0–8 s | Dashboard: tick "Natural language", type `handmade wood furniture, don't care about import costs`, press Enter | Pills for category furniture and shipping scope international; Example Oak Workshop is the first card; the note names the dropped words |
| 8–12 s | Remove the "Shipping scope" pill | The list re-runs as a keyword search with the remaining filters |
| 12–18 s | Open Websites, switch between International and Domestic | Example Global Handmade Market under International; Example Decant Store under Domestic, grouped by country |
| 18–30 s | Open Example Oak Workshop; expand "Import duty estimator"; destination India, value 250, shipping 40, currency SEK; press "Estimate duty" | Each step with its source link (HS chapter, exchange rate, CIF value, 20% MFN, IGST, total), the data date and the "Rough estimate" disclaimer |
| 30–34 s | Close the drawer | "Recently viewed" now shows Example Oak Workshop |
| 34–44 s | Quick-Add: paste `@some.maker`; then use "Import IG Saved export" to upload the export file | Both jobs appear; the import job's notes read "queued N handles", "skipped M links that are not profiles", "skipped K duplicates" |
| 44–52 s | Open a record, "Flag this record", choose "wrong scope", submit; go to Flags | The flag under Open or Rechecking, with its re-verify job |
| 52–60 s | Open Map | Clustered points for the records with coordinates, coloured by shipping scope |

## Before you publish

- Without an LLM, the first shot still works: the note says "No LLM configured" and the same record comes first.
- Turn off notifications and close other tabs; the example records are placeholders, so no real seller appears.
- Link the video in the "Demo" section of `README.md`.
