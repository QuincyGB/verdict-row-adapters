"""Tests for the production-matched webhook verifier.

Includes an interop test against the production signing formula as
written in stall-row's recheck delivery code (deliver_change_event):
body = json.dumps(payload, sort_keys=True).encode(); signature =
"sha256=" + HMAC-SHA256(secret, body). If production changes its
scheme, this test is the tripwire — update the harness, never the
other way around.
"""

import hashlib
import hmac
import json
import shutil
import subprocess
from pathlib import Path

import pytest

from webhook import FIXTURES, TEST_SECRET, fixture_body, sign, verify

HERE = Path(__file__).parent


def production_signature(body: bytes, secret: str) -> str:
    """The literal production formula (stall-row recheck.py)."""
    digest = hmac.new(secret.encode("utf-8"), body, hashlib.sha256).hexdigest()
    return f"sha256={digest}"


def test_sign_matches_production_formula_byte_for_byte():
    for payload in FIXTURES:
        body = fixture_body(payload)
        assert sign(body, TEST_SECRET) == production_signature(body, TEST_SECRET)


def test_production_signed_delivery_verifies():
    seen = set()
    for payload in FIXTURES:
        body = json.dumps(payload, sort_keys=True).encode("utf-8")
        ok, why = verify(body, production_signature(body, TEST_SECRET),
                         payload["event_id"], TEST_SECRET, seen)
        assert ok, why


def test_tampered_body_rejected():
    payload = FIXTURES[0]
    body = fixture_body(payload)
    sig = sign(body, TEST_SECRET)
    tampered = body.replace(b'"seq": 41', b'"seq": 42')
    assert tampered != body
    ok, why = verify(tampered, sig, payload["event_id"], TEST_SECRET, set())
    assert not ok and why == "bad signature"


def test_wrong_secret_rejected():
    body = fixture_body(FIXTURES[0])
    ok, _ = verify(body, sign(body, "some-other-secret"),
                   FIXTURES[0]["event_id"], TEST_SECRET, set())
    assert not ok


def test_replay_rejected():
    body = fixture_body(FIXTURES[0])
    sig = sign(body, TEST_SECRET)
    seen = set()
    assert verify(body, sig, FIXTURES[0]["event_id"], TEST_SECRET, seen)[0]
    ok, why = verify(body, sig, FIXTURES[0]["event_id"], TEST_SECRET, seen)
    assert not ok and why == "replayed event_id"


def test_event_id_header_mismatch_rejected():
    body = fixture_body(FIXTURES[0])
    ok, why = verify(body, sign(body, TEST_SECRET), "evt_different",
                     TEST_SECRET, set())
    assert not ok and "does not match" in why


def test_malformed_header_rejected():
    body = fixture_body(FIXTURES[0])
    # The retired draft scheme's header format must NOT verify.
    ok, _ = verify(body, "t=1700000000,v1=abc", FIXTURES[0]["event_id"],
                   TEST_SECRET, set())
    assert not ok


@pytest.mark.skipif(shutil.which("node") is None, reason="node not available")
def test_javascript_verifier_agrees():
    out = subprocess.run(
        ["node", str(HERE / "verifier.mjs"), "--selftest"],
        capture_output=True, text=True, timeout=30,
    )
    assert out.returncode == 0, out.stderr
    js_sig = out.stdout.strip().rsplit("signature=", 1)[1]
    body = fixture_body(FIXTURES[0])
    assert js_sig == sign(body, TEST_SECRET)
