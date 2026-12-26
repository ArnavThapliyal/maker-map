"""Local validation against data/schema/entity.schema.json, the same schema the API enforces."""

import json
from pathlib import Path

from jsonschema import Draft202012Validator

from .api_client import JsonObject


class EntitySchema:
    def __init__(self, path: Path) -> None:
        self.document: JsonObject = json.loads(path.read_text(encoding="utf-8"))
        self._validator = Draft202012Validator(
            self.document, format_checker=Draft202012Validator.FORMAT_CHECKER
        )

    def errors(self, record: object) -> list[str]:
        # Validate the JSON the API will receive, which also rejects non-JSON values early.
        try:
            sent = json.loads(json.dumps(record))
        except (TypeError, ValueError) as exc:
            return [f"$: not JSON-serialisable: {exc}"]
        return [
            f"{error.json_path}: {error.message}"
            for error in sorted(
                self._validator.iter_errors(sent), key=lambda e: e.json_path
            )
        ]

    def property(self, name: str) -> JsonObject:
        properties = self.document["properties"]
        assert isinstance(properties, dict)
        value = properties[name]
        assert isinstance(value, dict)
        return value

    def definition(self, name: str) -> JsonObject:
        defs = self.document["$defs"]
        assert isinstance(defs, dict)
        value = defs[name]
        assert isinstance(value, dict)
        return value
