-- One database per live source. All persisted timestamps are normalized to UTC.
CREATE TABLE IF NOT EXISTS polls (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    observed_at TIMESTAMPTZ NOT NULL,
    source_updated TIMESTAMPTZ,
    error TEXT,
    checked INTEGER NOT NULL DEFAULT 0,
    flagged INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS observations (
    poll_id BIGINT NOT NULL REFERENCES polls(id) ON DELETE CASCADE,
    position INTEGER NOT NULL,
    source_id TEXT,
    event TEXT NOT NULL,
    area TEXT NOT NULL,
    kind TEXT,
    sent TIMESTAMPTZ,
    expires TIMESTAMPTZ,
    refs TEXT NOT NULL,
    findings TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('passed', 'duplicate', 'stale', 'malformed')),
    PRIMARY KEY (poll_id, position)
);
CREATE INDEX IF NOT EXISTS observations_source ON observations(source_id);

CREATE TABLE IF NOT EXISTS revisions (
    source_id TEXT PRIMARY KEY,
    sent TIMESTAMPTZ NOT NULL,
    signature TEXT NOT NULL,
    superseded INTEGER NOT NULL,
    last_seen TIMESTAMPTZ NOT NULL
);
CREATE INDEX IF NOT EXISTS revisions_seen ON revisions(last_seen);
