from datetime import timedelta
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from uuid import uuid4

from monitor.checks import iso
from monitor.store import Store
from tests.test_checks import NOW, feature, update


class StorageContract:
    def test_snapshot_and_source_links(self):
        self.store.record(NOW, [feature(),feature(),None], updated=iso(NOW))
        self.store.record(NOW+timedelta(minutes=2), [feature()])
        report = self.store.report(clock=NOW+timedelta(minutes=3))
        self.assertEqual(report["counts"], {"stale":0, "malformed":1, "duplicate":1, "passed":2})
        self.assertEqual(report["records"][0]["url"],"https://api.weather.gov/alerts/SIM-A")
        self.assertIsNone(report["records"][1]["url"])
        self.assertEqual(report["polls"][1]["source_updated"], iso(NOW))

    def test_late_ancestor_across_polls(self):
        self.store.record(NOW, [update()])
        self.store.record(NOW, [feature()])
        self.store.record(NOW, [feature(event="Changed event")])
        report = self.store.report(clock=NOW)
        self.assertEqual([r["status"] for r in report["records"]], ["malformed","stale","passed"])

    def test_health_on_failure_recovery_and_overdue(self):
        self.assertEqual(self.store.health()["status"], "waiting")
        self.store.record(NOW, [], updated=iso(NOW))
        self.assertEqual(self.store.health(clock=NOW)["status"], "healthy")
        self.assertEqual(self.store.health(clock=NOW+timedelta(minutes=7))["status"], "overdue")
        self.store.record(NOW+timedelta(minutes=8), [], error="Feed unavailable.")
        health = self.store.health()
        self.assertEqual(health["status"], "degraded")
        self.assertEqual(health["last_success"], iso(NOW))
        self.assertEqual(health["source_updated"], iso(NOW))
        self.store.record(NOW+timedelta(minutes=10), [])
        self.assertEqual(self.store.health(clock=NOW+timedelta(minutes=10))["status"], "healthy")

    def test_batch_rolls_back_on_exception(self):
        with patch("monitor.store.inspect", side_effect=[{
            "status":"passed","source_id":"a","event":"a","area":"","kind":"Alert",
            "sent":None,"expires":None,"references":[],"findings":[],
        }, RuntimeError("interrupted")]):
            with self.assertRaises(RuntimeError):
                self.store.record(NOW, [feature(), feature()])
        self.assertEqual(self.store.report()["records"], [])
        self.assertEqual(self.store.health()["status"], "waiting")

    def test_no_narrative_contact_or_untrusted_link_in_report(self):
        item = feature(description="unretained", instruction="unretained",
                       sender="unretained@example.org", areaDesc="unretained@example.org")
        item["id"] = "https://unretained.example"
        self.store.record(NOW, [item,update(sender="unretained@example.org")])
        self.assertNotIn("unretained", json.dumps(self.store.report()))

    def test_bounds_and_deletion_cascade(self):
        with patch("monitor.store.RETENTION_POLLS",2):
            self.store.record(NOW, [feature()])
            self.store.record(NOW, [update()])
            self.store.record(NOW+timedelta(days=8), [])
        with self.store.transaction() as q:
            self.assertEqual(q("SELECT count(*) AS n FROM observations").fetchone()["n"],1)
            self.assertEqual(q("SELECT count(*) AS n FROM revisions").fetchone()["n"],0)


class LocalTests(StorageContract, unittest.TestCase):
    def setUp(self):
        self.store = Store()
        self.addCleanup(self.store.close)

    def test_sqlite_persists_across_restart(self):
        with TemporaryDirectory() as directory:
            path = Path(directory)/"local.db"
            first = Store(path=path)
            first.record(NOW, [feature(), update()])
            first.close()
            second = Store(path=path)
            try:
                second.record(NOW,[feature()])
                self.assertEqual(second.report()["records"][0]["status"], "stale")
            finally:
                second.close()

    def test_report_window(self):
        self.store.record(NOW, [feature(str(i)) for i in range(501)])
        report = self.store.report()
        self.assertEqual(report["total"], 500)
        self.assertEqual(report["polls"][0]["checked"], 501)


@unittest.skipUnless(os.getenv("TEST_DATABASE_URL"), "Set TEST_DATABASE_URL to test PostgreSQL")
class PostgresTests(StorageContract, unittest.TestCase):
    def setUp(self):
        import psycopg
        from psycopg import sql
        url = os.environ["TEST_DATABASE_URL"]
        schema = "test_" + uuid4().hex
        conn = psycopg.connect(url, autocommit=True)
        self.addCleanup(conn.close)
        conn.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema)))
        self.addCleanup(conn.execute, sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(schema)))
        separator = "&" if "?" in url else "?"
        self.store = Store(url + separator + "options=-csearch_path%3D" + schema)
        self.addCleanup(self.store.close)
