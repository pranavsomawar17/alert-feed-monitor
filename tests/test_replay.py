import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from monitor.api import export_html
from monitor.replay import replay


class ReplayTests(unittest.TestCase):
    def test_expected_totals_and_identical_runs(self):
        with patch.dict(os.environ, {"DATABASE_URL": "must-never-be-used-in-replay"}):
            first = replay()
            self.assertEqual(first, replay())
        self.assertEqual(first["counts"], {"passed":39, "duplicate":4, "stale":4, "malformed":3})
        self.assertEqual(first["total"], 50)
        self.assertEqual(first["health"]["status"], "replay")
        self.assertEqual(first["health"]["last_success"], "2026-04-15T10:45:00Z")
        self.assertTrue(all(row["url"] is None for row in first["records"]))
        self.assertEqual([r["source_id"] for r in first["records"] if r["status"]=="malformed"],
                         ["SIM-1045","SIM-1036","SIM-1018"])
        self.assertEqual(sum(batch["flagged"] for batch in first["polls"]), 11)

    def test_invalid_batch_and_reversed_clock_rejected(self):
        with TemporaryDirectory() as folder:
            path = Path(folder) / "invalid.json"
            item = {"observed_at":"2026-04-15T10:00:00Z", "features":[]}
            for bad in [[], {}, [None], [{"features":[]}], [dict(item,features={})],
                        [item, dict(item, observed_at="2026-04-15T09:59:00Z")],
                        [dict(item, features=[None]*501)]]:
                path.write_text(json.dumps(bad))
                with self.assertRaises(ValueError):
                    replay(path)

    def test_offline_html_contains_actual_results_without_remote_assets(self):
        page = export_html()
        self.assertIn("window.offlineReport=", page)
        self.assertIn('"total":50', page)
        self.assertNotIn('<script src=', page)
        self.assertNotIn('<link rel="stylesheet"', page)
        self.assertEqual(page, export_html())
