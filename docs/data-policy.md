# Data policy

maker-map indexes small businesses, many of them run by one person. These rules protect those people and keep the index trustworthy.

## What is collected

- Only public business information: business name, public bio, business socials, website and shop links, the categories and formats on offer, shipping scope, and price tier.
- Location only to city level. maker-map never stores a street or home address, even if one is published.
- No personal contact details beyond public business channels: no personal phone numbers or private emails.
- No product catalogues, prices of individual items, or product images.

## Sourcing

- Every record has `sources[]` with the URL, retrieval time and method (see [features/07-entity-data-schema.md](features/07-entity-data-schema.md)).
- When the LLM can't trace a field to fetched content, it leaves the field empty instead of guessing.
- `link_confidence` records how sure the collector is that a handle and a website belong to the same seller.

## How the collector behaves

- Obeys each site's robots rules.
- Rate-limits requests to each domain, and calls Nominatim at most once per second.
- Uses a generic user agent and sends no personal details of the person running it.
- **Does not log in to Instagram or scrape it.** Instagram handles are resolved through the open web: search results, link-in-bio pages, and the seller's own site linking back. You can also import your own Instagram "Saved" list from Meta's data export.

## Where data lives

- The database is a single SQLite file in `var/` on your machine. It is gitignored.
- The repo ships no scraped data. The examples in `data/schema/examples/` are placeholders.
- If your LLM is remote, the page text the collector extracts from is sent to that provider. Use a local model (LM Studio) to keep everything on your machine.

## Corrections and removal

- Any wrong record can be flagged in the dashboard (wrong link, dead URL, wrong scope, other). Flagged records go to a re-verification queue. See [features/04-flagging-and-verification.md](features/04-flagging-and-verification.md).
- Each install is private and local, so there's no central list to remove someone from. A seller who asks you to remove them should be removed from your database. The delete action permanently removes the record and its sources.
- If you share an export of your database, honour removal requests before you share it.
