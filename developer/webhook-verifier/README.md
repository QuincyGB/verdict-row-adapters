# Webhook verifier — StallRow recheck change-webhooks

Verify the signed change-webhooks StallRow delivers for recheck
watches and self-serve webhook subscriptions (`recheck.changed`
events), in Python (`webhook.py`) or JavaScript (`verifier.mjs`).

**This is the production scheme**, read from StallRow's delivery code
on 2026-12-18. An earlier draft of this harness circulated with a
different, invented scheme (`X-VerdictRow-Signature: t=…,v1=…` with a
timestamp window) — production never sent that; do not use it.

## The scheme

- Header `X-Recheck-Signature: sha256=<hex>` — HMAC-SHA256 over the
  **raw request body bytes**, keyed with the secret you set when you
  registered the webhook. There is no fleet-wide key; your
  subscription secret is the key.
- Header `X-Recheck-Event-Id: <event_id>` mirrors the body's
  `event_id` field — reject on mismatch.
- Body: JSON serialized with sorted keys. Always verify against the
  raw bytes as received; re-serializing a parsed body can change the
  bytes and break valid signatures.
- No timestamp header, no freshness window. For replay protection,
  persist the event ids you have accepted and reject repeats
  (production retries on a bounded backoff, then dead-letters), and
  optionally track the per-watch `seq`.

## Usage

Python:

```python
from webhook import verify

ok, why = verify(raw_body_bytes,
                 request.headers["x-recheck-signature"],
                 request.headers["x-recheck-event-id"],
                 secret=MY_SUBSCRIPTION_SECRET,
                 seen=my_persisted_event_id_set)
```

JavaScript (Node ≥ 18):

```js
import { verify } from "./verifier.mjs";

const [ok, why] = verify(rawBodyBuffer,
                         req.headers["x-recheck-signature"],
                         req.headers["x-recheck-event-id"],
                         MY_SUBSCRIPTION_SECRET,
                         myPersistedEventIdSet);
```

## Tests

```sh
python3 -m pytest test_webhook.py   # includes production-formula interop
node verifier.mjs --selftest        # JS parity check
```

The bundled fixtures are signed with a clearly-labelled test secret.
Never use it — or any secret printed in documentation — for a real
subscription.
