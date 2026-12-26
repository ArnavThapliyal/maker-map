CREATE TABLE IF NOT EXISTS entities (
    id               TEXT PRIMARY KEY,
    entity_type      TEXT NOT NULL,
    name             TEXT NOT NULL,
    origin_country   TEXT NOT NULL,
    origin_region    TEXT,
    shipping_scope   TEXT NOT NULL,
    ships_to         TEXT NOT NULL DEFAULT '[]',
    categories       TEXT NOT NULL DEFAULT '[]',
    offering_summary TEXT,
    formats          TEXT NOT NULL DEFAULT '[]',
    size_options     TEXT NOT NULL DEFAULT '[]',
    price_tier       TEXT,
    bio              TEXT,
    website          TEXT,
    location_city    TEXT,
    location_lat     REAL,
    location_lng     REAL,
    link_confidence  REAL,
    created_at       TEXT NOT NULL,
    updated_at       TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS handles (
    id        INTEGER PRIMARY KEY,
    entity_id TEXT NOT NULL REFERENCES entities(id) ON DELETE CASCADE,
    position  INTEGER NOT NULL,
    platform  TEXT NOT NULL COLLATE NOCASE,
    username  TEXT NOT NULL COLLATE NOCASE,
    url       TEXT,
    UNIQUE (platform, username)
);

CREATE TABLE IF NOT EXISTS sources (
    id           INTEGER PRIMARY KEY,
    entity_id    TEXT NOT NULL REFERENCES entities(id) ON DELETE CASCADE,
    position     INTEGER NOT NULL,
    url          TEXT NOT NULL,
    retrieved_at TEXT NOT NULL,
    method       TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS flags (
    id         INTEGER PRIMARY KEY,
    entity_id  TEXT NOT NULL REFERENCES entities(id) ON DELETE CASCADE,
    type       TEXT NOT NULL,
    note       TEXT,
    created_at TEXT NOT NULL,
    status     TEXT NOT NULL DEFAULT 'open'
);

CREATE TABLE IF NOT EXISTS jobs (
    id         INTEGER PRIMARY KEY,
    kind       TEXT NOT NULL,
    payload    TEXT NOT NULL,
    status     TEXT NOT NULL DEFAULT 'queued',
    attempts   INTEGER NOT NULL DEFAULT 0,
    error      TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    claimed_by       TEXT,
    lease_expires_at TEXT,
    result           TEXT
);

-- Collector output waits here for review; entities change only when a draft is approved.
CREATE TABLE IF NOT EXISTS drafts (
    id               INTEGER PRIMARY KEY,
    job_id           INTEGER NOT NULL REFERENCES jobs(id),
    target_entity_id TEXT,
    flag_id          INTEGER,
    record           TEXT NOT NULL,
    link_confidence  REAL,
    status           TEXT NOT NULL DEFAULT 'pending',
    review_note      TEXT,
    created_at       TEXT NOT NULL,
    updated_at       TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS recent_views (
    entity_id TEXT PRIMARY KEY REFERENCES entities(id) ON DELETE CASCADE,
    viewed_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_handles_entity ON handles(entity_id);
CREATE INDEX IF NOT EXISTS idx_sources_entity ON sources(entity_id);
CREATE INDEX IF NOT EXISTS idx_flags_entity ON flags(entity_id);
CREATE INDEX IF NOT EXISTS idx_jobs_status ON jobs(status, kind);
CREATE INDEX IF NOT EXISTS idx_drafts_status ON drafts(status);

-- Rewritten by repository._refresh_fts on every entity write: its columns span the
-- handles table too, which plain triggers on entities would miss.
CREATE VIRTUAL TABLE IF NOT EXISTS entities_fts USING fts5(
    entity_id UNINDEXED,
    name,
    usernames,
    bio,
    offering_summary,
    categories,
    formats,
    tokenize = 'porter unicode61 remove_diacritics 2'
);
