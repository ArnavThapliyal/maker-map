# data

- `schema/entity.schema.json`: the entity schema (JSON Schema draft 2020-12). Field reference: [docs/features/07-entity-data-schema.md](../docs/features/07-entity-data-schema.md).
- `schema/examples/`: three placeholder records (a maker, an international platform, a domestic store). They use `example.*` domains and are not real businesses.

No scraped data is committed. Each install builds its own database in `var/`.

Validate the examples:

```sh
uvx --from check-jsonschema check-jsonschema --schemafile data/schema/entity.schema.json data/schema/examples/*.json
```
