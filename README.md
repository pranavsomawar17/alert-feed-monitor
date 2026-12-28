# AlertIntegrity

A Python quality monitor for public alert feeds. It checks how alert revisions arrive, records processing errors and shows when the source was last polled successfully.

**For data quality review only.** AlertIntegrity cannot confirm an emergency, issue warnings or provide safety advice. A failed check describes a message or its delivery. A passing result says nothing about conditions on the ground.

## Try the demo

Open [demo.html](demo.html) from your downloaded project folder in a browser. It includes the dashboard and checked synthetic results. No installation, credentials or network access are needed.

To run the dashboard with its API, use Python 3.11+ with SQLite 3.35+ from the repository root.

```bash
python3 -m monitor
```

Open [localhost:8000](http://127.0.0.1:8000). Stop with Ctrl+C. To change the port, use `python3 -m monitor serve --port 8080`.

After changing the dashboard, rules or fixture, run `python3 -m monitor export` and commit the updated demo. CI checks that it matches the generated output.

### What to look for

1. Click **Run replay** to step through 12 synthetic batches. All timestamps use the fixed observation clock in [alerts.json](tests/fixtures/alerts.json).
2. Select **Flagged** in the alert log. Open `SIM-1045` to see an update with no parent reference.
3. Search for `SIM-1007` with **All results** selected. The first delivery passed. A cancellation superseded it before another copy arrived. Open the later row to see both findings.
4. Check **Poll history** for processing counts. **Export JSON** downloads the entire visible report window, regardless of the table filter.

| Observations | Passed | Duplicate | Outdated | Malformed |
| ---: | ---: | ---: | ---: | ---: |
| 50 | 39 | 4 | 4 | 3 |

These are deterministic test results. Each observation has one primary status. All matching reasons are retained. The 11 flagged observations contain 12 findings.

## Monitor the official feed

The live source is the [US National Weather Service active alerts for California](https://api.weather.gov/alerts/active?area=CA). NWS [documents open access and user-agent requirements](https://www.weather.gov/documentation/services-web-api) and [permits third-party use of alert endpoints](https://www.weather.gov/documentation/services-web-alerts). No API key is needed. The collector requests GeoJSON with an application user agent and waits 120 seconds after each attempt. Run one polling process per database.

### Local SQLite

```bash
python3 -m monitor serve --live
```

This starts a background poller and the dashboard. By default, live observations persist in `monitor.sqlite3` in the working directory. To ingest once instead, run `python3 -m monitor poll`. It prints health JSON and exits with status 1 on failure. Space manual requests at least 30 seconds apart.

In live mode, open a row to follow its NWS source link. **Run replay** shows an isolated synthetic dataset while live ingestion continues. **Return to live** restores the stored feed. The dashboard refreshes live results every 30 seconds without triggering additional NWS requests.

### PostgreSQL with Docker Compose

Use Docker with Compose v2 or later. Run the password generator once, before starting a new database. It creates a private, ignored `.env` and refuses to overwrite an existing file. If you already use `.env`, add a randomly generated hex value for `POSTGRES_PASSWORD` there.

```bash
(umask 077 && python3 -c 'import secrets; open(".env", "x").write("POSTGRES_PASSWORD=" + secrets.token_hex(32) + "\n")')
docker compose up --build -d
docker compose ps
```

Open [the dashboard](http://127.0.0.1:8000). The app starts in live mode and initializes [the schema](db/schema.sql). PostgreSQL listens only on the Compose network. The development database uses its own named volume and a single owner role. Keep the generated password with the volume. Use `docker compose down` to stop the services and preserve observations.

For an existing PostgreSQL database, create a virtual environment and install the optional driver. Supply `DATABASE_URL` through your shell or a secret manager. The standalone process reads the environment directly. Compose reads `.env` automatically.

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
# Export DATABASE_URL for a dedicated database before starting the live monitor.
python -m monitor serve --live
```

Use a PostgreSQL connection URI and a role allowed to create tables and indexes in the target schema. A configured but unavailable database causes an error. The monitor never silently switches a failed PostgreSQL connection to SQLite.

## Rules and processing

[feed.py](monitor/feed.py) validates the response envelope. [checks.py](monitor/checks.py) checks features in arrival order. [store.py](monitor/store.py) commits poll metadata, observations and revision state together. [api.py](monitor/api.py) serves the read-only views. [replay.py](monitor/replay.py) runs the same checks in an isolated in-memory database.

| Result | Rule |
| --- | --- |
| Malformed | Invalid feature, identifier, event, message type or offset-aware time. Includes reversed expiry, sent times over five minutes ahead and conflicting reuse of an ID. |
| Malformed update | An Update or Cancel needs references with an identifier, sender and earlier timestamp. A self-reference or a time that contradicts known history fails. A missing local ancestor is allowed because an active feed can omit it. |
| Outdated | Expired at observation time, including the exact expiry instant, or superseded by an observed update or cancellation. The API calls this `stale`. |
| Duplicate | Same identifier and monitored revision delivered twice within one snapshot or across synthetic deliveries. A still-active revision in successive NWS polls is expected. |
| Passed | No configured check matched. |

The table lists the priority order. The comparison uses the source identifier, event, area label, type, sent and expiry times, and parent identifiers and times. A malformed record cannot overwrite accepted history. Live links use the fixed NWS origin and a validated source ID. Synthetic records have no official alert URL.

### Reproduce a failure from the terminal

```bash
python3 -m monitor replay
python3 -m monitor replay tests/fixtures/alerts.json --json
```

For a custom replay, pass a **synthetic** JSON file containing an array of batches in non-decreasing `observed_at` order. Each batch has an offset-aware timestamp and a `features` array of NWS-shaped GeoJSON features. Up to 500 observations and 500 batches are accepted. The following one-item log reproduces a missing reference.

```json
[
  {
    "observed_at": "2026-04-15T10:00:00Z",
    "features": [
      {
        "type": "Feature",
        "properties": {
          "id": "SIM-X",
          "event": "Wind Advisory",
          "messageType": "Update",
          "sent": "2026-04-15T09:55:00Z",
          "expires": "2026-04-15T11:00:00Z",
          "references": []
        }
      }
    ]
  }
]
```

## Read-only API

All times are UTC. The default server returns replay data. Use `serve --live` for stored NWS observations.

| GET | Response |
| --- | --- |
| `/api/report` | Source, health, primary counts, latest 500 observations and 24 most recent polls |
| `/api/alerts?status=stale` | Observations in that window. Optional filters are `passed`, `duplicate`, `stale` and `malformed`. |
| `/api/polls` | Recent poll timestamps, checks, flagged counts and sanitized errors |
| `/api/health` | Last attempt, last success, source update if supplied, storage and polling interval |
| `/api/replay` | Fresh replay of the built-in fixture with no live database writes |

Health returns HTTP 200 for `healthy` or `replay`, and 503 for `waiting`, `degraded` or `overdue`. A failed poll preserves the previous successful records. The live worker tracks consecutive feed, processing and storage failures in memory. The first failure marks health degraded, even if the database write fails. The count resets after a successful poll or a process restart. An empty, well-formed snapshot counts as success. After six minutes without a new success, a previously healthy feed becomes overdue. Health measures collection, independently of item quality. The activity chart covers up to 12 complete recent polls. The summary cards cover the observation window.

## Tests

```bash
python3 -m unittest discover -v
python3 -m monitor export
node tests/dashboard.test.cjs
```

The Python suite uses the standard library and mocked NWS responses. Node.js 18+ is only needed for the optional dashboard logic checks. They exercise search, pagination, row details, replay, history and escaping with DOM stubs.

The PostgreSQL tests skip unless `TEST_DATABASE_URL` is set. They create and remove uniquely named test schemas. Use a dedicated test database with permission to create schemas. To run them against the local Compose database after setup, use the following command.

```bash
docker compose run --rm app sh -c 'TEST_DATABASE_URL="$DATABASE_URL" python -m unittest discover -v'
```

[GitHub Actions](.github/workflows/tests.yml) runs the offline suite and an HTTP smoke test on Python 3.11 and 3.13, plus a separate PostgreSQL 16 job with a temporary password.

## Privacy and limitations

- The collector keeps public event and area labels, identifiers, revision times, findings and poll metadata. It omits raw payloads, sender contacts, descriptions, instructions and geometry. It does not log visitor IPs or search terms. Keep personal data out of custom fixtures.
- Local credentials and databases are ignored by Git. The demo export contains only the bundled synthetic dataset. Do not share a live export without reviewing it.
- This is a single-source, local review tool. The built-in HTTP server has no authentication or TLS. Keep it on loopback. The Compose setup is for local development.
- The collector accepts one snapshot up to 8 MiB and 2,000 features with a 15-second socket timeout. It rejects redirects and paginated snapshots. An unreachable or invalid feed is recorded as a failed attempt.
- Polling can miss short-lived revisions and cancellations. Checks use observed history and a subset of CAP fields. Similar wording under different IDs is not deduplicated. A valid response can still be incomplete or delayed.
- Live storage keeps up to 720 polls and seven days of recently seen revision history. After retention expires, prior revisions may be unknown. The monitor cannot establish message authenticity or detect every missing update.
