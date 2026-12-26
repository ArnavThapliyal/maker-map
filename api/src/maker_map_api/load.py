"""Validate entity JSON files and upsert them: `python -m maker_map_api.load FILE...`."""

import argparse
import json
import sys
from pathlib import Path
from typing import cast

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
                body = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError) as exc:
                print(f"{path}: {exc}", file=sys.stderr)
                failed += 1
                continue
            issues = validate_record(validator, body)
            if issues:
                for issue in issues:
                    print(
                        f"{path}: {issue['path']}: {issue['message']}", file=sys.stderr
                    )
                failed += 1
                continue
            try:
                repository.upsert_entity(conn, cast(EntityRecord, body))
            except repository.ConflictError as exc:
                print(f"{path}: {exc}", file=sys.stderr)
                failed += 1
                continue
            print(f"loaded {body['id']} from {path}")
            loaded += 1
    finally:
        conn.close()

    print(f"{loaded} loaded, {failed} failed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
