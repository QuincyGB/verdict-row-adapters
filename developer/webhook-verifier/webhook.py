"""Verify Verdict Row recheck change-webhook deliveries.

This is the production scheme used by StallRow's recheck change
webhooks (per-watch webhooks and self-serve subscriptions), read from
the production delivery code on 2026-12-18 — it replaces an earlier
draft harness whose scheme (a t=/v1= timestamped header) was never
what production sends. Do not use the draft; it verifies nothing real.

The scheme, exactly as delivered:

- Body: the event payload serialized as JSON with sorted keys
  (json.dumps(payload, sort_keys=True)), UTF-8. Verify against the
  RAW body bytes as received — never re-serialize a parsed body, or
  the bytes (and therefore the signature) may differ.
- Header `X-Recheck-Signature: sha256=<hex>` where the hex is
  HMAC-SHA256 over the raw body, keyed with YOUR subscription secret
  (the secret you set when registering the webhook — there is no
  fleet-wide key).
- Header `X-Recheck-Event-Id: <event_id>` mirrors the body's
  "event_id" field; a mismatch is a forgery/corruption signal.
- There is NO timestamp header and no freshness window in the scheme.
  Replay defence is event-id deduplication on your side (keep seen
  ids at least as long as deliveries can retry — production retries
  on a bounded backoff and then dead-letters), plus the payload's
  monotonically increasing "seq" per watch if you track it.

TEST_SECRET below signs only the bundled fixtures. Never use it (or
any secret printed in documentation) for a real subscription.
"""

import hashlib
import hmac
import json

TEST_SECRET = "test-secret-only-not-production"

SIGNATURE_HEADER = "x-recheck-signature"
EVENT_ID_HEADER = "x-recheck-event-id"


def sign(body: bytes, secret: str = TEST_SECRET) -> str:
    """The X-Recheck-Signature header value for a raw body."""
    mac = hmac.new(secret.encode("utf-8"), body, hashlib.sha256).hexdigest()
    return f"sha256={mac}"


def verify(body: bytes, signature_header: str, event_id_header: str,
           secret: str = TEST_SECRET, seen: set | None = None):
    """Verify one delivery. Returns (ok, reason).

    `seen` is your durable set of already-accepted event ids; pass
    the same set across calls (persist it) for replay protection.
    """
    if not signature_header or not signature_header.startswith("sha256="):
        return False, "missing or malformed X-Recheck-Signature header"
    expected = sign(body, secret)
    if not hmac.compare_digest(signature_header, expected):
        return False, "bad signature"
    try:
        payload = json.loads(body)
    except Exception:
        return False, "body is not valid JSON"
    event_id = payload.get("event_id")
    if not event_id:
        return False, "payload carries no event_id"
    if event_id_header and event_id_header != event_id:
        return False, "X-Recheck-Event-Id does not match payload event_id"
    if seen is not None:
        if event_id in seen:
            return False, "replayed event_id"
        seen.add(event_id)
    return True, "ok"


def fixture_body(payload: dict) -> bytes:
    """Serialize a payload exactly as production does before signing."""
    return json.dumps(payload, sort_keys=True).encode("utf-8")


# Production-shaped fixtures (change_event_payload in stall-row's
# recheck service): a CHANGED event for a watched resource.
FIXTURES = [
    {
        "event_id": "evt_9f2c1a7b",
        "event": "recheck.changed",
        "seq": 41,
        "record_id": "rec_9f2c1a7b",
        "record_hash": "0" * 64,
        "watch_id": "watch_example",
        "url": "https://token-verdict.verdictrow.com/v1/verdict",
        "checked_at": "2026-12-18T00:00:00Z",
        "field_changes": [
            {"field": "pay_to", "before": "0xaaa", "after": "0xbbb",
             "detail": "pay_to changed: 0xaaa -> 0xbbb."}
        ],
        "record": {"status": "CHANGED"},
    },
    {
        "event_id": "evt_9f2c1a7c",
        "event": "recheck.changed",
        "seq": 42,
        "record_id": "rec_9f2c1a7c",
        "record_hash": "1" * 64,
        "watch_id": "watch_example",
        "url": "https://token-verdict.verdictrow.com/v1/verdict",
        "checked_at": "2026-12-18T01:00:00Z",
        "field_changes": [],
        "record": {"status": "CHANGED"},
    },
]
