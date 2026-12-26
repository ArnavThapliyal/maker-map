# 05 Map view

Stage: 2.

## Goal

A secondary view that shows where sellers are, at city level.

## User stories

- I want to see which countries have sellers in a category I searched for.
- I want to browse sellers near me or in a country I'm visiting.

## Behaviour

- MapLibre GL JS with free OpenFreeMap vector tiles.
- Shows the current dashboard results: search and filters carry over between views.
- Points are clustered and show their counts; clicking a cluster zooms in, and clicking a point opens the entity card.
- Points are coloured by `shipping_scope`.
- Coordinates are city-level only; entities without a `location` are listed in a side panel as "no location".

## Data used

`location.city`, `location.lat`, `location.lng`, `shipping_scope`, card fields.

## API (planned)

- `GET /search?...&format=geojson` returns the same search as a GeoJSON FeatureCollection.

## References

MapLibre GL JS (built-in GeoJSON source clustering), OpenFreeMap, Nominatim (via the collector). See [../references.md](../references.md).

## Out of scope

Street-level locations, routing, heatmaps (could be added later as an extra layer).
