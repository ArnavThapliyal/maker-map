# 02 Websites view

Stage: 2.

## Goal

A dedicated view for `website_platform` entities (marketplaces, multi-brand stores, decant shops), split by where they ship.

## User stories

- I want an overview of marketplaces that sell handmade goods worldwide.
- I want stores that sell only inside my country or state, so I know there are no import costs or customs delays.

## Behaviour

Two sections:

1. **International**: `shipping_scope = international`. Examples: global handmade marketplaces, exporters.
2. **Single-country / single-state**: `shipping_scope` is `domestic_only` or `single_state`. Grouped by `origin_country`, then `origin_region` for state-limited stores.

- Both sections share the dashboard's filters (category, formats, price tier) and its card component.
- A country selector puts your own country's domestic stores first.

## Data used

`entity_type`, `shipping_scope`, `origin_country`, `origin_region`, `ships_to`, plus the card fields.

## API

Served by the Stage 1 list endpoint: `GET /entities?entity_type=website_platform&shipping_scope=international` for the first section, and `...&shipping_scope=domestic` for the second (it matches both `domestic_only` and `single_state`).

## References

React, TanStack Query, SQLite. See [../references.md](../references.md).

## Out of scope

Listing individual sellers inside a marketplace (a seller on a marketplace is its own `maker` entity with a handle on that platform).

## Open questions

- Should a store that ships to a few neighbouring countries be `international` with a short `ships_to`, or get its own scope value?
