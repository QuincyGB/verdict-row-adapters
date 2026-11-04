"""Recheck feed v2: hash-chained envelopes + chain verification.

The chain rule is the service's own (StallRow
``app/services/recheck.py``, ``WatchStore.verify_chain``) — the same
rule the Inspector SDK (TypeScript) and stall-row-mcp surfaces use:

    record_hash = sha256(f"{prev_hash}\\n{canonical_json(record)}")
    canonical_json = json.dumps(record, sort_keys=True,
                                separators=(",", ":"))  # ensure_ascii
    record_id   = "rec_" + record_hash[:24]
    genesis prev_hash = "genesis"

Filters (origin / pay_to / route / url / watch_id) select a SUBSET of
the same chain — envelopes are served exactly as recorded, so seq
gaps under a filter are expected and are NOT a chain failure; the
per-envelope hash recomputation still applies to every envelope.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from typing import Any

FEED_GENESIS = "genesis"


class FeedChainError(Exception):
    """The feed's hash chain did not verify (tamper / drop / reorder)."""

    def structured(self) -> dict:
        return {"error": "feed_chain_error", "detail": str(self)}


@dataclass
class FeedCursor:
    """A resumable feed position: last seq seen + its record_hash.

    Persist the two scalars and hand them back to resume exactly
    where you stopped, with the chain link still checkable.
    """

    seq: int = 0
    last_hash: str | None = None


def canonical_record_json(record: Any) -> str:
    """Python's canonical dumps — exactly the service's chain input."""
    return json.dumps(record, sort_keys=True, separators=(",", ":"), ensure_ascii=True)


def chain_hash(prev_hash: str, record: dict) -> str:
    payload = f"{prev_hash}\n{canonical_record_json(record)}"
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def parse_envelope(line: str) -> dict:
    """One NDJSON feed line -> a normalized envelope dict."""
    data = json.loads(line)
    return {
        "seq": int(data["seq"]),
        "record_id": str(data["record_id"]),
        "schema_version": int(data["schema_version"]),
        "prev_hash": str(data["prev_hash"]),
        "record_hash": str(data["record_hash"]),
        "record": data["record"],
    }


def verify_envelope(envelope: dict) -> None:
    """Per-envelope checks that hold even in a filtered view."""
    expected = chain_hash(envelope["prev_hash"], envelope["record"])
    if envelope["record_hash"] != expected:
        raise FeedChainError(
            f"seq {envelope['seq']}: record_hash {envelope['record_hash']} does "
            f"not recompute from (prev_hash, record) — expected {expected}"
        )
    if envelope["record_id"] != "rec_" + envelope["record_hash"][:24]:
        raise FeedChainError(
            f"seq {envelope['seq']}: record_id {envelope['record_id']} does not "
            f"derive from record_hash {envelope['record_hash']}"
        )


def verify_page(
    envelopes: list[dict],
    *,
    contiguous: bool,
    after_seq: int | None = None,
    prev_hash: str | None = None,
) -> None:
    """Verify one page. Contiguous (unfiltered) walks also require
    seq stepping by exactly 1 and prev_hash linkage."""
    expected_seq = after_seq + 1 if (contiguous and after_seq) else None
    link = prev_hash
    for envelope in envelopes:
        verify_envelope(envelope)
        if contiguous:
            if expected_seq is not None and envelope["seq"] != expected_seq:
                raise FeedChainError(
                    f"gap in the feed chain: expected seq {expected_seq}, "
                    f"got seq {envelope['seq']}"
                )
            if link is not None and envelope["prev_hash"] != link:
                raise FeedChainError(
                    f"seq {envelope['seq']}: prev_hash {envelope['prev_hash']} "
                    f"does not link to the previous record_hash {link}"
                )
            expected_seq = envelope["seq"] + 1
            link = envelope["record_hash"]


__all__ = [
    "FEED_GENESIS",
    "FeedChainError",
    "FeedCursor",
    "canonical_record_json",
    "chain_hash",
    "parse_envelope",
    "verify_envelope",
    "verify_page",
]
