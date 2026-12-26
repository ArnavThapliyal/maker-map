"""Validate entity JSON files and upsert them: `python -m maker_map_api.load FILE...`."""

import argparse
import json
import sqlite3
import sys
from pathlib import Path
from typing import cast

from jsonschema import Draft202012Validator

from . import config, db, repository
from .records import EntityRecord
from .validation import load_validator, validate_record


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m maker_map_api.load", description=__doc__
    )
    parser.add_argument("files", nargs="+", type=Path)
    parser.add_argument(
        "--db",
        type=Path,
        default=None,
        help="SQLite file (default: $MAKER_MAP_DB or var/maker-map.db)",
    )
    args = parser.parse_args(argv)

    db_path: Path = args.db or config.db_path()
    db.migrate(db_path)
    validator = load_validator(config.schema_path())
    conn = db.connect(db_path)
    loaded = failed = 0
    try:
        for path in args.files:
            try:
                entity_id = _load_file(conn, validator, path)
            except _LoadError as exc:
                for message in exc.messages:
                    print(f"{path}: {message}", file=sys.stderr)
                failed += 1
                continue
            print(f"loaded {entity_id} from {path}")
            loaded += 1
    finally:
        conn.close()

    print(f"{loaded} loaded, {failed} failed")
    return 1 if failed else 0


class _LoadError(Exception):
    def __init__(self, messages: list[str]) -> None:
        super().__init__(messages)
        self.messages = messages


def _load_file(
    conn: sqlite3.Connection, validator: Draft202012Validator, path: Path
) -> str:
    try:
        body = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise _LoadError([str(exc)]) from exc
    issues = validate_record(validator, body)
    if issues:
        raise _LoadError([f"{i['path']}: {i['message']}" for i in issues])
    # Safe: the body has just passed the entity JSON schema that EntityRecord mirrors.
    record = cast(EntityRecord, body)
    try:
        repository.upsert_entity(conn, record)
    except repository.ConflictError as exc:
        raise _LoadError([str(exc)]) from exc
    return record["id"]


if __name__ == "__main__":
    sys.exit(main())
