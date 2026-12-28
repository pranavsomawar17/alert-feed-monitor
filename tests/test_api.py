from io import BytesIO, StringIO
import json
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from monitor.api import Handler, poll, route, worker
from monitor.feed import FeedError
from monitor.store import Store
from tests.test_checks import NOW, feature


class ApiTests(unittest.TestCase):
    def setUp(self):
        self.live = Store()
        self.addCleanup(self.live.close)

    def test_replay_endpoint_is_isolated(self):
        self.live.record(NOW,[feature("REAL-1")])
        code, _, body = route("/api/replay", self.live, live=True)
        self.assertEqual(code, 200)
        self.assertNotIn(b"REAL-1", body)
        self.assertEqual(self.live.report()["total"], 1)

    def test_filter_and_missing_paths(self):
        code, _, body = route("/api/alerts?status=duplicate")
        self.assertEqual(code, 200)
        self.assertEqual(len(json.loads(body)), 4)
        self.assertEqual(route("/api/alerts?status=invalid")[0], 400)
        self.assertEqual(route("/../../.env")[0],404)
        self.assertEqual(len(json.loads(route("/api/polls")[2])),12)

    def test_success_and_degraded_response(self):
        self.assertEqual(route("/api/health", self.live, True)[0], 503)
        with patch("monitor.api.feed.fetch",return_value=([feature()],None)):
            self.assertTrue(poll(self.live))
        self.assertEqual(route("/api/health", self.live, True)[0], 200)
        with patch("monitor.api.feed.fetch",side_effect=FeedError("Offline.")):
            self.assertFalse(poll(self.live))
        code, _, body = route("/api/health", self.live, True)
        self.assertEqual(code,503)
        self.assertIsNotNone(json.loads(body)["last_success"])
        report = json.loads(route("/api/report", self.live, True)[2])
        self.assertEqual(report["total"],1)
        self.assertEqual(report["mode"],"live")

    def test_http_handler_over_in_memory_transport(self):
        # Exercise actual HTTP request parsing and response headers without a network.
        for url in ["/", "/style.css", "/mark.svg", "/app.js", "/api/report", "/api/health"]:
            with self.subTest(url=url):
                request = BytesIO(f"GET {url} HTTP/1.0\r\n\r\n".encode())
                response = BytesIO()
                client = SimpleNamespace(makefile=lambda *a:request, sendall=response.write)
                Handler(client, ("127.0.0.1", 1), SimpleNamespace(store=None,live=False))
                headers, body = response.getvalue().split(b"\r\n\r\n",1)
                self.assertIn(b"200 OK",headers)
                self.assertIn(b"Content-Security-Policy:",headers)
                self.assertIn(f"Content-Length: {len(body)}".encode(),headers)
                self.assertTrue(body)

    def test_worker_reports_failures_and_recovers(self):
        stop = Mock()
        stop.is_set.side_effect = [False, False, False, False, True]
        outcomes = []

        def capture(_delay):
            status, _, body = route("/api/health", self.live, True)
            health = json.loads(body)
            report = json.loads(route("/api/report", self.live, True)[2])
            self.assertEqual(report["health"], health)
            outcomes.append((status, health))

        stop.wait.side_effect = capture
        record = self.live.record

        def save(*args, **kwargs):
            if len(outcomes) == 2:
                raise RuntimeError("sensitive connection details")
            record(*args, **kwargs)

        with patch("monitor.api.feed.fetch", side_effect=[
            ([], None), FeedError("Offline."), ([], None), ([], None)
        ]), patch.object(self.live, "record", side_effect=save), patch("sys.stderr", new_callable=StringIO) as log:
            worker(self.live, stop)
        self.assertEqual([code for code, _ in outcomes], [200, 503, 503, 200])
        self.assertEqual([h["consecutive_failures"] for _, h in outcomes], [0, 1, 2, 0])
        self.assertEqual(outcomes[2][1]["last_success"], outcomes[0][1]["last_success"])
        self.assertIn("worker", outcomes[2][1]["error"])
        self.assertIsNone(outcomes[3][1]["error"])
        self.assertIn("RuntimeError", log.getvalue())
        self.assertNotIn("sensitive", log.getvalue() + json.dumps(outcomes))

    def test_storage_error_body_is_sanitized(self):
        request = BytesIO(b"GET /api/report HTTP/1.0\r\n\r\n")
        response = BytesIO()
        client = SimpleNamespace(makefile=lambda *a:request, sendall=response.write)
        with patch.object(self.live, "report", side_effect=Exception("private details")):
            Handler(client, ("127.0.0.1", 1), SimpleNamespace(store=self.live,live=True))
        self.assertIn(b"503",response.getvalue())
        self.assertNotIn(b"private details",response.getvalue())
        health = json.loads(response.getvalue().split(b"\r\n\r\n", 1)[1])
        self.assertEqual(health["status"], "degraded")
        self.assertEqual(health["consecutive_failures"], 0)
