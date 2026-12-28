"""Atomic ingestion and bounded reporting for PostgreSQL and local SQLite."""

from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
import json
from pathlib import Path
import sqlite3
from threading import RLock

from .checks import CATEGORIES, Revision, inspect, iso, timestamp
from .feed import ALERT_ROOT, FEED_URL

SCHEMA = Path(__file__).resolve().parents[1] / "db" / "schema.sql"
MAX_REPORT = 500
POLL_SECONDS = 120
RETENTION_POLLS = 720


def utc(value):
    return iso(value) if isinstance(value, datetime) else value


class Store:
    def __init__(self, url=None, *, path=":memory:"):
        self.url = url
        self.lock = RLock()
        # Keep worker failures visible even if the poll transaction rolls back.
        self._failures = 0
        self._unsaved_attempt = None
        self.local = None
        if url:
            if not url.startswith(("postgresql://", "postgres://")):
                raise ValueError("DATABASE_URL must be a PostgreSQL URI.")
            import psycopg
            from psycopg.rows import dict_row
            self.connect = lambda: psycopg.connect(url, connect_timeout=5, row_factory=dict_row)
        else:
            self.local = sqlite3.connect(path, check_same_thread=False, timeout=10)
            self.local.row_factory = sqlite3.Row
            self.local.execute("PRAGMA foreign_keys=ON")
        self._initialize()

    def close(self):
        if self.local is not None:
            self.local.close()

    @contextmanager
    def transaction(self, write=False):
        with self.lock:
            conn = self.local if self.local is not None else self.connect()
            try:
                if self.local is not None:
                    conn.execute("BEGIN IMMEDIATE" if write else "BEGIN")
                elif write:
                    # Serialize concurrent writers across CLI and web processes.
                    conn.execute("SET LOCAL lock_timeout = '10s'")
                    conn.execute("SELECT pg_advisory_xact_lock(7140301)")
                else:
                    conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
                    conn.execute("SET LOCAL lock_timeout = '10s'")

                def execute(sql, params=()):
                    if self.url:
                        sql = sql.replace("?", "%s")
                    return conn.execute(sql, params)

                yield execute
                conn.commit()
            except Exception:
                conn.rollback()
                raise
            finally:
                if self.local is None:
                    conn.close()

    def _initialize(self):
        schema = SCHEMA.read_text(encoding="utf-8")
        if not self.url:
            schema = schema.replace("BIGINT GENERATED ALWAYS AS IDENTITY", "INTEGER")
            schema = schema.replace("TIMESTAMPTZ", "TEXT")
        with self.transaction(write=True) as query:
            for statement in schema.split(";"):
                if statement.strip():
                    query(statement)

    def record(self, observed, items, *, updated=None, error=None, delivery=False):
        """Write either a complete checked batch or a sanitized failure."""
        if error and items:
            raise ValueError("Failed polls cannot contain observations.")
        now = iso(observed)
        with self.transaction(write=True) as query:
            row = query(
                "INSERT INTO polls(observed_at, source_updated, error) VALUES (?,?,?) RETURNING id",
                (now, updated, error),
            ).fetchone()
            poll_id = row["id"]
            query("DELETE FROM polls WHERE id <= ?", (poll_id - RETENTION_POLLS,))
            if observed.toordinal() > 7:
                query("DELETE FROM revisions WHERE last_seen < ?", (iso(observed - timedelta(days=7)),))
            if error or not items:
                return

            history = {
                row["source_id"]: Revision(utc(row["sent"]), row["signature"], bool(row["superseded"]))
                for row in query("SELECT source_id, sent, signature, superseded FROM revisions")
            }
            touched = set()
            seen = set()
            flagged = 0
            for index, item in enumerate(items):
                check = inspect(item, observed, history, seen, delivery=delivery)
                flagged += check["status"] != "passed"
                if check["status"] != "malformed":
                    touched.add(check["source_id"])
                    touched.update(link["id"] for link in check["references"] if link["id"] in history)
                query(
                    """INSERT INTO observations
                       (poll_id, position, source_id, event, area, kind, sent, expires, refs, findings, status)
                       VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
                    (poll_id, index, check["source_id"], check["event"], check["area"],
                     check["kind"], check["sent"], check["expires"],
                     json.dumps(check["references"]), json.dumps(check["findings"]), check["status"]),
                )
            for key in touched:
                rev = history[key]
                query(
                    """INSERT INTO revisions(source_id, sent, signature, superseded, last_seen)
                       VALUES (?,?,?,?,?) ON CONFLICT(source_id) DO UPDATE SET
                       signature=excluded.signature, superseded=excluded.superseded, last_seen=excluded.last_seen""",
                    (key, rev.sent, rev.signature, int(rev.superseded), now),
                )
            query("UPDATE polls SET checked=?, flagged=? WHERE id=?", (len(items), flagged, poll_id))

    def worker_result(self, success, *, unsaved=False):
        with self.lock:
            self._failures = 0 if success else self._failures + 1
            self._unsaved_attempt = iso(datetime.now(UTC)) if unsaved else None
            return self._failures

    def unavailable_health(self):
        with self.lock:
            return {
                "status": "degraded", "consecutive_failures": self._failures,
                "last_attempt": self._unsaved_attempt, "last_success": None,
                "source_updated": None, "poll_seconds": POLL_SECONDS,
                "storage": "PostgreSQL" if self.url else "SQLite",
                "error": "Monitor storage is unavailable.",
            }

    def health(self, *, clock=None, replay=False):
        with self.transaction() as query:
            return self._health(query, clock, replay)

    def _health(self, query, clock, replay):
        latest = query("SELECT * FROM polls ORDER BY id DESC LIMIT 1").fetchone()
        success = query("SELECT * FROM polls WHERE error IS NULL ORDER BY id DESC LIMIT 1").fetchone()
        last_success = utc(success["observed_at"]) if success else None
        error = latest["error"] if latest else None
        if replay:
            state = "replay"
        elif self._unsaved_attempt:
            state = "degraded"
            error = "The worker could not complete the poll. Check processing and storage."
        elif not latest:
            state = "waiting"
        elif error:
            state = "degraded"
        elif (clock or datetime.now(UTC)) - timestamp(last_success) > timedelta(seconds=3 * POLL_SECONDS):
            state = "overdue"
        else:
            state = "healthy"
        return {
            "status": state,
            **({} if replay else {"consecutive_failures": self._failures}),
            "last_attempt": self._unsaved_attempt or (utc(latest["observed_at"]) if latest else None),
            "last_success": last_success, "error": error,
            "source_updated": utc(success["source_updated"]) if success else None,
            "storage": "In memory" if replay else ("PostgreSQL" if self.url else "SQLite"),
            "poll_seconds": None if replay else POLL_SECONDS,
        }

    def report(self, *, clock=None, replay=False):
        with self.transaction() as query:
            health = self._health(query, clock, replay)
            polls = [dict(r) for r in query(
                "SELECT * FROM polls ORDER BY id DESC LIMIT 24"
            )]
            for poll in polls:
                for field in ("observed_at", "source_updated"):
                    poll[field] = utc(poll[field])
            rows = query(
                """SELECT o.*, p.observed_at FROM observations o JOIN polls p ON p.id=o.poll_id
                   ORDER BY o.poll_id DESC, o.position DESC LIMIT ?""", (MAX_REPORT,),
            )
            records = []
            counts = dict.fromkeys(CATEGORIES, 0)
            for row in rows:
                item = dict(row)
                item["findings"] = json.loads(item["findings"])
                item["references"] = json.loads(item.pop("refs"))
                for field in ("sent", "expires", "observed_at"):
                    item[field] = utc(item[field])
                item["url"] = None if replay or not item["source_id"] else ALERT_ROOT + item["source_id"]
                counts[item["status"]] += 1
                records.append(item)
            return {
                "mode": "replay" if replay else "live",
                "source": "Synthetic dataset" if replay else "NWS California",
                "feed_url": None if replay else FEED_URL, "health": health,
                "counts": counts, "total": len(records), "records": records, "polls": polls,
            }
