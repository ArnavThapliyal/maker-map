# 04 Flagging and verification

Stage: flag API in 1, flag queue UI in 2, re-verification jobs in 3.

## Goal

Fix bad records from inside the dashboard, without editing the database by hand.

## User stories

- A card links the wrong Instagram account to a website. I flag it as `wrong_link`.
- A website no longer loads. I flag it as `dead_url`, or the periodic check flags it for me.
- A store marked international ships only domestically. I flag it as `wrong_scope`.

## Behaviour

- Each card and record page has a flag button. A dialog asks for a type (`wrong_link`, `dead_url`, `wrong_scope`, `other`) and an optional note.
- A flag adds an entry to the entity's `flags[]` with status `open`, then queues a `reverify` job, which moves the flag to `rechecking`.
- Re-verification runs only the collector steps relevant to the flag type:
  - `wrong_link`: re-resolve the links (steps 2–3, 6 in feature 03) and drop any handle that isn't confirmed.
  - `dead_url`: re-fetch the URL; if it is still dead, search for a new site.
  - `wrong_scope`: re-fetch the shipping/FAQ pages and re-extract `shipping_scope` and `ships_to`.
  - `other`: run the full pipeline again, with the note added to the LLM prompt.
- The outcome is shown as a diff of old and new values. You accept it (flag becomes `resolved`) or dismiss it (flag becomes `dismissed`). Manual corrections are saved with `sources[].method = manual_fix`.
- Records with open flags show a "flagged" badge and rank lower in search.
- A periodic `link_check` job sends HEAD/GET requests to websites and handle URLs and opens `dead_url` flags automatically.

## Data used

`flags[]`, `sources[]`, `link_confidence`, the `jobs` table.

## API

Implemented (Stage 1):
- `POST /entities/{id}/flags` with `{type, note}` creates an open flag and a queued `reverify` job
- `GET /flags?status=open`
- `PATCH /flags/{flag_id}` with `{status}` resolves, dismisses or reopens a flag

## References

Same as the collector: [03-quick-add-and-collector.md](03-quick-add-and-collector.md), [../references.md](../references.md).

## Out of scope

Multi-user moderation and voting. Each install has one user.

## Open questions

- How often should the link check run by default? Weekly is the current assumption.
