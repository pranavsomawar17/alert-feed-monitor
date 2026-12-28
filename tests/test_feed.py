from http.client import IncompleteRead
import json
import unittest
from unittest.mock import patch
from urllib.error import HTTPError

from monitor import feed
from tests.test_checks import feature


class FeedTests(unittest.TestCase):
    def setUp(self):
        mock = patch("monitor.feed.build_opener")
        self.open = mock.start().return_value.open
        self.addCleanup(mock.stop)
        self.response = self.open.return_value.__enter__.return_value
        self.response.status = 200

    def test_official_geojson_request(self):
        self.response.read.return_value = json.dumps({
            "type":"FeatureCollection", "features":[feature()], "updated":"2026-04-15T04:00:00-06:00",
        }).encode()
        records, updated = feed.fetch()
        self.assertEqual(records, [feature()])
        self.assertEqual(updated, "2026-04-15T10:00:00Z")
        request = self.open.call_args.args[0]
        self.assertEqual(request.full_url, "https://api.weather.gov/alerts/active?area=CA")
        self.assertEqual(request.get_header("Accept"), "application/geo+json")
        self.assertIn("AlertIntegrity", request.get_header("User-agent"))
        self.assertEqual(self.open.call_args.kwargs["timeout"], 15)

    def test_empty_snapshot_is_valid(self):
        self.response.read.return_value = b'{"type":"FeatureCollection","features":[]}'
        self.assertEqual(feed.fetch(), ([],None))

    def test_incomplete_overlarge_and_invalid_responses(self):
        for raw in [b"[]", b"{}", b"<html>", b"x"*(feed.MAX_BYTES+1),
                    b'{"type":"FeatureCollection","features":null}',
                    b'{"type":"FeatureCollection","features":[],"pagination":{"next":"other"}}']:
            self.response.read.return_value = raw
            with self.assertRaises(feed.FeedError):
                feed.fetch()

    def test_error_bodies_and_credentials_are_not_echoed(self):
        for failure in (TimeoutError("internal"), IncompleteRead(b"internal"),
                        HTTPError("internal",429,"internal",{},None)):
            self.open.side_effect = failure
            with self.assertRaises(feed.FeedError) as caught:
                feed.fetch()
            self.assertNotIn("internal", str(caught.exception))
        self.assertIn("429", str(caught.exception))

    def test_redirect_is_not_followed(self):
        self.assertIsNone(feed.NoRedirect().redirect_request(None, None, 302, "", {}, "https://example.org"))
