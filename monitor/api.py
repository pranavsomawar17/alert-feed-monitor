"""Read-only local dashboard, JSON API and the optional NWS polling loop."""

from datetime import UTC, datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import sys
from threading import Event, Thread
from urllib.parse import parse_qs, urlsplit

from . import feed
from .checks import CATEGORIES
from .replay import replay
from .store import POLL_SECONDS

STATIC = Path(__file__).parent / "static"
ASSETS = {
    "/": ("index.html", "text/html"),
    "/app.js": ("app.js", "text/javascript"),
    "/style.css": ("style.css", "text/css"),
    "/mark.svg": ("mark.svg", "image/svg+xml"),
}


def poll(store):
    """Do not persist request headers, upstream error bodies or network details."""
    try:
        items, updated = feed.fetch()
    except feed.FeedError as exc:
        store.record(datetime.now(UTC), [], error=str(exc))
        return False
    store.record(datetime.now(UTC), items, updated=updated)
    return True


def worker(store, stop):
    while not stop.is_set():
        try:
            success = poll(store)
        except Exception as exc:
            count = store.worker_result(False, unsaved=True)
            # Exception text can contain credentials or upstream payloads.
            print(f"Poll failed ({type(exc).__name__}). Consecutive failures: {count}.",
                  file=sys.stderr)
        else:
            store.worker_result(success)
        stop.wait(POLL_SECONDS)


def json_response(value, code=200):
    return code, "application/json", json.dumps(value, allow_nan=False).encode()


def route(target, store=None, live=False):
    """Dispatch only named assets and read-only APIs. No request supplies a feed URL."""
    url = urlsplit(target)
    path = url.path
    if path in ASSETS:
        filename, content_type = ASSETS[path]
        return 200, content_type, (STATIC / filename).read_bytes()
    if path == "/api/replay":
        return json_response(replay())
    if path == "/api/health":
        health = store.health() if live else replay()["health"]
        return json_response(health, 200 if health["status"] in ("healthy", "replay") else 503)
    if path not in ("/api/report", "/api/alerts", "/api/polls"):
        return json_response({"error": "Not found."}, 404)

    report = store.report() if live else replay()
    if path == "/api/report":
        return json_response(report)
    if path == "/api/polls":
        return json_response(report["polls"])
    params = parse_qs(url.query)
    status = params.get("status", [None])[0]
    if status is not None and status not in CATEGORIES:
        return json_response({"error": "Unknown status."}, 400)
    records = [r for r in report["records"] if not status or r["status"] == status]
    return json_response(records)


class Handler(BaseHTTPRequestHandler):
    server_version = "AlertIntegrity"
    sys_version = ""

    def log_message(self, *args):
        # Avoid retaining IP addresses or URL parameters in access logs.
        pass

    def do_GET(self):
        try:
            code, mime, data = route(self.path, self.server.store, self.server.live)
        except Exception:
            if self.server.live and self.path.partition("?")[0] in ("/api/health", "/api/report"):
                code, mime, data = json_response(self.server.store.unavailable_health(), 503)
            else:
                code, mime, data = json_response({"error": "Monitor data unavailable."}, 503)
        self.send_response(code)
        self.send_header("Content-Type", mime + "; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Content-Security-Policy", "default-src 'self'; base-uri 'none'; "
                         "frame-ancestors 'none'; form-action 'none'; object-src 'none'")
        self.end_headers()
        self.wfile.write(data)


def serve(host, port, store, live):
    with ThreadingHTTPServer((host, port), Handler) as server:
        server.store = store
        server.live = live
        stop = Event()
        if live:
            thread = Thread(target=worker, args=(store, stop), daemon=True)
            thread.start()
        mode = "NWS California" if live else "synthetic replay"
        print(f"Serving {mode} at http://{host}:{server.server_port}", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
        finally:
            stop.set()
            if live:
                thread.join(timeout=20)


def export_html():
    """A fully offline, shareable view. Only built-in synthetic data may be embedded."""
    page = (STATIC / "index.html").read_text(encoding="utf-8")
    css = (STATIC / "style.css").read_text(encoding="utf-8")
    js = (STATIC / "app.js").read_text(encoding="utf-8")
    data = json.dumps(replay(), separators=(",", ":")).replace("<", r"\u003c")
    page = page.replace('<link rel="stylesheet" href="/style.css">', f"<style>{css}</style>")
    page = page.replace('  <link rel="icon" href="/mark.svg">', "")
    return page.replace('<script src="/app.js" defer></script>',
                        f"<script>window.offlineReport={data};</script><script>{js}</script>")
