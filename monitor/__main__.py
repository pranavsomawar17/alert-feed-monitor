"""Run with python -m monitor [serve|poll|replay|export]."""

import argparse
import json
import os
from pathlib import Path
import sys

from .api import export_html, poll, serve
from .replay import FIXTURE, replay
from .store import Store


def main():
    parser = argparse.ArgumentParser(description="AlertIntegrity feed quality monitor")
    commands = parser.add_subparsers(dest="command")
    web = commands.add_parser("serve", help="Run the local dashboard (synthetic by default)")
    web.add_argument("--live", action="store_true", help="Poll NWS every two minutes")
    web.add_argument("--host", default="127.0.0.1")
    web.add_argument("--port", type=int, default=8000)
    run = commands.add_parser("replay", help="Inspect an isolated delivery log")
    run.add_argument("path", nargs="?", type=Path, default=FIXTURE)
    run.add_argument("--json", action="store_true", help="Print all records as JSON")
    commands.add_parser("poll", help="Fetch and persist one NWS snapshot")
    out = commands.add_parser("export", help="Create a standalone offline replay dashboard")
    out.add_argument("path", nargs="?", type=Path, default=Path("demo.html"))
    args = parser.parse_args()

    if args.command == "replay":
        try:
            report = replay(args.path)
        except (ValueError, OSError, RecursionError) as exc:
            parser.error(f"Cannot replay dataset: {exc}")
        if args.json:
            print(json.dumps(report, indent=2))
        else:
            print(f"{report['total']} observations | " + " | ".join(
                f"{count} {key}" for key, count in report["counts"].items()))
            for row in reversed(report["records"]):
                for finding in row["findings"]:
                    print(row["observed_at"], row["source_id"], finding["category"], finding["message"])
        return 0
    if args.command == "export":
        args.path.write_text(export_html(), encoding="utf-8")
        print(f"Offline demo written to {args.path}")
        return 0

    live = args.command == "poll" or getattr(args, "live", False)
    store = None
    if live:
        try:
            store = Store(os.getenv("DATABASE_URL"), path="monitor.sqlite3")
        except ImportError:
            parser.error("Install PostgreSQL support with python -m pip install -r requirements.txt")
        except Exception:
            parser.error("Cannot initialize storage. Check DATABASE_URL or the SQLite directory.")
    try:
        if args.command == "poll":
            ok = poll(store)
            print(json.dumps(store.health(), indent=2))
            return 0 if ok else 1
        serve(getattr(args, "host", "127.0.0.1"), getattr(args, "port", 8000), store, live)
    except OSError:
        parser.error("Cannot start the local service. Check the bind address and port.")
    except Exception:
        print("Monitor operation failed. Check storage and configuration.", file=sys.stderr)
        return 1
    finally:
        if store:
            store.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
