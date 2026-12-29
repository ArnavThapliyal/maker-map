import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from importlib.resources import files
from pathlib import Path


def connect(path: Path) -> sqlite3.Connection:
    path.parent.mkdir(parents=True, exist_ok=True)
    # FastAPI may open a sync dependency in one threadpool thread and run the endpoint in
    # another; each connection still serves one request at a time, so sharing is safe.
    conn = sqlite3.connect(path, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    # Per-connection setting; without it ON DELETE CASCADE is ignored.
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


@contextmanager
def write_tx(conn: sqlite3.Connection) -> Iterator[None]:
    """A transaction that holds the write lock from its first statement.

    sqlite3 only issues BEGIN before the first INSERT/UPDATE/DELETE, so a guard SELECT
    (draft still pending, job still owned) would otherwise run before the lock and two
    requests could both pass it. BEGIN IMMEDIATE makes check-then-write atomic.
    """
    if conn.in_transaction:
        yield
        return
    with conn:
        conn.execute("BEGIN IMMEDIATE")
        yield


# CREATE TABLE IF NOT EXISTS leaves a Stage 1 jobs table without these columns.
_JOB_COLUMNS_ADDED_IN_STAGE_2 = {
    "claimed_by": "TEXT",
    "lease_expires_at": "TEXT",
    "result": "TEXT",
}


def _add_missing_columns(
    conn: sqlite3.Connection, table: str, columns: dict[str, str]
) -> None:
    present = {row["name"] for row in conn.execute(f"PRAGMA table_info({table})")}
    for name, sql_type in columns.items():
        if name not in present:
            conn.execute(f"ALTER TABLE {table} ADD COLUMN {name} {sql_type}")


def migrate(path: Path) -> None:
    ddl = files("maker_map_api").joinpath("schema.sql").read_text(encoding="utf-8")
    conn = connect(path)
    try:
        # WAL lets the API read while the Stage 3 worker writes; it persists in the file.
        conn.execute("PRAGMA journal_mode = WAL")
        conn.executescript(ddl)
        _add_missing_columns(conn, "jobs", _JOB_COLUMNS_ADDED_IN_STAGE_2)
    finally:
        conn.close()
