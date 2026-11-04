"""x402 challenge parsing for verdict-row-core.

Adapted from the proven fleet client in ``~/workspace/verdict-row``
(``verdict_row/x402.py`` — same origins, route table and challenge
shape), with one deliberate change: this core never holds a private
key. Signing is delegated to a caller-supplied *signer callback* (see
``client.py``), so any framework, wallet or Fleet Pass setup can plug
in without this package ever seeing key material.
"""

from __future__ import annotations

import base64
import json
from typing import Any

import httpx

BASE_NETWORK = "eip155:8453"


class UpstreamError(Exception):
    """Non-payment failure from a fleet service (HTTP status + body)."""

    def __init__(self, status: int, detail: Any):
        super().__init__(f"verdict row request failed: HTTP {status}: {detail}")
        self.status = status
        self.detail = detail

    def structured(self) -> dict:
        return {"error": "upstream_error", "status": self.status, "detail": self.detail}


# Backwards-friendly alias matching the existing verdict-row package name.
VerdictRowError = UpstreamError


class PaymentRequired(Exception):
    """Structured 402: payment is demanded and was not (or could not be) made.

    Raised by the client when no signer callback is configured, when a
    paid retry still returns 402, or re-raised from a signer that
    declines. Carries the full parsed challenge so an agent (or a
    human) can inspect the exact price / payTo / network and decide.
    Never raised silently — ``structured()`` is the JSON-friendly form
    the framework tools return to an LLM.
    """

    def __init__(self, challenge: dict, reason: str):
        super().__init__(reason)
        self.challenge = challenge
        self.reason = reason

    def structured(self) -> dict:
        return {
            "error": "payment_required",
            "reason": self.reason,
            "x402Version": self.challenge.get("x402Version"),
            "resource": self.challenge.get("resource"),
            "accepts": self.challenge.get("accepts"),
            "extensions": self.challenge.get("extensions"),
            "hint": (
                "This Verdict Row route is priced per call in USDC on "
                "Base (x402) — see the accepts entry for the exact "
                "price. Configure a signer callback (or a Fleet Pass) "
                "on the client and retry, or settle this challenge "
                "with any x402 v2 client."
            ),
        }

    # Alias used by the tools layer / adapters.
    structured_error = structured


def parse_payment_required(response: httpx.Response) -> dict:
    """Parse the x402 v2 challenge from a 402 response.

    The challenge travels base64-encoded in the ``payment-required``
    header; some stacks also put it in the JSON body. Raises ValueError
    when neither carries a usable challenge.
    """
    header = response.headers.get("payment-required")
    if header:
        try:
            decoded = json.loads(base64.b64decode(header).decode("utf-8"))
            if isinstance(decoded, dict) and decoded.get("accepts"):
                return decoded
        except (ValueError, UnicodeDecodeError):
            pass
    try:
        body = response.json()
    except ValueError:
        body = None
    if isinstance(body, dict) and body.get("accepts"):
        return body
    raise ValueError("402 response carried no parseable x402 payment challenge")


def select_requirement(
    challenge: dict, network: str = BASE_NETWORK, scheme: str = "exact"
) -> dict:
    """Pick the accepts entry a Base EVM signer can settle."""
    for entry in challenge.get("accepts") or []:
        if entry.get("scheme") == scheme and entry.get("network") == network:
            return entry
    raise ValueError(
        f"challenge offers no {scheme} requirement on {network}: "
        f"{[(a.get('scheme'), a.get('network')) for a in challenge.get('accepts') or []]}"
    )


def decode_receipt(response: httpx.Response) -> dict | None:
    """Decode the base64 ``payment-response`` settlement receipt, if any."""
    raw = response.headers.get("payment-response")
    if not raw:
        return None
    try:
        return json.loads(base64.b64decode(raw).decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        return None


def encode_payment_header(payload: dict) -> str:
    return base64.b64encode(
        json.dumps(payload, separators=(",", ":")).encode("utf-8")
    ).decode("ascii")
