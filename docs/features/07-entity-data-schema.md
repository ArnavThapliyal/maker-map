# 07 Entity data schema

Stage: 0 (schema), 1 (SQLite mapping).

One schema covers both solo makers and websites/platforms. The source of truth is [data/schema/entity.schema.json](../../data/schema/entity.schema.json) (JSON Schema draft 2020-12). Examples are in [data/schema/examples/](../../data/schema/examples/).

## Fields

| Field | Type | Required | Notes |
|---|---|---|---|
| `id` | string | yes | Lowercase slug or UUID |
| `entity_type` | `maker` \| `website_platform` | yes | |
| `name` | string | yes | Business or brand name |
| `handles[]` | `{platform, username, url}` | no | `platform` is free text (e.g. `instagram`, `etsy`, `tiktok`) |
| `origin_country` | ISO 3166-1 alpha-2 | yes | e.g. `IN`, `SE` |
| `origin_region` | string | no | State or region; needed when `shipping_scope = single_state` |
| `shipping_scope` | `international` \| `domestic_only` \| `single_state` | yes | |
| `ships_to[]` | ISO alpha-2 codes | no | Empty with `international` means worldwide or unknown |
| `categories[]` | string | yes, min 1 | e.g. `perfume`, `woodcraft`, `jewellery` |
| `offering_summary` | string | no | One or two sentences about what they sell |
| `formats[]` | string | no | Open vocabulary; suggested: `decants`, `retail_pack`, `partials`, `custom_rings`, `made_to_order`, `ready_made`, `kits` |
| `size_options[]` | string | no | e.g. `5ml`, `10ml`, `100ml` |
| `price_tier` | `budget` \| `mid` \| `premium` | no | |
| `bio` | string | no | Public bio text |
| `website` | http(s) URL | no | |
| `location` | `{city, lat, lng}` | no | City level only, never a street address; `lat` and `lng` come together or not at all |
| `sources[]` | `{url, retrieved_at, method}` | yes, min 1 | `method`: `quick_add`, `web_search`, `site_crawl`, `ig_export`, `manual_fix` |
| `link_confidence` | number 0–1 | no | How sure the collector is that the handles and website belong together |
| `flags[]` | `{id, type, note, created_at, status}` | no | `id` is assigned by the local database and ignored on import; `type`: `wrong_link`, `dead_url`, `wrong_scope`, `other`; `status`: `open`, `rechecking`, `resolved`, `dismissed` |

`single_state` requires `origin_region`. The schema enforces this with an `if`/`then` rule. Every URL (`website`, `handles[].url`, `sources[].url`) must start with `http://` or `https://`, because the dashboard renders them as links. Strings and lists have upper length limits, listed in the schema file.

## SQLite mapping

Defined in `api/src/maker_map_api/schema.sql`; all queries live in `api/src/maker_map_api/repository.py`.

- `entities`: scalar fields; list fields (`categories`, `formats`, `size_options`, `ships_to`) as JSON columns, queried with `json_each`.
- `handles`: `entity_id, position, platform, username, url`, unique on `(platform, username)` case-insensitively, so one handle can't belong to two entities.
- `sources`: `entity_id, position, url, retrieved_at, method`.
- `flags`: `id, entity_id, type, note, created_at, status`.
- `entities_fts`: FTS5 table (porter stemming, diacritics removed) over `name, usernames, bio, offering_summary, categories, formats`. The repository rewrites an entity's row in the same transaction as every write, because the columns span the `handles` table too.
- `jobs`: see [../architecture.md](../architecture.md#job-lifecycle).
- `drafts`: collector output awaiting review, stored as a schema-valid record in JSON with its `target_entity_id` and linked `flag_id`; see [../architecture.md](../architecture.md#drafts).

Child rows are deleted with their entity (`ON DELETE CASCADE`).

Behaviour on write:
- The API returns list fields as empty arrays when they are absent, and leaves out empty optional scalars.
- A write that includes `flags` replaces the entity's flags. A replace (`PUT`) or a re-import that leaves `flags` out keeps the existing flags.

The JSON schema is the exchange format (import/export and validation of LLM output). The tables are the storage format.
