import sqlite3
import threading
from pathlib import Path

from maker_map_api import db


def test_write_transaction_locks_out_other_writers_from_its_first_read(
    db_path: Path,
) -> None:
    db.migrate(db_path)
    first, second = db.connect(db_path), db.connect(db_path)
    second.execute("PRAGMA busy_timeout = 0")
    try:
        with db.write_tx(first):
            first.execute("SELECT count(*) FROM drafts").fetchone()
            try:
                second.execute("UPDATE jobs SET status = 'done'")
                locked = False
            except sqlite3.OperationalError as exc:
                locked = "locked" in str(exc)
    finally:
        first.close()
        second.close()

    assert locked is True


def test_connection_can_be_used_from_another_thread(db_path: Path) -> None:
    # FastAPI opens sync generator dependencies in one threadpool thread and may run
    # the endpoint in another, so a request's connection must cross threads.
    db.migrate(db_path)
    conn = db.connect(db_path)
    errors: list[sqlite3.ProgrammingError] = []
    counts: list[int] = []

    def use_connection() -> None:
        try:
            counts.append(conn.execute("SELECT count(*) FROM jobs").fetchone()[0])
        except sqlite3.ProgrammingError as exc:
            errors.append(exc)

    worker = threading.Thread(target=use_connection)
    worker.start()
    worker.join()
    conn.close()

    assert errors == []
    assert counts == [0]
