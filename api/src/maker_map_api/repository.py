"""All SQL for the index. Callers pass schema-valid EntityRecords; this module never validates."""

import json
import re
import sqlite3
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from pydantic import JsonValue
from typing_extensions import TypedDict

from .records import EntityRecord, Flag, FlagStatus, FlagType, Handle, Location, Source

# Filter value used by the Websites view: covers both domestic scopes.
DOMESTIC = "domestic"
DOMESTIC_SCOPES = ("domestic_only", "single_state")


class NotFoundError(Exception):
    pass


class ConflictError(Exception):
    pass


class FlagRow(TypedDict):
    id: int
    entity_id: str
    entity_name: str
    type: str
    note: str | None
    created_at: str
    status: str


class JobRow(TypedDict):
    id: int
    kind: str
    payload: JsonValue
    status: str
    attempts: int
    error: str | None
    created_at: str
    updated_at: str


@dataclass(frozen=True)
class EntityFilters:
    q: str | None = None
    entity_type: str | None = None
    category: str | None = None
    shipping_scope: str | None = None
    origin_country: str | None = None
    price_tier: str | None = None
    format: str | None = None
    limit: int = 50
    offset: int = 0


def utc_now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds").replace("+00:00", "Z")


Clock = Callable[[], str]


def create_entity(
    conn: sqlite3.Connection, record: EntityRecord, now: Clock = utc_now
) -> EntityRecord:
    with conn:
        if _exists(conn, record["id"]):
            raise ConflictError(f"entity {record['id']!r} already exists")
        _write(conn, record, now(), keep_flags=False)
    return get_entity(conn, record["id"])


def replace_entity(
    conn: sqlite3.Connection, record: EntityRecord, now: Clock = utc_now
) -> EntityRecord:
    with conn:
        if not _exists(conn, record["id"]):
            raise NotFoundError(record["id"])
        _write(conn, record, now(), keep_flags="flags" not in record)
    return get_entity(conn, record["id"])


def upsert_entity(
    conn: sqlite3.Connection, record: EntityRecord, now: Clock = utc_now
) -> None:
    with conn:
        _write(conn, record, now(), keep_flags="flags" not in record)


def delete_entity(conn: sqlite3.Connection, entity_id: str) -> None:
    with conn:
        conn.execute("DELETE FROM entities_fts WHERE entity_id = ?", (entity_id,))
        if (
            conn.execute("DELETE FROM entities WHERE id = ?", (entity_id,)).rowcount
            == 0
        ):
            raise NotFoundError(entity_id)


def get_entity(conn: sqlite3.Connection, entity_id: str) -> EntityRecord:
    row = conn.execute("SELECT * FROM entities WHERE id = ?", (entity_id,)).fetchone()
    if row is None:
        raise NotFoundError(entity_id)
    return _to_record(conn, row)


def search_entities(
    conn: sqlite3.Connection, filters: EntityFilters
) -> list[EntityRecord]:
    joins: list[str] = []
    where: list[str] = []
    params: list[str | int] = []
    order = ["COALESCE(e.link_confidence, 0) DESC", "e.name"]

    match = _fts_query(filters.q)
    if match:
        joins.append("JOIN entities_fts ON entities_fts.entity_id = e.id")
        where.append("entities_fts MATCH ?")
        params.append(match)
        order.insert(0, "bm25(entities_fts)")

    for column in ("entity_type", "origin_country", "price_tier"):
        value = getattr(filters, column)
        if value:
            where.append(f"e.{column} = ?")
            params.append(value)

    if filters.shipping_scope == DOMESTIC:
        where.append("e.shipping_scope IN (?, ?)")
        params.extend(DOMESTIC_SCOPES)
    elif filters.shipping_scope:
        where.append("e.shipping_scope = ?")
        params.append(filters.shipping_scope)

    for column, value in (
        ("categories", filters.category),
        ("formats", filters.format),
    ):
        if value:
            where.append(
                f"EXISTS (SELECT 1 FROM json_each(e.{column}) WHERE lower(value) = lower(?))"
            )
            params.append(value)

    sql = "SELECT e.* FROM entities e " + " ".join(joins)
    if where:
        sql += " WHERE " + " AND ".join(where)
    sql += " ORDER BY " + ", ".join(order) + " LIMIT ? OFFSET ?"
    params.extend([filters.limit, filters.offset])
    return [_to_record(conn, row) for row in conn.execute(sql, params)]


def _fts_query(q: str | None) -> str | None:
    """Quote every word so user input can never be parsed as FTS5 operators or syntax."""
    if not q:
        return None
    tokens = re.findall(r"\w+", q)
    return " ".join(f'"{t}"' for t in tokens) or None


def _exists(conn: sqlite3.Connection, entity_id: str) -> bool:
    return (
        conn.execute("SELECT 1 FROM entities WHERE id = ?", (entity_id,)).fetchone()
        is not None
    )


def _write(
    conn: sqlite3.Connection, record: EntityRecord, now: str, keep_flags: bool
) -> None:
    location = record.get("location")
    values: dict[str, str | float | None] = {
        "id": record["id"],
        "entity_type": record["entity_type"],
        "name": record["name"],
        "origin_country": record["origin_country"],
        "shipping_scope": record["shipping_scope"],
        "origin_region": record.get("origin_region"),
        "offering_summary": record.get("offering_summary"),
        "price_tier": record.get("price_tier"),
        "bio": record.get("bio"),
        "website": record.get("website"),
        "link_confidence": record.get("link_confidence"),
        "ships_to": json.dumps(record.get("ships_to", [])),
        "categories": json.dumps(record["categories"]),
        "formats": json.dumps(record.get("formats", [])),
        "size_options": json.dumps(record.get("size_options", [])),
        "location_city": location["city"] if location else None,
        "location_lat": location.get("lat") if location else None,
        "location_lng": location.get("lng") if location else None,
        "now": now,
    }
    columns = [k for k in values if k != "now"]
    updates = ", ".join(f"{c} = excluded.{c}" for c in columns if c != "id")
    conn.execute(
        f"INSERT INTO entities ({', '.join(columns)}, created_at, updated_at) "
        f"VALUES ({', '.join(':' + c for c in columns)}, :now, :now) "
        f"ON CONFLICT(id) DO UPDATE SET {updates}, updated_at = excluded.updated_at",
        values,
    )

    entity_id = record["id"]
    conn.execute("DELETE FROM handles WHERE entity_id = ?", (entity_id,))
    conn.execute("DELETE FROM sources WHERE entity_id = ?", (entity_id,))
    handles = record.get("handles", [])
    try:
        conn.executemany(
            "INSERT INTO handles (entity_id, position, platform, username, url) VALUES (?, ?, ?, ?, ?)",
            [
                (entity_id, i, h["platform"], h["username"], h.get("url"))
                for i, h in enumerate(handles)
            ],
        )
    except sqlite3.IntegrityError as exc:
        raise ConflictError(
            f"a handle on {entity_id!r} already belongs to another entity"
        ) from exc
    conn.executemany(
        "INSERT INTO sources (entity_id, position, url, retrieved_at, method) VALUES (?, ?, ?, ?, ?)",
        [
            (entity_id, i, s["url"], s["retrieved_at"], s["method"])
            for i, s in enumerate(record["sources"])
        ],
    )

    if not keep_flags:
        conn.execute("DELETE FROM flags WHERE entity_id = ?", (entity_id,))
        # Incoming flag ids are ignored: ids are local to one database.
        conn.executemany(
            "INSERT INTO flags (entity_id, type, note, created_at, status) VALUES (?, ?, ?, ?, ?)",
            [
                (entity_id, f["type"], f.get("note"), f["created_at"], f["status"])
                for f in record.get("flags", [])
            ],
        )

    _refresh_fts(conn, record)


def _refresh_fts(conn: sqlite3.Connection, record: EntityRecord) -> None:
    conn.execute("DELETE FROM entities_fts WHERE entity_id = ?", (record["id"],))
    conn.execute(
        "INSERT INTO entities_fts (entity_id, name, usernames, bio, offering_summary, categories, formats) "
        "VALUES (?, ?, ?, ?, ?, ?, ?)",
        (
            record["id"],
            record["name"],
            " ".join(h["username"] for h in record.get("handles", [])),
            record.get("bio", ""),
            record.get("offering_summary", ""),
            " ".join(record["categories"]),
            " ".join(record.get("formats", [])),
        ),
    )


def _to_record(conn: sqlite3.Connection, row: sqlite3.Row) -> EntityRecord:
    entity_id = row["id"]
    record: EntityRecord = {
        "id": entity_id,
        "entity_type": row["entity_type"],
        "name": row["name"],
        "origin_country": row["origin_country"],
        "shipping_scope": row["shipping_scope"],
        "categories": json.loads(row["categories"]),
        "sources": [],
        "ships_to": json.loads(row["ships_to"]),
        "formats": json.loads(row["formats"]),
        "size_options": json.loads(row["size_options"]),
    }
    if row["origin_region"] is not None:
        record["origin_region"] = row["origin_region"]
    if row["offering_summary"] is not None:
        record["offering_summary"] = row["offering_summary"]
    if row["price_tier"] is not None:
        record["price_tier"] = row["price_tier"]
    if row["bio"] is not None:
        record["bio"] = row["bio"]
    if row["website"] is not None:
        record["website"] = row["website"]
    if row["link_confidence"] is not None:
        record["link_confidence"] = row["link_confidence"]
    if row["location_city"] is not None:
        location: Location = {"city": row["location_city"]}
        if row["location_lat"] is not None:
            location["lat"] = row["location_lat"]
        if row["location_lng"] is not None:
            location["lng"] = row["location_lng"]
        record["location"] = location

    handles: list[Handle] = []
    for h in conn.execute(
        "SELECT platform, username, url FROM handles WHERE entity_id = ? ORDER BY position",
        (entity_id,),
    ):
        handle: Handle = {"platform": h["platform"], "username": h["username"]}
        if h["url"] is not None:
            handle["url"] = h["url"]
        handles.append(handle)
    record["handles"] = handles

    sources: list[Source] = [
        {"url": s["url"], "retrieved_at": s["retrieved_at"], "method": s["method"]}
        for s in conn.execute(
            "SELECT url, retrieved_at, method FROM sources WHERE entity_id = ? ORDER BY position",
            (entity_id,),
        )
    ]
    record["sources"] = sources

    flags: list[Flag] = []
    for f in conn.execute(
        "SELECT id, type, note, created_at, status FROM flags WHERE entity_id = ? ORDER BY id",
        (entity_id,),
    ):
        flag: Flag = {
            "id": f["id"],
            "type": f["type"],
            "created_at": f["created_at"],
            "status": f["status"],
        }
        if f["note"] is not None:
            flag["note"] = f["note"]
        flags.append(flag)
    record["flags"] = flags
    return record


def add_flag(
    conn: sqlite3.Connection,
    entity_id: str,
    flag_type: FlagType,
    note: str | None,
    now: Clock = utc_now,
) -> tuple[FlagRow, JobRow]:
    created_at = now()
    with conn:
        if not _exists(conn, entity_id):
            raise NotFoundError(entity_id)
        flag_id = _row_id(
            conn.execute(
                "INSERT INTO flags (entity_id, type, note, created_at, status) VALUES (?, ?, ?, ?, 'open')",
                (entity_id, flag_type, note, created_at),
            ).lastrowid
        )
        payload: JsonValue = {
            "entity_id": entity_id,
            "flag_id": flag_id,
            "flag_type": flag_type,
        }
        job_id = _insert_job(conn, "reverify", payload, created_at)
    return _get_flag(conn, flag_id), _get_job(conn, job_id)


def list_flags(conn: sqlite3.Connection, status: FlagStatus | None) -> list[FlagRow]:
    sql = _FLAG_SELECT
    params: tuple[str, ...] = ()
    if status:
        sql += " WHERE f.status = ?"
        params = (status,)
    return [_flag_row(r) for r in conn.execute(sql + " ORDER BY f.id", params)]


def set_flag_status(
    conn: sqlite3.Connection, flag_id: int, status: FlagStatus
) -> FlagRow:
    with conn:
        if (
            conn.execute(
                "UPDATE flags SET status = ? WHERE id = ?", (status, flag_id)
            ).rowcount
            == 0
        ):
            raise NotFoundError(str(flag_id))
    return _get_flag(conn, flag_id)


_FLAG_SELECT = (
    "SELECT f.id, f.entity_id, e.name AS entity_name, f.type, f.note, f.created_at, f.status "
    "FROM flags f JOIN entities e ON e.id = f.entity_id"
)


def _get_flag(conn: sqlite3.Connection, flag_id: int) -> FlagRow:
    row = conn.execute(_FLAG_SELECT + " WHERE f.id = ?", (flag_id,)).fetchone()
    if row is None:
        raise NotFoundError(str(flag_id))
    return _flag_row(row)


def _flag_row(row: sqlite3.Row) -> FlagRow:
    return {
        "id": row["id"],
        "entity_id": row["entity_id"],
        "entity_name": row["entity_name"],
        "type": row["type"],
        "note": row["note"],
        "created_at": row["created_at"],
        "status": row["status"],
    }


def enqueue_jobs(
    conn: sqlite3.Connection, kind: str, payloads: list[JsonValue], now: Clock = utc_now
) -> list[JobRow]:
    created_at = now()
    with conn:
        ids = [_insert_job(conn, kind, p, created_at) for p in payloads]
    return [_get_job(conn, i) for i in ids]


def list_jobs(
    conn: sqlite3.Connection, kind: str | None, status: str | None
) -> list[JobRow]:
    where: list[str] = []
    params: list[str] = []
    if kind:
        where.append("kind = ?")
        params.append(kind)
    if status:
        where.append("status = ?")
        params.append(status)
    sql = "SELECT * FROM jobs"
    if where:
        sql += " WHERE " + " AND ".join(where)
    return [_job_row(r) for r in conn.execute(sql + " ORDER BY id", params)]


def _insert_job(
    conn: sqlite3.Connection, kind: str, payload: JsonValue, now: str
) -> int:
    cursor = conn.execute(
        "INSERT INTO jobs (kind, payload, created_at, updated_at) VALUES (?, ?, ?, ?)",
        (kind, json.dumps(payload), now, now),
    )
    return _row_id(cursor.lastrowid)


def _get_job(conn: sqlite3.Connection, job_id: int) -> JobRow:
    return _job_row(
        conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
    )


def _job_row(row: sqlite3.Row) -> JobRow:
    return {
        "id": row["id"],
        "kind": row["kind"],
        "payload": json.loads(row["payload"]),
        "status": row["status"],
        "attempts": row["attempts"],
        "error": row["error"],
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


def _row_id(lastrowid: int | None) -> int:
    if lastrowid is None:
        raise RuntimeError("INSERT did not return a row id")
    return lastrowid
