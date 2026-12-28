"""Rules for NWS GeoJSON messages. All decisions use the supplied observation clock."""

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
import hashlib
import json
import re

ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.:-]{0,249}")
STAMP = re.compile(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d+)?(?:Z|[+-]\d\d:[0-5]\d)", re.ASCII)
KINDS = ("Alert", "Update", "Cancel")
CATEGORIES = ("malformed", "stale", "duplicate", "passed")


def timestamp(value):
    """Reject missing time zones and impossible dates instead of assuming local time."""
    if not isinstance(value, str) or not STAMP.fullmatch(value):
        return None
    try:
        return datetime.fromisoformat(value).astimezone(UTC)
    except (ValueError, OverflowError):
        return None


def iso(value):
    return value.astimezone(UTC).isoformat().replace("+00:00", "Z") if value else None


def identifier(value):
    return value if isinstance(value, str) and ID.fullmatch(value) else None


def label(value, limit):
    # Limit retained data to short public labels. Omit contact-like text.
    if not isinstance(value, str) or "@" in value or re.search(r"\d[\d() .+-]{8,}\d", value):
        return ""
    return " ".join(value.encode("utf-8", "replace").decode().replace("\0", "").split())[:limit]


@dataclass
class Revision:
    sent: str
    signature: str
    superseded: bool = False


def inspect(feature, observed, history, seen, *, delivery=False):
    """Check one item and advance trusted revision history in arrival order.

    'seen' spans just this snapshot. In a delivery log, an existing revision
    also denotes a repeated delivery across batches. History is per source.
    """
    props = feature.get("properties") if isinstance(feature, dict) else None
    props = props if isinstance(props, dict) else {}
    key = identifier(props.get("id"))
    kind = props.get("messageType")
    event = label(props.get("event"), 100)
    area = label(props.get("areaDesc"), 180)
    sent = timestamp(props.get("sent"))
    expires = timestamp(props.get("expires"))
    findings = []

    def flag(category, message):
        findings.append({"category": category, "message": message})

    if not isinstance(feature, dict) or feature.get("type") != "Feature":
        flag("malformed", "Expected a GeoJSON Feature.")
    if not key:
        flag("malformed", "Missing or invalid source identifier.")
    if not event:
        flag("malformed", "Missing or invalid event name.")
    if kind not in KINDS:
        flag("malformed", "Missing or unsupported message type.")
        kind = None
    if not sent or not expires:
        flag("malformed", "Sent and expiry timestamps must include a UTC offset.")
    if sent and sent - observed > timedelta(minutes=5):
        flag("malformed", "Sent time exceeds the observation clock by over five minutes.")
    if sent and expires and expires <= sent:
        flag("malformed", "Expiry is at or before the message was sent.")
    elif expires and expires <= observed:
        flag("stale", "The message had expired when it was observed.")

    refs = props.get("references", [])
    links = []
    if not isinstance(refs, list) or len(refs) > 100:
        flag("malformed", "References must be a list of at most 100 messages.")
    elif kind in ("Update", "Cancel") and not refs:
        flag("malformed", f"{kind} has no reference to a previous message.")
    else:
        for ref in refs:
            ref = ref if isinstance(ref, dict) else {}
            parent = identifier(ref.get("identifier"))
            prior_time = timestamp(ref.get("sent"))
            sender = ref.get("sender")
            if not parent or not prior_time or not isinstance(sender, str) or not sender.strip():
                flag("malformed", "A reference needs an identifier, sender and valid sent time.")
                break
            links.append({"id": parent, "sent": iso(prior_time)})
            if parent == key:
                flag("malformed", "The message references itself.")
                break
            if sent and prior_time >= sent:
                flag("malformed", "A reference must precede this message.")
                break
            known = history.get(parent)
            if known and known.sent != iso(prior_time):
                flag("malformed", "Reference time conflicts with the recorded revision.")
                break

    record = {
        "source_id": key, "event": event or "Unknown event", "area": area,
        "kind": kind, "sent": iso(sent), "expires": iso(expires), "references": links,
    }
    # Exclude changing observation metadata and unretained free text from identity.
    signature = hashlib.sha256(json.dumps(record, sort_keys=True).encode()).hexdigest()
    previous = history.get(key)
    if previous:
        if not previous.signature and previous.sent != iso(sent):
            flag("malformed", "Sent time conflicts with a previous reference.")
        elif previous.signature and previous.signature != signature:
            flag("malformed", "A source identifier was reused with different monitored fields.")
        elif previous.signature and (delivery or key in seen):
            flag("duplicate", "This revision has already been delivered.")
        if previous.superseded:
            flag("stale", "A later update or cancellation superseded this revision.")

    if key and not any(f["category"] == "malformed" for f in findings):
        seen.add(key)
        if not previous or not previous.signature:
            history[key] = Revision(iso(sent), signature, bool(previous and previous.superseded))
            if kind in ("Update", "Cancel"):
                for link in links:
                    # An active snapshot may omit ancestors. Remember these references
                    # so a late original can still be identified as superseded.
                    parent = history.setdefault(link["id"], Revision(link["sent"], ""))
                    parent.superseded = True

    record["findings"] = findings
    record["status"] = next((c for c in CATEGORIES if any(f["category"] == c for f in findings)), "passed")
    return record
