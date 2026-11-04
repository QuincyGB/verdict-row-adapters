"""Feed tool tests: cursor behaviour + hash-chain verification
against fixture chains built with the service's own chain rule."""

from __future__ import annotations

import json

import httpx
import pytest

from verdict_row_core import (
    FEED_GENESIS,
    FeedChainError,
    VerdictRowClient,
    VerdictRowTools,
    chain_hash,
    verify_page,
)

from conftest import Recorder


def make_envelope(seq: int, prev_hash: str, record: dict) -> dict:
    record_hash = chain_hash(prev_hash, record)
    return {
        "seq": seq,
        "record_id": "rec_" + record_hash[:24],
        "schema_version": 2,
        "prev_hash": prev_hash,
        "record_hash": record_hash,
        "record": record,
    }


def make_chain(count: int, start_seq: int = 1, prev_hash: str = FEED_GENESIS):
    envelopes = []
    link = prev_hash
    for i in range(count):
        env = make_envelope(
            start_seq + i, link, {"url": f"https://example.com/{start_seq + i}", "status": "CHANGED"}
        )
        envelopes.append(env)
        link = env["record_hash"]
    return envelopes


def feed_response(envelopes: list[dict], latest_seq: int, count: int) -> httpx.Response:
    text = "\n".join(json.dumps(env) for env in envelopes)
    return httpx.Response(
        200,
        text=text,
        headers={
            "X-Recheck-Feed-Latest-Seq": str(latest_seq),
            "X-Recheck-Feed-Count": str(count),
            "content-type": "application/x-ndjson",
        },
    )


def tools_for(recorder: Recorder) -> VerdictRowTools:
    return VerdictRowTools(VerdictRowClient(transport=recorder.transport))


# -- Cursor behaviour ------------------------------------------------------------


def test_feed_first_read_from_genesis_advances_cursor():
    chain = make_chain(3)
    recorder = Recorder([feed_response(chain, latest_seq=3, count=3)])
    tools = tools_for(recorder)
    result = tools.recheck_feed()
    assert result["format"] == "recheck-feed-v2"
    assert result["count"] == 3
    assert result["latest_seq"] == 3
    assert result["cursor"] == 3
    assert tools.feed_cursor.last_hash == chain[-1]["record_hash"]
    request = recorder.requests[0]
    assert request.method == "GET"
    assert "since_seq=0" in str(request.url)


def test_feed_resume_uses_stored_cursor_and_links_chain():
    chain = make_chain(5)
    recorder = Recorder(
        [feed_response(chain[:3], 5, 5), feed_response(chain[3:], 5, 5)]
    )
    tools = tools_for(recorder)
    first = tools.recheck_feed(limit=3)
    assert first["cursor"] == 3
    second = tools.recheck_feed()
    assert second["count"] == 2
    assert second["cursor"] == 5
    assert "since_seq=3" in str(recorder.requests[1].url)


def test_feed_explicit_since_seq_does_not_rely_on_cursor():
    chain = make_chain(2, start_seq=4, prev_hash=make_chain(3)[-1]["record_hash"])
    recorder = Recorder([feed_response(chain, latest_seq=5, count=5)])
    tools = tools_for(recorder)
    result = tools.recheck_feed(since_seq=3)
    assert result["count"] == 2
    assert result["cursor"] == 5


def test_feed_filtered_read_skips_contiguity_but_verifies_hashes():
    chain = make_chain(4)
    subset = [chain[0], chain[2]]  # seq gap is fine under a filter
    recorder = Recorder([feed_response(subset, latest_seq=4, count=4)])
    tools = tools_for(recorder)
    result = tools.recheck_feed(url="https://example.com/3")
    assert result["count"] == 2
    assert "url=https" in str(recorder.requests[0].url)


# -- Chain verification ------------------------------------------------------------


def test_feed_tampered_record_is_rejected():
    chain = make_chain(2)
    tampered = [dict(chain[0]), dict(chain[1])]
    tampered[1]["record"] = {"url": "https://evil.example.com", "status": "CHANGED"}
    recorder = Recorder([feed_response(tampered, latest_seq=2, count=2)])
    tools = tools_for(recorder)
    result = tools.recheck_feed()
    assert result["error"] == "feed_chain_error"
    # The cursor must NOT advance past unverified data.
    assert tools.feed_cursor.seq == 0


def test_feed_gap_in_unfiltered_walk_is_rejected():
    chain = make_chain(3)
    gapped = [chain[0], chain[2]]
    recorder = Recorder([feed_response(gapped, latest_seq=3, count=3)])
    tools = tools_for(recorder)
    result = tools.recheck_feed()
    assert result["error"] == "feed_chain_error"


def test_verify_page_raises_feed_chain_error_directly():
    chain = make_chain(1)
    bad = dict(chain[0])
    bad["record_hash"] = "0" * 64
    with pytest.raises(FeedChainError):
        verify_page([bad], contiguous=True, after_seq=0, prev_hash=None)
