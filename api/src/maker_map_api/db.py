import sqlite3
from importlib.resources import files
from pathlib import Path


def connect(path: Path) -> sqlite3.Connection:
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    # Per-connection setting; without it ON DELETE CASCADE is ignored.
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def migrate(path: Path) -> None:
    ddl = files("maker_map_api").joinpath("schema.sql").read_text(encoding="utf-8")
    conn = connect(path)
    try:
        # WAL lets the API read while the Stage 3 worker writes; it persists in the file.
        conn.execute("PRAGMA journal_mode = WAL")
        conn.executescript(ddl)
    finally:
        conn.close()
