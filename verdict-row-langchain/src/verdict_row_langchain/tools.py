"""LangChain tools for the Verdict Row fleet.

Thin wrappers over ``verdict_row_core.VerdictRowTools``: each tool is
a ``langchain_core`` ``StructuredTool`` with a pydantic args schema,
returning a JSON string (the fleet result, or a structured
``payment_required`` / ``upstream_error`` object — never a silent
failure). Payment is handled inside the core client by the signer
callback you supply; with no signer, a priced call returns the parsed
402 challenge so the agent can surface the exact price to its user.
"""

from __future__ import annotations

import json
from typing import Any

from langchain_core.tools import StructuredTool
from pydantic import BaseModel, Field

from verdict_row_core import (
    FEED_TOOL_NAME,
    FEED_TOOL_SPEC,
    PACK_TOOLS,
    TOOL_SPECS,
    VerdictRowClient,
    VerdictRowTools,
    build_args_model,
    get_pack_tool,
)


# -- Arg schemas ---------------------------------------------------------------


class FleetCheckArgs(BaseModel):
    urls: list[str] = Field(
        default_factory=list,
        description=(
            "Stall URLs and/or bare origins to sweep. A bare origin "
            "(e.g. https://my-stall.example.com) is expanded from its "
            "own /.well-known/x402; a full route URL is probed directly."
        ),
    )
    resources: list[str] | None = Field(
        default=None, description="Optional explicit resource URLs to probe."
    )
    origins: list[str] | None = Field(
        default=None, description="Optional explicit origins to expand and probe."
    )


class FleetCheckPackArgs(BaseModel):
    urls: list[str] = Field(
        default_factory=list,
        description="Stall URLs and/or bare origins in the pack's fixed fleet definition.",
    )
    resources: list[str] | None = Field(default=None, description="Explicit resource URLs.")
    origins: list[str] | None = Field(default=None, description="Explicit origins.")
    webhook_url: str | None = Field(
        default=None,
        description="Optional public URL that receives new-failure / recovery pushes.",
    )
    interval_s: int | None = Field(
        default=None, description="Seconds between automatic sweeps (300-86400, default 3600)."
    )


class FleetCheckPackStatusArgs(BaseModel):
    pack_id: str = Field(description="Pack id returned by fleet_check_pack (fcpack_...).")


class TokenVerdictArgs(BaseModel):
    address: str = Field(description="Token contract address (0x...).")
    chain: str | None = Field(
        default=None, description="Chain label: base | ethereum | solana (default base)."
    )


class RouteVerdictArgs(BaseModel):
    resource_url: str = Field(description="Full URL of the x402 resource to check.")


class ListGradeArgs(BaseModel):
    resource_url: str = Field(description="Full URL of the x402 resource to grade.")
    sample_output: Any = Field(
        default=None, description="Optional real response body from the endpoint."
    )


class CallRouteArgs(BaseModel):
    service: str = Field(
        description="Fleet service: stall-row | token-verdict | route-verdict | list-smith | lock-smith."
    )
    path: str = Field(description="Route path, e.g. /v1/pre-trade-guard.")
    body: dict = Field(default_factory=dict, description="JSON request body for the route.")


# -- Tool factory -----------------------------------------------------------------


def _dumps(result: dict) -> str:
    return json.dumps(result)


def get_legacy_tools(
    client: VerdictRowClient | None = None, **client_kwargs: Any
) -> list[StructuredTool]:
    """The pre-pack tool set (Fleet Check $0.10 / pack $5, ListSmith
    grade $0.10, generic call_route) — kept for backwards compatibility.

    These routes sit ABOVE the pack's $0.05 cap (or are generic), so
    they are not part of the pack surface returned by :func:`get_tools`.
    """
    tools_core = VerdictRowTools(client, **client_kwargs)

    def fleet_check(
        urls: list[str],
        resources: list[str] | None = None,
        origins: list[str] | None = None,
    ) -> str:
        return _dumps(
            tools_core.fleet_check(urls=urls, resources=resources, origins=origins)
        )

    def fleet_check_pack(
        urls: list[str],
        resources: list[str] | None = None,
        origins: list[str] | None = None,
        webhook_url: str | None = None,
        interval_s: int | None = None,
    ) -> str:
        return _dumps(
            tools_core.fleet_check_pack(
                urls=urls,
                resources=resources,
                origins=origins,
                webhook_url=webhook_url,
                interval_s=interval_s,
            )
        )

    def fleet_check_pack_status(pack_id: str) -> str:
        return _dumps(tools_core.fleet_check_pack_status(pack_id))

    def token_verdict(address: str, chain: str | None = None) -> str:
        return _dumps(tools_core.token_verdict(address, chain=chain))

    def route_verdict(resource_url: str) -> str:
        return _dumps(tools_core.route_verdict(resource_url))

    def list_grade(resource_url: str, sample_output: Any = None) -> str:
        return _dumps(
            tools_core.list_grade(resource_url, sample_output=sample_output)
        )

    def call_route(service: str, path: str, body: dict | None = None) -> str:
        return _dumps(tools_core.call_route(service, path, body or {}))

    return [
        StructuredTool.from_function(
            func=fleet_check,
            name="fleet_check",
            description=TOOL_SPECS["fleet_check"],
            args_schema=FleetCheckArgs,
        ),
        StructuredTool.from_function(
            func=fleet_check_pack,
            name="fleet_check_pack",
            description=TOOL_SPECS["fleet_check_pack"],
            args_schema=FleetCheckPackArgs,
        ),
        StructuredTool.from_function(
            func=fleet_check_pack_status,
            name="fleet_check_pack_status",
            description=TOOL_SPECS["fleet_check_pack_status"],
            args_schema=FleetCheckPackStatusArgs,
        ),
        StructuredTool.from_function(
            func=token_verdict,
            name="token_verdict",
            description=TOOL_SPECS["token_verdict"],
            args_schema=TokenVerdictArgs,
        ),
        StructuredTool.from_function(
            func=route_verdict,
            name="route_verdict",
            description=TOOL_SPECS["route_verdict"],
            args_schema=RouteVerdictArgs,
        ),
        StructuredTool.from_function(
            func=list_grade,
            name="list_grade",
            description=TOOL_SPECS["list_grade"],
            args_schema=ListGradeArgs,
        ),
        StructuredTool.from_function(
            func=call_route,
            name="call_route",
            description=TOOL_SPECS["call_route"],
            args_schema=CallRouteArgs,
        ),
    ]


# -- Pack tools (24 paid) + the free feed tool ---------------------------------


class RecheckFeedArgs(BaseModel):
    since_seq: int | None = Field(
        default=None,
        description="Resume cursor: records with seq > since_seq. Omit to resume from the tool's stored cursor.",
    )
    limit: int | None = Field(default=None, description="Max records to return.")
    watch_id: str | None = Field(default=None, description="Only records for this watch.")
    url: str | None = Field(default=None, description="Only records for this URL.")
    origin: str | None = Field(default=None, description="Only records for this origin.")
    pay_to: str | None = Field(default=None, description="Only records carrying this payTo.")
    route: str | None = Field(default=None, description="Only records for this route path.")


def _make_pack_tool(tools_core: VerdictRowTools, tool_def: dict) -> StructuredTool:
    name = tool_def["name"]
    args_model = build_args_model(name, tool_def["input_schema"])

    def _call(**kwargs: Any) -> str:
        return _dumps(tools_core.call_pack_tool(name, **kwargs))

    _call.__name__ = name
    return StructuredTool.from_function(
        func=_call,
        name=name,
        description=tool_def["description"],
        args_schema=args_model,
    )


def get_tools(
    client: VerdictRowClient | None = None, **client_kwargs: Any
) -> list[StructuredTool]:
    """Build the pack surface: 24 paid tools + the free feed tool.

    One ``StructuredTool`` per Item-4 pack tool — names, descriptions
    (price included) and arg schemas generated from the pack embedded
    in ``verdict-row-core``, so they cannot drift from the registry —
    plus ``stall_row_recheck_feed``, the FREE cursor-managed
    hash-chain feed tool. Payment is handled inside the core client
    by the signer callback you supply; with no signer, a priced call
    returns the parsed 402 challenge as structured JSON.

    Pass ``signer=...`` (and/or ``fleet_pass=...``, ``transport=...``)
    as client kwargs, or a pre-built ``VerdictRowClient``. The
    pre-pack Fleet Check / ListSmith tools live on as
    :func:`get_legacy_tools`.
    """
    tools_core = VerdictRowTools(client, **client_kwargs)
    tools = [_make_pack_tool(tools_core, tool_def) for tool_def in PACK_TOOLS]

    def stall_row_recheck_feed(
        since_seq: int | None = None,
        limit: int | None = None,
        watch_id: str | None = None,
        url: str | None = None,
        origin: str | None = None,
        pay_to: str | None = None,
        route: str | None = None,
    ) -> str:
        return _dumps(
            tools_core.recheck_feed(
                since_seq=since_seq,
                limit=limit,
                watch_id=watch_id,
                url=url,
                origin=origin,
                pay_to=pay_to,
                route=route,
            )
        )

    tools.append(
        StructuredTool.from_function(
            func=stall_row_recheck_feed,
            name=FEED_TOOL_NAME,
            description=FEED_TOOL_SPEC,
            args_schema=RecheckFeedArgs,
        )
    )
    return tools


__all__ = [
    "CallRouteArgs",
    "FleetCheckArgs",
    "FleetCheckPackArgs",
    "FleetCheckPackStatusArgs",
    "ListGradeArgs",
    "RecheckFeedArgs",
    "RouteVerdictArgs",
    "TokenVerdictArgs",
    "get_legacy_tools",
    "get_pack_tool",
    "get_tools",
]
