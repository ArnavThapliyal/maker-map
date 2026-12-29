"""All SQL for the index. Callers pass schema-valid EntityRecords; this module never validates."""

import json
import re
import sqlite3
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from urllib.parse import urlsplit

from pydantic import JsonValue
from typing_extensions import TypedDict

from .db import write_tx
from .records import (
    DraftStatus,
    EntityRecord,
    Flag,
    FlagStatus,
    FlagType,
    Handle,
    JobStatus,
    Location,
    Source,
)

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
    claimed_by: str | None
    lease_expires_at: str | None
    result: JsonValue


class DraftRow(TypedDict):
    id: int
    job_id: int
    target_entity_id: str | None
    flag_id: int | None
    record: EntityRecord
    link_confidence: float | None
    status: str
    review_note: str | None
    created_at: str
    updated_at: str


class JobOwnershipError(Exception):
    """The job is not running under the calling worker (finished, reclaimed or never claimed)."""


MAX_ATTEMPTS = 3
LEASE = timedelta(minutes=10)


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
    with write_tx(conn):
        if _exists(conn, record["id"]):
            raise ConflictError(f"entity {record['id']!r} already exists")
        _write(conn, record, now(), keep_flags=False)
    return get_entity(conn, record["id"])


def replace_entity(
    conn: sqlite3.Connection, record: EntityRecord, now: Clock = utc_now
) -> EntityRecord:
    with write_tx(conn):
        if not _exists(conn, record["id"]):
            raise NotFoundError(record["id"])
        _write(conn, record, now(), keep_flags="flags" not in record)
    return get_entity(conn, record["id"])


def upsert_entity(
    conn: sqlite3.Connection, record: EntityRecord, now: Clock = utc_now
) -> None:
    with write_tx(conn):
        _write(conn, record, now(), keep_flags="flags" not in record)


def delete_entity(conn: sqlite3.Connection, entity_id: str) -> None:
    with write_tx(conn):
        conn.execute("DELETE FROM entities_fts WHERE entity_id = ?", (entity_id,))
        cursor = conn.execute("DELETE FROM entities WHERE id = ?", (entity_id,))
        if cursor.rowcount == 0:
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
    # Open or rechecking flags mean the record may be wrong, so it goes after every
    # record without one, whatever its match quality.
    order.insert(
        0,
        "EXISTS (SELECT 1 FROM flags f WHERE f.entity_id = e.id"
        " AND f.status IN ('open', 'rechecking'))",
    )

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
    row = conn.execute("SELECT 1 FROM entities WHERE id = ?", (entity_id,)).fetchone()
    return row is not None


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
    with write_tx(conn):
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
    with write_tx(conn):
        cursor = conn.execute(
            "UPDATE flags SET status = ? WHERE id = ?", (status, flag_id)
        )
        if cursor.rowcount == 0:
            raise NotFoundError(str(flag_id))
        if status in ("resolved", "dismissed"):
            # The user has settled the flag; a re-check still waiting in the queue would
            # reopen it when it runs.
            conn.execute(
                "UPDATE jobs SET status = 'failed', error = 'flag closed by the user', "
                "updated_at = ? WHERE kind = 'reverify' AND status = 'queued' "
                "AND json_extract(payload, '$.flag_id') = ?",
                (utc_now(), flag_id),
            )
            # A re-check that already finished would otherwise sit in the queue for a
            # flag nobody is waiting on.
            conn.execute(
                "UPDATE drafts SET status = 'rejected', review_note = 'flag closed by the user', "
                "updated_at = ? WHERE flag_id = ? AND status = 'pending'",
                (utc_now(), flag_id),
            )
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
    with write_tx(conn):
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
    return [
        _job_row(r, redact_upload=True)
        for r in conn.execute(sql + " ORDER BY id", params)
    ]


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


def without_upload(kind: str, payload: JsonValue) -> JsonValue:
    """Replace an uploaded file in a job payload with its size; only the claiming worker needs it."""
    if kind == "ig_export_import" and isinstance(payload, dict):
        filename = payload.get("filename")
        content = payload.get("content")
        if content is None and "size" in payload:
            return payload
        size = len(content.encode("utf-8")) if isinstance(content, str) else 0
        return {"filename": filename, "size": size}
    return payload


def _job_row(row: sqlite3.Row, *, redact_upload: bool = False) -> JobRow:
    payload: JsonValue = json.loads(row["payload"])
    if redact_upload:
        payload = without_upload(row["kind"], payload)
    return {
        "id": row["id"],
        "kind": row["kind"],
        "payload": payload,
        "status": row["status"],
        "attempts": row["attempts"],
        "error": row["error"],
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
        "claimed_by": row["claimed_by"],
        "lease_expires_at": row["lease_expires_at"],
        "result": json.loads(row["result"]) if row["result"] is not None else None,
    }


def claim_job(
    conn: sqlite3.Connection,
    worker_id: str,
    kinds: list[str] | None,
    now: Clock = utc_now,
) -> JobRow | None:
    """Take the oldest queued job, or a running one whose worker stopped renewing its lease."""
    current = now()
    lease_expires_at = _plus(current, LEASE)
    kind_sql = ""
    kind_params: list[str] = []
    if kinds is not None:
        if not kinds:
            return None
        kind_sql = f" AND kind IN ({', '.join('?' for _ in kinds)})"
        kind_params = list(kinds)
    with write_tx(conn):
        # A job whose worker died on its last allowed attempt would otherwise be reclaimed forever.
        expired = conn.execute(
            "SELECT id, payload FROM jobs "
            "WHERE status = 'running' AND lease_expires_at < ? AND attempts >= ?",
            (current, MAX_ATTEMPTS),
        ).fetchall()
        for job_row in expired:
            _release_job(
                conn,
                job_row["id"],
                json.loads(job_row["payload"]),
                "failed",
                current,
                error="lease expired on final attempt",
            )
        row = conn.execute(
            "UPDATE jobs SET status = 'running', attempts = attempts + 1, claimed_by = ?, "
            "lease_expires_at = ?, updated_at = ? "
            "WHERE id = (SELECT id FROM jobs WHERE "
            "(status = 'queued' OR (status = 'running' AND lease_expires_at < ?))"
            f"{kind_sql} ORDER BY id LIMIT 1) RETURNING *",
            [worker_id, lease_expires_at, current, current, *kind_params],
        ).fetchone()
        if row is None:
            return None
        job = _job_row(row)
        _set_linked_flag(conn, _flag_id_of(job["payload"]), "rechecking")
    return job


def heartbeat_job(
    conn: sqlite3.Connection, job_id: int, worker_id: str, now: Clock = utc_now
) -> JobRow:
    current = now()
    with write_tx(conn):
        _require_owned(conn, job_id, worker_id)
        conn.execute(
            "UPDATE jobs SET lease_expires_at = ?, updated_at = ? WHERE id = ?",
            (_plus(current, LEASE), current, job_id),
        )
    return _get_job(conn, job_id)


def complete_job(
    conn: sqlite3.Connection,
    job_id: int,
    worker_id: str,
    result: JsonValue,
    draft: EntityRecord | None,
    now: Clock = utc_now,
) -> tuple[JobRow, DraftRow | None]:
    current = now()
    draft_id: int | None = None
    with write_tx(conn):
        job = _require_owned(conn, job_id, worker_id)
        _release_job(
            conn,
            job_id,
            job["payload"],
            "done",
            current,
            result=result,
            has_draft=draft is not None,
        )
        flag_id = _flag_id_of(job["payload"])
        if draft is not None and not _flag_closed(conn, flag_id):
            draft_id = _row_id(
                conn.execute(
                    "INSERT INTO drafts (job_id, target_entity_id, flag_id, record, link_confidence, "
                    "created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
                    (
                        job_id,
                        _draft_target(conn, job["payload"], draft),
                        flag_id,
                        json.dumps(draft),
                        draft.get("link_confidence"),
                        current,
                        current,
                    ),
                ).lastrowid
            )
    created = _get_draft(conn, draft_id) if draft_id is not None else None
    return _get_job(conn, job_id), created


def fail_job(
    conn: sqlite3.Connection,
    job_id: int,
    worker_id: str,
    error: str,
    retryable: bool,
    now: Clock = utc_now,
) -> JobRow:
    current = now()
    with write_tx(conn):
        job = _require_owned(conn, job_id, worker_id)
        requeue = (
            retryable
            and job["attempts"] < MAX_ATTEMPTS
            and not _flag_closed(conn, _flag_id_of(job["payload"]))
        )
        status: JobStatus = "queued" if requeue else "failed"
        _release_job(conn, job_id, job["payload"], status, current, error=error)
    return _get_job(conn, job_id)


def _release_job(
    conn: sqlite3.Connection,
    job_id: int,
    payload: JsonValue,
    status: JobStatus,
    current: str,
    *,
    error: str | None = None,
    result: JsonValue = None,
    has_draft: bool = False,
) -> None:
    """Drop the worker's claim and settle the linked flag; every way a job leaves 'running'."""
    conn.execute(
        "UPDATE jobs SET status = ?, error = ?, result = ?, claimed_by = NULL, "
        "lease_expires_at = NULL, updated_at = ? WHERE id = ?",
        (
            status,
            error,
            None if result is None else json.dumps(result),
            current,
            job_id,
        ),
    )
    if status in ("done", "failed"):
        # The worker has read the upload for the last time; keeping megabytes of export
        # in every row makes each GET /jobs re-read them.
        conn.execute(
            "UPDATE jobs SET payload = ? WHERE id = ? AND kind = 'ig_export_import'",
            (json.dumps(without_upload("ig_export_import", payload)), job_id),
        )
    # A failed job, or a finished one with nothing new, hands the flag back to the user;
    # a draft keeps it in 'rechecking' until the draft is approved or rejected.
    if status == "failed" or (status == "done" and not has_draft):
        _set_linked_flag(conn, _flag_id_of(payload), "open")


def _require_owned(conn: sqlite3.Connection, job_id: int, worker_id: str) -> JobRow:
    row = conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
    if row is None:
        raise NotFoundError(str(job_id))
    job = _job_row(row)
    if job["status"] != "running" or job["claimed_by"] != worker_id:
        raise JobOwnershipError(
            f"job {job_id} is not running under worker {worker_id!r}"
        )
    return job


def _plus(timestamp: str, delta: timedelta) -> str:
    moved = datetime.fromisoformat(timestamp) + delta
    return moved.astimezone(UTC).isoformat(timespec="seconds").replace("+00:00", "Z")


def _flag_id_of(payload: JsonValue) -> int | None:
    if isinstance(payload, dict):
        flag_id = payload.get("flag_id")
        if isinstance(flag_id, int):
            return flag_id
    return None


def _flag_closed(conn: sqlite3.Connection, flag_id: int | None) -> bool:
    """True when the user resolved or dismissed the flag a re-check job answers."""
    if flag_id is None:
        return False
    row = conn.execute("SELECT status FROM flags WHERE id = ?", (flag_id,)).fetchone()
    return row is not None and row["status"] in ("resolved", "dismissed")


def _set_linked_flag(
    conn: sqlite3.Connection, flag_id: int | None, status: FlagStatus
) -> None:
    # Jobs and drafts only move flags the user has not closed; a dismissal stays dismissed.
    if flag_id is not None:
        conn.execute(
            "UPDATE flags SET status = ? WHERE id = ? AND status IN ('open', 'rechecking')",
            (status, flag_id),
        )


def _draft_target(
    conn: sqlite3.Connection, payload: JsonValue, draft: EntityRecord
) -> str | None:
    """The published entity a draft would replace, so approving never creates a duplicate."""
    if isinstance(payload, dict):
        entity_id = payload.get("entity_id")
        if isinstance(entity_id, str) and _exists(conn, entity_id):
            return entity_id
    if _exists(conn, draft["id"]):
        return draft["id"]
    for handle in draft.get("handles", []):
        row = conn.execute(
            "SELECT entity_id FROM handles WHERE platform = ? AND username = ?",
            (handle["platform"], handle["username"]),
        ).fetchone()
        if row is not None:
            return row["entity_id"]
    website = draft.get("website")
    if website:
        for row in conn.execute(
            "SELECT id, website FROM entities WHERE instr(lower(website), ?) > 0",
            (_host(website),),
        ):
            if same_site(row["website"], website):
                return row["id"]
    return None


def _host(url: str) -> str:
    host = (urlsplit(url).hostname or "").lower()
    return host.removeprefix("www.")


def _path_segments(url: str) -> tuple[str, ...]:
    return tuple(part for part in urlsplit(url).path.split("/") if part)


def same_site(a: str, b: str) -> bool:
    """Same host (ignoring www.) and the same path (ignoring a trailing slash).

    Hosts alone are not enough: ko-fi.com/maker_a and ko-fi.com/maker_b are two sellers
    on one platform. A prefix is not enough either: ko-fi.com/ would match them all.
    """
    return _host(a) == _host(b) and _path_segments(a) == _path_segments(b)


def list_drafts(conn: sqlite3.Connection, status: DraftStatus | None) -> list[DraftRow]:
    sql = "SELECT * FROM drafts"
    params: tuple[str, ...] = ()
    if status:
        sql += " WHERE status = ?"
        params = (status,)
    return [_draft_row(r) for r in conn.execute(sql + " ORDER BY id", params)]


def get_draft(conn: sqlite3.Connection, draft_id: int) -> DraftRow:
    return _get_draft(conn, draft_id)


def approve_draft(
    conn: sqlite3.Connection, draft_id: int, now: Clock = utc_now
) -> EntityRecord:
    current = now()
    with write_tx(conn):
        draft = _pending_draft(conn, draft_id)
        record = draft["record"]
        # Flags belong to the published record; a draft must not erase or replace them.
        record.pop("flags", None)
        target = draft["target_entity_id"]
        if target is None:
            if _exists(conn, record["id"]):
                raise ConflictError(f"entity {record['id']!r} already exists")
        else:
            if not _exists(conn, target):
                raise ConflictError(f"target entity {target!r} was deleted")
            record["id"] = target
        _write(conn, record, current, keep_flags=True)
        _set_linked_flag(conn, draft["flag_id"], "resolved")
        _set_draft_status(conn, draft_id, "approved", None, current)
    return get_entity(conn, record["id"])


def reject_draft(
    conn: sqlite3.Connection, draft_id: int, note: str | None, now: Clock = utc_now
) -> DraftRow:
    current = now()
    with write_tx(conn):
        draft = _pending_draft(conn, draft_id)
        _set_linked_flag(conn, draft["flag_id"], "open")
        _set_draft_status(conn, draft_id, "rejected", note, current)
    return _get_draft(conn, draft_id)


def _pending_draft(conn: sqlite3.Connection, draft_id: int) -> DraftRow:
    draft = _get_draft(conn, draft_id)
    if draft["status"] != "pending":
        raise ConflictError(f"draft {draft_id} is already {draft['status']}")
    return draft


def _set_draft_status(
    conn: sqlite3.Connection,
    draft_id: int,
    status: DraftStatus,
    note: str | None,
    now: str,
) -> None:
    conn.execute(
        "UPDATE drafts SET status = ?, review_note = ?, updated_at = ? WHERE id = ?",
        (status, note, now, draft_id),
    )


def _get_draft(conn: sqlite3.Connection, draft_id: int) -> DraftRow:
    row = conn.execute("SELECT * FROM drafts WHERE id = ?", (draft_id,)).fetchone()
    if row is None:
        raise NotFoundError(str(draft_id))
    return _draft_row(row)


def _draft_row(row: sqlite3.Row) -> DraftRow:
    return {
        "id": row["id"],
        "job_id": row["job_id"],
        "target_entity_id": row["target_entity_id"],
        "flag_id": row["flag_id"],
        "record": json.loads(row["record"]),
        "link_confidence": row["link_confidence"],
        "status": row["status"],
        "review_note": row["review_note"],
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


def _row_id(lastrowid: int | None) -> int:
    if lastrowid is None:
        raise RuntimeError("INSERT did not return a row id")
    return lastrowid


RECENT_VIEWS_LIMIT = 50


def _utc_now_precise() -> str:
    return datetime.now(UTC).isoformat(timespec="microseconds").replace("+00:00", "Z")


def record_recent_view(
    conn: sqlite3.Connection, entity_id: str, now: Clock = _utc_now_precise
) -> None:
    viewed_at = now()
    with write_tx(conn):
        if not _exists(conn, entity_id):
            raise NotFoundError(entity_id)
        # Delete + insert advances rowid so re-views within the same timestamp tick still move to front.
        conn.execute("DELETE FROM recent_views WHERE entity_id = ?", (entity_id,))
        conn.execute(
            "INSERT INTO recent_views (entity_id, viewed_at) VALUES (?, ?)",
            (entity_id, viewed_at),
        )
        conn.execute(
            "DELETE FROM recent_views WHERE entity_id NOT IN ("
            "SELECT entity_id FROM recent_views ORDER BY viewed_at DESC, rowid DESC LIMIT ?"
            ")",
            (RECENT_VIEWS_LIMIT,),
        )


def list_recent_views(conn: sqlite3.Connection, limit: int = 10) -> list[EntityRecord]:
    rows = conn.execute(
        "SELECT e.* FROM recent_views r JOIN entities e ON e.id = r.entity_id "
        "ORDER BY r.viewed_at DESC, r.rowid DESC LIMIT ?",
        (limit,),
    ).fetchall()
    return [_to_record(conn, row) for row in rows]


def known_facet_values(
    conn: sqlite3.Connection,
) -> tuple[dict[str, str], dict[str, str]]:
    """Return {lowercase: canonical} maps for categories and formats present in entities."""
    categories = {
        str(row[0]).lower(): str(row[0])
        for row in conn.execute(
            "SELECT DISTINCT value FROM entities, json_each(categories)"
        )
        if row[0] is not None
    }
    formats = {
        str(row[0]).lower(): str(row[0])
        for row in conn.execute(
            "SELECT DISTINCT value FROM entities, json_each(formats)"
        )
        if row[0] is not None
    }
    return categories, formats
