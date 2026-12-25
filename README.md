# Alert Feed Monitor

Early Python project for reviewing the quality of public emergency alert feeds.
It cannot issue alerts, verify emergencies or provide safety advice.

## Local setup

Open the extracted repository in your editor. Run `git log --oneline` to inspect
the scaffold. Optionally create a Python environment with `python3 -m venv .venv`.
There are no dependencies to install and no server to start.

## Limitations

The files contain planning notes only. No official feed has been selected,
no database is connected and no monitoring or automated tests run.
Keep credentials in a local .env file and use only synthetic test data.

## Planned layout

- `monitor/feed.py` and `monitor/checks.py` will read and review alert revisions.
- `monitor/api.py` will report source links, update times and feed health.
- `db/schema.sql` is reserved for PostgreSQL.
- `monitor/replay.py` will use synthetic events from `tests/fixtures/`.
- `tests/` lists future test cases as comments.
