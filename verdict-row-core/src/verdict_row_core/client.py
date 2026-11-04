"""Framework-agnostic x402 client for the Verdict Row fleet.

Built ON the existing fleet client (``~/workspace/verdict-row``,
package ``verdict-row``): same service origins and route/price table,
same 402 challenge parsing. What changes for the framework adapters:

* **Pluggable signer callback** instead of a built-in wallet.
  ``signer(requirement, challenge)`` is called with the parsed,
  Base-selected payment requirement and the full challenge. It may
  return:

  - a ``str`` — used verbatim as the payment header value, sent as
    both ``X-PAYMENT`` (x402 v1 spelling, per the adapter brief) and
    ``PAYMENT-SIGNATURE`` (the x402 v2 header the live fleet reads);
  - a ``dict`` with a ``"headers"`` key — those headers are merged in;
  - any other ``dict`` / mapping of header names to values — merged in
    as headers; or a dict that looks like a payment payload (has
    ``payload``/``accepted``/``x402Version``) — base64-encoded and
    sent as the payment header.

  A real signer typically builds an EIP-3009
  TransferWithAuthorization (USDC on Base), signs it as EIP-712 typed
  data, and returns the base64 x402 payment payload — exactly what
  ``verdict_row.x402`` does internally; wrappers around that package
  make a one-line signer (see the root README).

* **No signer → structured failure, never a silent one.** A 402 with
  no signer raises :class:`PaymentRequired` carrying the parsed
  requirements.

* **One injectable transport.** All HTTP goes through a single
  ``httpx.Client``; pass ``transport=httpx.MockTransport(...)`` (or a
  pre-built ``http=`` client) and every call is mockable — the test
  suites for all three packages do exactly that and never touch the
  network or a wallet. (On hosts whose proxy environment httpx cannot
  parse, pass ``trust_env=False``.)
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from typing import Any
from urllib.parse import urlsplit

import httpx

from .x402 import (
    PaymentRequired,
    UpstreamError,
    decode_receipt,
    encode_payment_header,
    parse_payment_required,
    select_requirement,
)

SERVICES: dict[str, str] = {
    "token-verdict": "https://token-verdict-production.up.railway.app",
    "route-verdict": "https://route-verdict-production.up.railway.app",
    "list-smith": "https://list-smith-production.up.railway.app",
    "lock-smith": "https://lock-smith-production.up.railway.app",
    "stall-row": "https://stall-row-production.up.railway.app",
}

# (service, path) -> price in USDC micro-units, mirroring each service's
# /.well-known/x402 discovery document (verified unpaid 2026-10-28 for
# stall-row and token-verdict) and the verdict-row client's table.
ROUTES: dict[tuple[str, str], int] = {
    ("token-verdict", "/v1/verdict"): 20_000,
    ("token-verdict", "/v1/pre-trade"): 50_000,
    ("token-verdict", "/v1/batch-verdict"): 200_000,
    ("route-verdict", "/v1/check"): 50_000,
    ("list-smith", "/v1/grade"): 100_000,
    ("list-smith", "/v1/fix"): 500_000,
    ("lock-smith", "/v1/audit"): 500_000,
    ("stall-row", "/v1/fleet-check"): 100_000,
    ("stall-row", "/v1/fleet-check/pack"): 5_000_000,
    ("stall-row", "/v1/wallet-snapshot"): 5_000,
    ("stall-row", "/v1/allowance-audit"): 5_000,
    ("stall-row", "/v1/tx-decoder"): 2_000,
    ("stall-row", "/v1/gas-oracle"): 1_000,
    ("stall-row", "/v1/wallet-verdict"): 20_000,
    ("stall-row", "/v1/pre-trade-guard"): 5_000,
    # Remaining <= $0.05 pack routes (Item 4 pack, embedded in pack.py —
    # prices there are pinned to this table by the core test suite).
    ("stall-row", "/v1/grade-my-stall"): 5_000,
    ("stall-row", "/v1/receipt-verify"): 2_000,
    ("stall-row", "/v1/flagged-paytos"): 5_000,
    ("stall-row", "/v1/agent-card-verify"): 5_000,
    ("stall-row", "/v1/tube-search"): 10_000,
    ("stall-row", "/v1/page-to-markdown"): 10_000,
    ("stall-row", "/v1/repo-vitals"): 5_000,
    ("stall-row", "/v1/price-check"): 50_000,
    ("stall-row", "/v1/job-scout"): 50_000,
    ("stall-row", "/v1/sign-read"): 10_000,
    ("stall-row", "/v1/score-book"): 10_000,
    ("stall-row", "/v1/guard"): 10_000,
    ("stall-row", "/v1/physical"): 50_000,
    ("stall-row", "/v1/payto-pin/verify"): 10_000,
    ("stall-row", "/v1/index/changes"): 100_000,
    ("stall-row", "/v1/orchestrate"): 750_000,
    ("stall-row", "/v1/recheck"): 5_000,
    ("stall-row", "/v1/recheck/pack"): 1_000_000,
    ("stall-row", "/v1/fleet-pass"): 5_000_000,
}

PASS_HEADER = "X-Fleet-Pass"
PAYMENT_HEADERS = ("X-PAYMENT", "PAYMENT-SIGNATURE")

# signer(requirement, challenge) -> str | dict | Mapping[str, str]
Signer = Callable[[dict, dict], Any]


def _headers_from_signer_result(result: Any) -> dict[str, str]:
    if result is None:
        raise ValueError("signer callback returned None")
    if isinstance(result, str):
        return {name: result for name in PAYMENT_HEADERS}
    if isinstance(result, Mapping):
        if "headers" in result and isinstance(result["headers"], Mapping):
            return {str(k): str(v) for k, v in result["headers"].items()}
        if any(k in result for k in ("payload", "accepted", "x402Version")):
            encoded = encode_payment_header(dict(result))
            return {name: encoded for name in PAYMENT_HEADERS}
        # Plain header mapping.
        return {str(k): str(v) for k, v in result.items()}
    raise TypeError(f"unsupported signer return type: {type(result).__name__}")


def split_urls(urls: list[str] | None) -> tuple[list[str], list[str]]:
    """Split buyer-supplied URLs into (resources, origins).

    A bare origin (no path beyond ``/``) is an origin — the sweep
    expands it from its own ``/.well-known/x402``. Anything with a
    real path is a resource URL probed directly.
    """
    resources: list[str] = []
    origins: list[str] = []
    for raw in urls or []:
        url = str(raw).strip()
        if not url:
            continue
        parts = urlsplit(url)
        if parts.path in ("", "/") and not parts.query:
            origins.append(url.rstrip("/"))
        else:
            resources.append(url)
    return resources, origins


class VerdictRowClient:
    """Synchronous fleet client with pluggable x402 payment."""

    def __init__(
        self,
        signer: Signer | None = None,
        fleet_pass: str | None = None,
        base_urls: dict[str, str] | None = None,
        timeout: float = 60.0,
        transport: httpx.BaseTransport | None = None,
        http: httpx.Client | None = None,
        trust_env: bool = True,
    ):
        self.signer = signer
        self.fleet_pass = fleet_pass
        self.base_urls = dict(SERVICES)
        if base_urls:
            self.base_urls.update(base_urls)
        if http is not None:
            self._http = http
        else:
            self._http = httpx.Client(
                timeout=timeout, transport=transport, trust_env=trust_env
            )
        self.last_receipt: dict | None = None

    # -- core flow ---------------------------------------------------------

    def call_route(
        self,
        service: str,
        path: str,
        body: dict | None = None,
        *,
        use_pass: bool = True,
    ) -> dict:
        """Call any fleet route. Returns the service's JSON dict.

        402 flow: parse the challenge; with no signer raise
        :class:`PaymentRequired` (structured, parsed requirements
        attached); with a signer, build the payment header via the
        callback and retry exactly once. A second 402 raises
        :class:`PaymentRequired` again. Any other non-200 raises
        :class:`UpstreamError`.
        """
        if service not in self.base_urls:
            raise ValueError(f"unknown fleet service: {service!r}")
        if not path.startswith("/"):
            path = "/" + path
        url = self.base_urls[service].rstrip("/") + path
        body = body or {}
        headers: dict[str, str] = {}
        if use_pass and self.fleet_pass:
            headers[PASS_HEADER] = self.fleet_pass

        try:
            response = self._http.post(url, json=body, headers=headers)
        except httpx.HTTPError as exc:
            raise UpstreamError(0, f"transport error: {exc}") from exc
        if response.status_code == 200:
            self.last_receipt = decode_receipt(response)
            return _json_dict(response)
        if response.status_code != 402:
            raise UpstreamError(response.status_code, _safe_json(response))

        challenge = parse_payment_required(response)
        if self.signer is None:
            raise PaymentRequired(
                challenge,
                "endpoint requires x402 payment and no signer callback "
                "is configured on this client",
            )
        requirement = select_requirement(challenge)
        payment_headers = _headers_from_signer_result(
            self.signer(requirement, challenge)
        )
        try:
            paid = self._http.post(
                url, json=body, headers={**headers, **payment_headers}
            )
        except httpx.HTTPError as exc:
            raise UpstreamError(0, f"transport error on paid retry: {exc}") from exc
        if paid.status_code == 402:
            raise PaymentRequired(
                parse_payment_required(paid),
                "paid retry still returned 402 (payment rejected or expired)",
            )
        if paid.status_code != 200:
            raise UpstreamError(paid.status_code, _safe_json(paid))
        self.last_receipt = decode_receipt(paid)
        return _json_dict(paid)

    # Generic helper alias (the brief's name).
    call = call_route

    # -- Recheck feed v2 (free read) -----------------------------------------

    def get_feed_page(
        self,
        since_seq: int = 0,
        *,
        limit: int | None = None,
        watch_id: str | None = None,
        url: str | None = None,
        origin: str | None = None,
        pay_to: str | None = None,
        route: str | None = None,
    ) -> tuple[list[dict], dict]:
        """GET StallRow /v1/recheck/feed?v=2 — one page of envelopes.

        Free, read-only, never pays. Returns ``(envelopes, headers)``
        where envelopes are the normalized dicts from
        :func:`verdict_row_core.feed.parse_envelope` and headers
        carries the chain head (``latest_seq`` / ``earliest_seq`` /
        ``feed_count``) from the X-Recheck-Feed-* response headers.
        Chain verification lives in the tools layer (feed.py).
        """
        from .feed import parse_envelope

        params: dict[str, Any] = {"v": "2", "since_seq": since_seq}
        if limit is not None:
            params["limit"] = limit
        if watch_id:
            params["watch_id"] = watch_id
        if url:
            params["url"] = url
        if origin:
            params["origin"] = origin
        if pay_to:
            params["pay_to"] = pay_to
        if route:
            params["route"] = route
        feed_url = self.base_urls["stall-row"].rstrip("/") + "/v1/recheck/feed"
        try:
            response = self._http.get(feed_url, params=params)
        except httpx.HTTPError as exc:
            raise UpstreamError(0, f"transport error: {exc}") from exc
        if response.status_code != 200:
            raise UpstreamError(response.status_code, _safe_json(response))
        envelopes = [
            parse_envelope(line)
            for line in response.text.splitlines()
            if line.strip()
        ]

        def _int_header(name: str) -> int | None:
            raw = response.headers.get(name)
            return int(raw) if raw is not None else None

        headers = {
            "latest_seq": _int_header("X-Recheck-Feed-Latest-Seq"),
            "earliest_seq": _int_header("X-Recheck-Feed-Earliest-Seq"),
            "feed_count": _int_header("X-Recheck-Feed-Count"),
        }
        return envelopes, headers

    # -- Fleet Check (StallRow) ---------------------------------------------

    def fleet_check(
        self,
        urls: list[str] | None = None,
        *,
        resources: list[str] | None = None,
        origins: list[str] | None = None,
    ) -> dict:
        """POST /v1/fleet-check ($0.10) — one sweep of the buyer's stalls.

        ``urls`` is the convenience form: bare origins are expanded
        from their ``/.well-known/x402``, full route URLs are probed
        directly. Returns the per-route OK / DEGRADED / DOWN table
        with the defect named per broken route.
        """
        res, org = split_urls(urls)
        body: dict[str, Any] = {}
        merged_res = res + [str(u) for u in (resources or [])]
        merged_org = org + [str(u).rstrip("/") for u in (origins or [])]
        if merged_res:
            body["resources"] = merged_res
        if merged_org:
            body["origins"] = merged_org
        if not body:
            raise ValueError("fleet_check needs at least one URL or origin")
        return self.call_route("stall-row", "/v1/fleet-check", body)

    def fleet_check_pack(
        self,
        urls: list[str] | None = None,
        *,
        resources: list[str] | None = None,
        origins: list[str] | None = None,
        webhook_url: str | None = None,
        email: str | None = None,
        heartbeat: bool | None = None,
        interval_s: int | None = None,
    ) -> dict:
        """POST /v1/fleet-check/pack ($5) — 100 sweeps of one fixed fleet."""
        res, org = split_urls(urls)
        body: dict[str, Any] = {}
        merged_res = res + [str(u) for u in (resources or [])]
        merged_org = org + [str(u).rstrip("/") for u in (origins or [])]
        if merged_res:
            body["resources"] = merged_res
        if merged_org:
            body["origins"] = merged_org
        if not body:
            raise ValueError("fleet_check_pack needs at least one URL or origin")
        if webhook_url:
            body["webhook_url"] = webhook_url
        if email:
            body["email"] = email
        if heartbeat is not None:
            body["heartbeat"] = heartbeat
        if interval_s is not None:
            body["interval_s"] = interval_s
        return self.call_route(
            "stall-row", "/v1/fleet-check/pack", body, use_pass=False
        )

    def fleet_check_pack_status(self, pack_id: str) -> dict:
        """POST /v1/fleet-check/status — free read of a pack's latest sweep."""
        return self.call_route(
            "stall-row", "/v1/fleet-check/status", {"pack_id": pack_id}
        )

    def fleet_check_run(self, pack_id: str) -> dict:
        """POST /v1/fleet-check/run — run one pack sweep now (1 credit)."""
        return self.call_route(
            "stall-row", "/v1/fleet-check/run", {"pack_id": pack_id}
        )

    # -- Verdict routes --------------------------------------------------------

    def token_verdict(self, address: str, chain: str | None = None) -> dict:
        """POST Token Verdict /v1/verdict ($0.02) — SOLID/CAUTION/DANGER."""
        body: dict[str, Any] = {"address": address}
        if chain:
            body["chain"] = chain
        return self.call_route("token-verdict", "/v1/verdict", body)

    def route_verdict(self, resource_url: str) -> dict:
        """POST RouteVerdict /v1/check ($0.05) — is this x402 endpoint payable and sane?"""
        return self.call_route(
            "route-verdict", "/v1/check", {"resource_url": resource_url}
        )

    # Alias matching the underlying service's own naming.
    route_check = route_verdict

    def list_grade(
        self, resource_url: str, sample_output: Any = None
    ) -> dict:
        """POST ListSmith /v1/grade ($0.10) — grade a Bazaar-style listing."""
        body: dict[str, Any] = {"resource_url": resource_url}
        if sample_output is not None:
            body["sample_output"] = sample_output
        return self.call_route("list-smith", "/v1/grade", body)

    def list_fix(
        self,
        resource_url: str,
        sample_output: Any,
        name: str | None = None,
        category: str | None = None,
    ) -> dict:
        """POST ListSmith /v1/fix ($0.50) — corrected listing package."""
        body: dict[str, Any] = {
            "resource_url": resource_url,
            "sample_output": sample_output,
        }
        if name:
            body["name"] = name
        if category:
            body["category"] = category
        return self.call_route("list-smith", "/v1/fix", body)


def _json_dict(response: httpx.Response) -> dict:
    data = response.json()
    if isinstance(data, dict):
        return data
    return {"result": data}


def _safe_json(response: httpx.Response) -> Any:
    try:
        return response.json()
    except ValueError:
        return response.text[:500]


__all__ = [
    "PAYMENT_HEADERS",
    "ROUTES",
    "SERVICES",
    "Signer",
    "VerdictRowClient",
    "split_urls",
]
