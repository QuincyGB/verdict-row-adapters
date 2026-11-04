"""Framework-agnostic tools layer over :class:`VerdictRowClient`.

Every tool returns a plain JSON-serialisable ``dict`` and never
leaks an exception for the two expected failure modes:

* payment demanded but not made → the structured
  ``PaymentRequired.structured()`` dict (``{"error": "payment_required",
  "accepts": [...], ...}``), so an LLM can tell the user the exact
  price and payTo instead of failing silently;
* upstream / transport failure → ``{"error": "upstream_error",
  "status": ..., "detail": ...}``.

Framework adapters (LangChain, CrewAI) wrap these functions and only
add their own schema / tool plumbing.
"""

from __future__ import annotations

from typing import Any

from .client import VerdictRowClient
from .feed import FeedChainError, FeedCursor, verify_page
from .pack import PACK_ROUTES, PACK_TOOLS, get_pack_route
from .x402 import PaymentRequired, UpstreamError


def _guarded(fn) -> dict:
    try:
        return fn()
    except PaymentRequired as exc:
        return exc.structured()
    except FeedChainError as exc:
        return exc.structured()
    except UpstreamError as exc:
        return exc.structured()
    except ValueError as exc:
        return {"error": "invalid_request", "detail": str(exc)}


class VerdictRowTools:
    """The fleet's tools, bound to one client instance."""

    def __init__(self, client: VerdictRowClient | None = None, **client_kwargs):
        self.client = client or VerdictRowClient(**client_kwargs)
        #: Cursor for the free recheck-feed tool (advanced per read).
        self.feed_cursor = FeedCursor()

    # -- Item-4 pack tools (24 paid routes, <= $0.05) ------------------------

    def call_pack_tool(self, name: str, **kwargs: Any) -> dict:
        """Call one pack tool by its stable pack name.

        The route (stall + path) comes from the embedded pack, never
        from caller input; ``None``-valued arguments are dropped, the
        same convention as the hand-written route methods. Payment is
        handled inside the client (signer callback / Fleet Pass).
        """
        try:
            route = get_pack_route(name)
        except KeyError:
            return {"error": "invalid_request", "detail": f"unknown pack tool: {name!r}"}
        body = {key: value for key, value in kwargs.items() if value is not None}
        return _guarded(
            lambda: self.client.call_route(route["stall"], route["path"], body)
        )

    # -- Recheck feed (free, hash-chained, cursor-managed) -------------------

    def recheck_feed(
        self,
        since_seq: int | None = None,
        limit: int | None = None,
        watch_id: str | None = None,
        url: str | None = None,
        origin: str | None = None,
        pay_to: str | None = None,
        route: str | None = None,
    ) -> dict:
        """Read StallRow's recheck feed v2 (FREE — no payment).

        Cursor-managed: with no ``since_seq`` the read resumes from
        this instance's stored cursor and advances it past every
        envelope returned, so a polling loop just calls it again.
        Every envelope's hash is recomputed; unfiltered walks also
        verify seq continuity and prev_hash linkage (a tampered or
        dropped record returns a ``feed_chain_error`` dict instead of
        data). Mirrors stall-row-mcp's free ``stall_recheck_feed``.
        """

        def _read() -> dict:
            start = self.feed_cursor.seq if since_seq is None else since_seq
            link = self.feed_cursor.last_hash if since_seq is None else None
            envelopes, headers = self.client.get_feed_page(
                start,
                limit=limit,
                watch_id=watch_id,
                url=url,
                origin=origin,
                pay_to=pay_to,
                route=route,
            )
            filtered = any([watch_id, url, origin, pay_to, route])
            verify_page(
                envelopes,
                contiguous=not filtered,
                after_seq=start,
                prev_hash=link,
            )
            for envelope in envelopes:
                self.feed_cursor = FeedCursor(
                    seq=envelope["seq"], last_hash=envelope["record_hash"]
                )
            return {
                "format": "recheck-feed-v2",
                "count": len(envelopes),
                "records": envelopes,
                "latest_seq": headers["latest_seq"],
                "earliest_seq": headers["earliest_seq"],
                "feed_count": headers["feed_count"],
                "cursor": self.feed_cursor.seq,
            }

        return _guarded(_read)

    # -- Fleet Check ------------------------------------------------------

    def fleet_check(
        self,
        urls: list[str] | None = None,
        resources: list[str] | None = None,
        origins: list[str] | None = None,
    ) -> dict:
        """Sweep buyer-supplied stall URLs/origins; per-route OK/DEGRADED/DOWN."""
        return _guarded(
            lambda: self.client.fleet_check(urls, resources=resources, origins=origins)
        )

    def fleet_check_pack(
        self,
        urls: list[str] | None = None,
        resources: list[str] | None = None,
        origins: list[str] | None = None,
        webhook_url: str | None = None,
        interval_s: int | None = None,
    ) -> dict:
        """Buy a Fleet Check pack ($5, 100 sweeps of one fixed fleet)."""
        return _guarded(
            lambda: self.client.fleet_check_pack(
                urls,
                resources=resources,
                origins=origins,
                webhook_url=webhook_url,
                interval_s=interval_s,
            )
        )

    def fleet_check_pack_status(self, pack_id: str) -> dict:
        """Latest sweep table + credits for a Fleet Check pack (free read)."""
        return _guarded(lambda: self.client.fleet_check_pack_status(pack_id))

    # -- Verdict routes ------------------------------------------------------

    def token_verdict(self, address: str, chain: str | None = None) -> dict:
        """Token risk verdict: SOLID / CAUTION / DANGER with a 0–100 score."""
        return _guarded(lambda: self.client.token_verdict(address, chain=chain))

    def route_verdict(self, resource_url: str) -> dict:
        """Check one x402 endpoint: payable, sane, advertised-vs-charged terms."""
        return _guarded(lambda: self.client.route_verdict(resource_url))

    def list_grade(
        self, resource_url: str, sample_output: Any = None
    ) -> dict:
        """Grade a Bazaar-style listing for one x402 resource."""
        return _guarded(
            lambda: self.client.list_grade(resource_url, sample_output=sample_output)
        )

    # -- Generic --------------------------------------------------------------

    def call_route(self, service: str, path: str, body: dict | None = None) -> dict:
        """Call any Verdict Row route by service name + path."""
        return _guarded(lambda: self.client.call_route(service, path, body or {}))


#: The one free tool, kept clearly separate from the 24 paid pack tools.
FEED_TOOL_NAME = "stall_row_recheck_feed"
FEED_TOOL_SPEC = (
    "FREE — read StallRow's Recheck feed v2: the hash-chained, "
    "cursor-managed stream of recheck records (price / payTo / schema "
    "changes the fleet's patrol has observed). No payment. Call with "
    "no cursor to resume where this tool last stopped; every record's "
    "hash is verified, so a tampered or dropped record fails loudly "
    "instead of passing silently. Optional since_seq / limit / "
    "watch_id / url / origin / pay_to / route filters."
)
FEED_TOOL_SCHEMA: dict = {
    "type": "object",
    "properties": {
        "since_seq": {
            "type": "integer",
            "description": "Resume cursor: return records with seq > since_seq. Omit to resume from this tool's stored cursor.",
        },
        "limit": {"type": "integer", "description": "Max records to return."},
        "watch_id": {"type": "string", "description": "Only records for this watch."},
        "url": {"type": "string", "description": "Only records for this URL."},
        "origin": {"type": "string", "description": "Only records for this origin."},
        "pay_to": {"type": "string", "description": "Only records carrying this payTo."},
        "route": {"type": "string", "description": "Only records for this route path."},
    },
    "required": [],
}

#: Pack tool metadata shared by every adapter: name -> the pack's own
#: description (price + when-to-call text, straight from the registry).
PACK_TOOL_SPECS: dict[str, str] = {
    tool["name"]: tool["description"] for tool in PACK_TOOLS
}

#: Pack route index by tool name (stall, path, exact price).
PACK_ROUTE_INDEX: dict[str, dict] = {route["name"]: route for route in PACK_ROUTES}


# Tool metadata shared by every adapter: (name, short description).
TOOL_SPECS: dict[str, str] = {
    "fleet_check": (
        "Run a Fleet Check sweep ($0.10) over x402 stall URLs and/or "
        "origins. Returns a per-route OK / DEGRADED / DOWN table naming "
        "the defect on every broken route."
    ),
    "fleet_check_pack": (
        "Buy a Fleet Check pack ($5): 100 sweeps of one fixed fleet "
        "definition, 90 days, optional webhook for failures/recoveries."
    ),
    "fleet_check_pack_status": (
        "Read a Fleet Check pack's latest sweep table, diff and "
        "remaining credits (free). Needs the pack_id from fleet_check_pack."
    ),
    "token_verdict": (
        "Get a token risk verdict ($0.02): SOLID / CAUTION / DANGER "
        "with a 0-100 score and the signals behind it."
    ),
    "route_verdict": (
        "Check one x402 endpoint ($0.05): is it payable and sane, and "
        "do its live terms match what it advertises?"
    ),
    "list_grade": (
        "Grade a Bazaar-style listing ($0.10) for one x402 resource URL."
    ),
    "call_route": (
        "Call any Verdict Row fleet route generically by service name "
        "(stall-row, token-verdict, route-verdict, list-smith, "
        "lock-smith) and path, with a JSON body."
    ),
}
