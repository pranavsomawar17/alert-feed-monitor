"""Deterministic delivery replay. Never open or reset the live database."""

import json
from pathlib import Path

from .checks import timestamp
from .store import MAX_REPORT, Store

FIXTURE = Path(__file__).resolve().parents[1] / "tests" / "fixtures" / "alerts.json"


def replay(path=FIXTURE):
    batches = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(batches, list) or not 1 <= len(batches) <= MAX_REPORT:
        raise ValueError("Expected an array of 1 to 500 batches.")
    store = Store()
    previous = None
    size = 0
    try:
        for batch in batches:
            if not isinstance(batch, dict) or not isinstance(batch.get("features"), list):
                raise ValueError("Each batch needs a features array.")
            observed = timestamp(batch.get("observed_at"))
            if not observed or (previous and observed < previous):
                raise ValueError("Observation timestamps must be valid and non-decreasing.")
            size += len(batch["features"])
            if size > MAX_REPORT:
                raise ValueError(f"Replay is limited to {MAX_REPORT} observations.")
            store.record(observed, batch["features"], delivery=True)
            previous = observed
        return store.report(replay=True)
    finally:
        store.close()
