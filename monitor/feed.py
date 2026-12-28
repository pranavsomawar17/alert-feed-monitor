"""Read one fixed, public NWS active-alert snapshot. No user-provided URLs."""

import json
from http.client import HTTPException
from urllib.error import HTTPError
from urllib.request import HTTPRedirectHandler, Request, build_opener

from .checks import iso, timestamp

FEED_URL = "https://api.weather.gov/alerts/active?area=CA"
ALERT_ROOT = "https://api.weather.gov/alerts/"
MAX_BYTES = 8 * 1024 * 1024
MAX_ITEMS = 2000


class FeedError(Exception):
    """Only fixed, public error messages may be stored or displayed."""


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def fetch():
    request = Request(FEED_URL, headers={
        "User-Agent": "AlertIntegrity/1.0 (public alert quality monitor)",
        "Accept": "application/geo+json",
    })
    try:
        with build_opener(NoRedirect).open(request, timeout=15) as response:
            if response.status != 200:
                raise FeedError("Unexpected response status.")
            raw = response.read(MAX_BYTES + 1)
    except HTTPError as exc:
        exc.close()
        raise FeedError(f"NWS returned HTTP {exc.code}.") from None
    except (OSError, HTTPException):
        raise FeedError("Could not reach the NWS feed.") from None

    if len(raw) > MAX_BYTES:
        raise FeedError("NWS response exceeded the size limit.")
    try:
        data = json.loads(raw)
    except (ValueError, RecursionError):
        raise FeedError("NWS response was not valid JSON.") from None
    if not isinstance(data, dict) or data.get("type") != "FeatureCollection":
        raise FeedError("Expected a GeoJSON FeatureCollection.")
    items = data.get("features")
    if not isinstance(items, list) or len(items) > MAX_ITEMS:
        raise FeedError("Invalid or oversized feature list.")
    pagination = data.get("pagination") or {}
    if not isinstance(pagination, dict) or pagination.get("next"):
        raise FeedError("Incomplete snapshot. Pagination is unsupported.")
    return items, iso(timestamp(data.get("updated")))
