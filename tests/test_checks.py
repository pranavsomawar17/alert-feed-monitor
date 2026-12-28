from datetime import timedelta
import unittest

from monitor.checks import inspect, timestamp

NOW = timestamp("2026-04-15T10:00:00Z")


def feature(key="SIM-A", **overrides):
    props = {"id": key, "event": "Wind Advisory", "areaDesc": "North Valley",
             "sent": "2026-04-15T09:30:00Z", "expires": "2026-04-15T11:00:00Z",
             "messageType": "Alert", "references": []}
    props.update(overrides)
    return {"type": "Feature", "properties": props}


def update(key="SIM-B", kind="Update", **ref):
    parent = {"identifier": "SIM-A", "sender": "test-office", "sent": "2026-04-15T09:30:00Z"}
    parent.update(ref)
    return feature(key, messageType=kind, sent="2026-04-15T09:50:00Z", references=[parent])


class RuleTests(unittest.TestCase):
    def setUp(self):
        self.history = {}
        self.seen = set()

    def check(self, item, **kwargs):
        return inspect(item, NOW, self.history, self.seen, **kwargs)

    def test_normalized_valid_timestamp(self):
        result = self.check(feature(sent="2026-04-15T15:00:00+05:30"))
        self.assertEqual(result["status"], "passed")
        self.assertEqual(result["sent"], "2026-04-15T09:30:00Z")

    def test_identical_revision_is_duplicate_in_one_poll(self):
        self.check(feature())
        self.assertEqual(self.check(feature())["status"], "duplicate")

    def test_repeated_snapshot_is_expected_but_delivery_is_duplicate(self):
        self.check(feature())
        self.seen.clear()
        self.assertEqual(self.check(feature())["status"], "passed")
        self.seen.clear()
        self.assertEqual(self.check(feature(), delivery=True)["status"], "duplicate")

    def test_reused_id_conflict_does_not_replace_first(self):
        self.check(feature())
        self.assertEqual(self.check(feature(event="Flood Warning"))["status"], "malformed")
        self.assertEqual(self.check(feature())["status"], "duplicate")

    def test_expiry_is_inclusive_and_uses_observation_time(self):
        self.assertEqual(self.check(feature(expires="2026-04-15T10:00:00Z"))["status"], "stale")
        record = inspect(feature("SIM-B"), NOW+timedelta(hours=2), self.history, self.seen)
        self.assertEqual(record["status"], "stale")

    def test_reversed_and_future_times(self):
        for props in [{"sent":"2026-04-15T10:06:00Z"}, {"expires":"2026-04-15T09:30:00Z"}]:
            self.assertEqual(self.check(feature(**props))["status"], "malformed")

    def test_invalid_fields_are_reported_without_poisoning_history(self):
        for item in [None, [], {}, {"properties": 0}, feature(key=None), feature(key="../bad"),
                     feature(messageType=[]), feature(event=" "), feature(sent=None),
                     feature(expires="2030-02-29T00:00:00Z"), feature(sent="2026-04-15T09:00:00"),
                     feature(sent="2026-01-01T10:00:00+00:70"), feature(references="bad")]:
            with self.subTest(item=item):
                self.assertEqual(self.check(item)["status"], "malformed")
        self.assertEqual(self.history, {})

    def test_update_and_cancel_require_valid_references(self):
        for item in [feature(messageType="Update"), feature(messageType="Cancel"),
                     feature(messageType="Update",references=[None]), update(sender=""),
                     update(identifier="SIM-B"), update(identifier=None), update(sent="invalid"),
                     update(sent="2026-04-15T09:50:00Z"), update(sent="2026-04-15T09:51:00Z")]:
            self.assertEqual(self.check(item)["status"], "malformed")
        self.assertEqual(self.check(feature())["status"], "passed")

    def test_known_reference_conflict_does_not_supersede(self):
        self.check(feature())
        self.assertEqual(self.check(update(sent="2026-04-15T09:29:00Z"))["status"], "malformed")
        self.assertFalse(self.history["SIM-A"].superseded)

    def test_valid_cancel_and_multiple_reasons(self):
        self.check(feature())
        self.assertEqual(self.check(update(kind="Cancel"))["status"], "passed")
        late = self.check(feature())
        self.assertEqual(late["status"], "stale")
        self.assertEqual({f["category"] for f in late["findings"]}, {"stale", "duplicate"})

    def test_update_can_precede_original_in_active_snapshot(self):
        self.assertEqual(self.check(update())["status"], "passed")
        self.assertEqual(self.check(feature())["status"], "stale")
        self.assertEqual(len(self.check(feature())["findings"]), 2)

    def test_new_identifier_with_same_event_is_independent(self):
        self.check(feature())
        self.assertEqual(self.check(feature("SIM-B"))["status"], "passed")
