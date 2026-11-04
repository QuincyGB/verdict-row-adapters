"""Shared mocked-transport fixtures — no network, no wallet, ever."""

from __future__ import annotations

import base64
import json

import httpx
import pytest

CHALLENGE = {
    "x402Version": 2,
    "resource": {
        "url": "https://stall-row-production.up.railway.app/v1/fleet-check",
        "description": "Fleet Check",
        "mimeType": "application/json",
    },
    "accepts": [
        {
            "scheme": "exact",
            "network": "eip155:8453",
            "amount": "100000",
            "asset": "0x833589fCD6eDb6E08f4c7C32D4f71b54bdA02913",
            "payTo": "0x097f9685D1e0752bF8B02d61E5Ce9be7eA0FBA7F",
            "maxTimeoutSeconds": 300,
            "extra": {"name": "USD Coin", "version": "2"},
        }
    ],
}

FLEET_CHECK_RESULT = {
    "checked_at": "2026-10-28T00:00:00Z",
    "resources": [
        {
            "url": "https://example.com/v1/thing",
            "origin": "https://example.com",
            "alive": True,
            "verdict": "DOWN",
            "defects": [{"code": "no_402", "detail": "route returned 200 unpaid"}],
        }
    ],
    "origins": [],
    "summary": {"resources": 1, "ok": 0, "degraded": 0, "down": 1, "origins": 0, "truncated": 0},
}


def challenge_response(challenge: dict | None = None) -> httpx.Response:
    encoded = base64.b64encode(json.dumps(challenge or CHALLENGE).encode()).decode()
    return httpx.Response(
        402,
        headers={"payment-required": encoded},
        json={"error": "payment required"},
    )


class Recorder:
    """MockTransport handler that replays queued responses and records requests."""

    def __init__(self, responses: list[httpx.Response]):
        self.responses = list(responses)
        self.requests: list[httpx.Request] = []

    def handler(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if not self.responses:
            raise AssertionError(f"unexpected extra request: {request.url}")
        response = self.responses.pop(0)
        response.request = request
        return response

    @property
    def transport(self) -> httpx.MockTransport:
        return httpx.MockTransport(self.handler)


def fake_signer(requirement: dict, challenge: dict) -> str:
    """A signer that signs nothing real — returns a canned header value."""
    assert requirement["payTo"] == CHALLENGE["accepts"][0]["payTo"]
    assert requirement["amount"] == "100000"
    return "fake-payment-header-value"


@pytest.fixture
def make_recorder():
    return Recorder
