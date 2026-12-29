# 04 Flagging and verification

Stage: flag API in 1, flag queue UI in 2, re-verification jobs in 3.

## Goal

Fix bad records from inside the dashboard, without editing the database by hand.

## User stories

- A card links the wrong Instagram account to a website. I flag it as `wrong_link`.
- A website no longer loads. I flag it as `dead_url`, or the periodic check flags it for me.
- A store marked international ships only domestically. I flag it as `wrong_scope`.

## Behaviour

- The record drawer has a flag button. A dialog asks for a type (`wrong_link`, `dead_url`, `wrong_scope`, `other`) and an optional note.
- A flag adds an entry to the entity's `flags[]` with status `open` and queues a `reverify` job. When a worker claims the job, the flag moves to `rechecking`.
- Re-verification runs only the collector steps relevant to the flag type:
  - `wrong_link`: re-resolve the links (steps 2–3, 6 in feature 03) and drop any handle that isn't confirmed.
  - `dead_url`: re-fetch the URL; if it is still dead, search for a new site.
  - `wrong_scope`: re-fetch the shipping/FAQ pages and re-extract `shipping_scope` and `ships_to`.
  - `other`: run the full pipeline again, with the note added to the LLM prompt.
- The outcome is a pending draft targeting the flagged entity, shown as a diff against the current record:
  - approve: the record is replaced, its flags are kept, and the flag becomes `resolved`;
  - reject: the record is unchanged and the flag returns to `open`;
  - if the job finds nothing new, or fails for good, the flag returns to `open` as well.
- You can still resolve or dismiss a flag directly (`PATCH /flags/{id}`); that also cancels its queued re-verify job. A record changed by hand through `PUT /entities/{id}` should list `sources[].method = manual_fix`; the dashboard has no edit form.
- Records with open or rechecking flags show a "flagged" badge and rank after every record without one, in keyword and natural-language search (`search_entities` in `api/src/maker_map_api/repository.py`).
- A periodic `link_check` job sends HEAD/GET requests to websites and handle URLs and opens `dead_url` flags automatically.

## Data used

`flags[]`, `sources[]`, `link_confidence`, the `jobs` table.

## API

Implemented (Stage 1):
- `POST /entities/{id}/flags` with `{type, note}` creates an open flag and a queued `reverify` job
- `GET /flags?status=open`
- `PATCH /flags/{flag_id}` with `{status}` resolves, dismisses or reopens a flag
- `GET /drafts/{id}`, `POST /drafts/{id}/approve`, `POST /drafts/{id}/reject` review the re-verification result

## References

Same as the collector: [03-quick-add-and-collector.md](03-quick-add-and-collector.md), [../references.md](../references.md).

## Out of scope

Multi-user moderation and voting. Each install has one user.

## Open questions

- How often should the link check run by default? Weekly is the current assumption.
