"""Core client + tools tests. All HTTP is mocked via httpx.MockTransport."""

from __future__ import annotations

import json

import httpx
import pytest

from verdict_row_core import (
    PaymentRequired,
    UpstreamError,
    VerdictRowClient,
    VerdictRowTools,
    split_urls,
)

from conftest import CHALLENGE, FLEET_CHECK_RESULT, Recorder, challenge_response, fake_signer


def ok(payload: dict) -> httpx.Response:
    return httpx.Response(200, json=payload)


def client_for(recorder: Recorder, **kwargs) -> VerdictRowClient:
    return VerdictRowClient(transport=recorder.transport, **kwargs)


# -- URL splitting -----------------------------------------------------------


def test_split_urls_separates_origins_from_resources():
    resources, origins = split_urls(
        ["https://a.example.com", "https://a.example.com/v1/verdict", "https://b.example.com/"]
    )
    assert origins == ["https://a.example.com", "https://b.example.com"]
    assert resources == ["https://a.example.com/v1/verdict"]


# -- 402 -> payment -> 200 -----------------------------------------------------


def test_fleet_check_paid_flow_retries_with_payment_header():
    recorder = Recorder([challenge_response(), ok(FLEET_CHECK_RESULT)])
    client = client_for(recorder, signer=fake_signer)
    result = client.fleet_check(urls=["https://example.com/v1/thing"])
    assert result["summary"]["down"] == 1
    assert result["resources"][0]["defects"][0]["code"] == "no_402"
    assert len(recorder.requests) == 2
    first, retry = recorder.requests
    assert "X-PAYMENT" not in first.headers
    assert retry.headers["X-PAYMENT"] == "fake-payment-header-value"
    # x402 v2 spelling the live fleet reads is sent alongside.
    assert retry.headers["PAYMENT-SIGNATURE"] == "fake-payment-header-value"
    body = json.loads(first.content)
    assert body == {"resources": ["https://example.com/v1/thing"]}


def test_token_verdict_paid_flow_via_tools_layer():
    recorder = Recorder(
        [challenge_response(), ok({"verdict": "CAUTION", "score": 55})]
    )
    tools = VerdictRowTools(client_for(recorder, signer=fake_signer))
    result = tools.token_verdict("0x833589fCD6eDb6E08f4c7C32D4f71b54bdA02913", chain="base")
    assert result["verdict"] == "CAUTION"
    assert str(recorder.requests[0].url).endswith("/v1/verdict")
    assert recorder.requests[1].headers["X-PAYMENT"] == "fake-payment-header-value"


def test_signer_may_return_payload_dict():
    def payload_signer(requirement, challenge):
        return {
            "x402Version": 2,
            "accepted": requirement,
            "payload": {"authorization": {"value": requirement["amount"]}, "signature": "0xsig"},
        }

    recorder = Recorder([challenge_response(), ok({"pack_id": "fcpack_1"})])
    client = client_for(recorder, signer=payload_signer)
    result = client.fleet_check_pack_status("fcpack_1")
    assert result["pack_id"] == "fcpack_1"
    header = recorder.requests[1].headers["X-PAYMENT"]
    import base64

    decoded = json.loads(base64.b64decode(header))
    assert decoded["payload"]["signature"] == "0xsig"


# -- No signer -> structured PaymentRequired -----------------------------------


def test_no_signer_raises_structured_payment_required():
    recorder = Recorder([challenge_response()])
    client = client_for(recorder)
    with pytest.raises(PaymentRequired) as excinfo:
        client.fleet_check(origins=["https://example.com"])
    structured = excinfo.value.structured()
    assert structured["error"] == "payment_required"
    assert structured["accepts"] == CHALLENGE["accepts"]
    assert len(recorder.requests) == 1  # never retries unpaid


def test_no_signer_tools_layer_returns_structured_dict():
    recorder = Recorder([challenge_response()])
    tools = VerdictRowTools(client_for(recorder))
    result = tools.route_verdict("https://example.com/v1/thing")
    assert result["error"] == "payment_required"
    assert result["accepts"][0]["amount"] == "100000"


def test_paid_retry_still_402_raises_payment_required():
    recorder = Recorder([challenge_response(), challenge_response()])
    client = client_for(recorder, signer=fake_signer)
    with pytest.raises(PaymentRequired):
        client.token_verdict("0xabc")
    assert len(recorder.requests) == 2


# -- Upstream errors -------------------------------------------------------------


def test_upstream_error_raises_and_tools_convert_it():
    recorder = Recorder([httpx.Response(500, json={"error": "boom"})])
    client = client_for(recorder, signer=fake_signer)
    with pytest.raises(UpstreamError) as excinfo:
        client.fleet_check(urls=["https://example.com/v1/thing"])
    assert excinfo.value.status == 500

    recorder2 = Recorder([httpx.Response(503, json={"error": "down"})])
    tools = VerdictRowTools(client_for(recorder2, signer=fake_signer))
    result = tools.fleet_check_pack_status("fcpack_x")
    assert result == {"error": "upstream_error", "status": 503, "detail": {"error": "down"}}


def test_free_200_without_signer_needs_no_payment():
    recorder = Recorder([ok({"pack_id": "fcpack_1", "credits_remaining": 99})])
    tools = VerdictRowTools(client_for(recorder))
    result = tools.fleet_check_pack_status("fcpack_1")
    assert result["credits_remaining"] == 99
    assert len(recorder.requests) == 1


def test_call_route_generic_helper():
    recorder = Recorder([ok({"verdict": "PROCEED"})])
    tools = VerdictRowTools(client_for(recorder))
    result = tools.call_route("stall-row", "/v1/pre-trade-guard", {"pay_to": "0xabc"})
    assert result["verdict"] == "PROCEED"
    assert json.loads(recorder.requests[0].content) == {"pay_to": "0xabc"}
