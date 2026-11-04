"""CrewAI tools for the Verdict Row fleet.

Follows CrewAI's documented custom-tool contract (subclass
``crewai.tools.BaseTool``, declare ``name`` / ``description`` / a
pydantic ``args_schema``, implement ``_run`` returning a string) — the
same pattern as the fleet's existing ``token-verdict-tools`` CrewAI
wrappers. Each tool wraps ``verdict_row_core.VerdictRowTools`` and
returns a JSON string: the fleet result, or a structured
``payment_required`` / ``upstream_error`` object. Payment is handled
inside the core client by the signer callback you supply; with no
signer, a priced call returns the parsed 402 challenge so the agent
can surface the exact price to its user.
"""

from __future__ import annotations

import json
from typing import Any

from crewai.tools import BaseTool
from pydantic import BaseModel, ConfigDict, Field

from verdict_row_core import (
    FEED_TOOL_NAME,
    FEED_TOOL_SPEC,
    PACK_TOOLS,
    TOOL_SPECS,
    VerdictRowClient,
    VerdictRowTools,
    build_args_model,
)


# -- Arg schemas (kept in lockstep with verdict-row-langchain) -------------------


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


# -- Tool base ---------------------------------------------------------------------


class _VerdictRowToolBase(BaseTool):
    """Shared client plumbing for the CrewAI Verdict Row tools."""

    model_config = ConfigDict(arbitrary_types_allowed=True)

    tools_core: Any = Field(
        default=None,
        exclude=True,
        description="Pre-built verdict_row_core.VerdictRowTools instance.",
    )
    client: Any = Field(
        default=None,
        exclude=True,
        description="Pre-built verdict_row_core.VerdictRowClient (used if tools_core is not set).",
    )

    def _tools(self) -> VerdictRowTools:
        if self.tools_core is not None:
            return self.tools_core
        return VerdictRowTools(self.client or VerdictRowClient())

    @staticmethod
    def _dumps(result: dict) -> str:
        return json.dumps(result)


# -- Tools ---------------------------------------------------------------------------


class FleetCheckTool(_VerdictRowToolBase):
    name: str = "fleet_check"
    description: str = TOOL_SPECS["fleet_check"]
    args_schema: type[FleetCheckArgs] = FleetCheckArgs

    def _run(
        self,
        urls: list[str] | None = None,
        resources: list[str] | None = None,
        origins: list[str] | None = None,
        **kwargs: Any,
    ) -> str:
        return self._dumps(
            self._tools().fleet_check(
                urls=urls or [], resources=resources, origins=origins
            )
        )


class FleetCheckPackTool(_VerdictRowToolBase):
    name: str = "fleet_check_pack"
    description: str = TOOL_SPECS["fleet_check_pack"]
    args_schema: type[FleetCheckPackArgs] = FleetCheckPackArgs

    def _run(
        self,
        urls: list[str] | None = None,
        resources: list[str] | None = None,
        origins: list[str] | None = None,
        webhook_url: str | None = None,
        interval_s: int | None = None,
        **kwargs: Any,
    ) -> str:
        return self._dumps(
            self._tools().fleet_check_pack(
                urls=urls or [],
                resources=resources,
                origins=origins,
                webhook_url=webhook_url,
                interval_s=interval_s,
            )
        )


class FleetCheckPackStatusTool(_VerdictRowToolBase):
    name: str = "fleet_check_pack_status"
    description: str = TOOL_SPECS["fleet_check_pack_status"]
    args_schema: type[FleetCheckPackStatusArgs] = FleetCheckPackStatusArgs

    def _run(self, pack_id: str, **kwargs: Any) -> str:
        return self._dumps(self._tools().fleet_check_pack_status(pack_id))


class TokenVerdictTool(_VerdictRowToolBase):
    name: str = "token_verdict"
    description: str = TOOL_SPECS["token_verdict"]
    args_schema: type[TokenVerdictArgs] = TokenVerdictArgs

    def _run(self, address: str, chain: str | None = None, **kwargs: Any) -> str:
        return self._dumps(self._tools().token_verdict(address, chain=chain))


class RouteVerdictTool(_VerdictRowToolBase):
    name: str = "route_verdict"
    description: str = TOOL_SPECS["route_verdict"]
    args_schema: type[RouteVerdictArgs] = RouteVerdictArgs

    def _run(self, resource_url: str, **kwargs: Any) -> str:
        return self._dumps(self._tools().route_verdict(resource_url))


class ListGradeTool(_VerdictRowToolBase):
    name: str = "list_grade"
    description: str = TOOL_SPECS["list_grade"]
    args_schema: type[ListGradeArgs] = ListGradeArgs

    def _run(
        self, resource_url: str, sample_output: Any = None, **kwargs: Any
    ) -> str:
        return self._dumps(
            self._tools().list_grade(resource_url, sample_output=sample_output)
        )


class CallRouteTool(_VerdictRowToolBase):
    name: str = "call_route"
    description: str = TOOL_SPECS["call_route"]
    args_schema: type[CallRouteArgs] = CallRouteArgs

    def _run(
        self, service: str, path: str, body: dict | None = None, **kwargs: Any
    ) -> str:
        return self._dumps(self._tools().call_route(service, path, body or {}))


def get_legacy_tools(
    client: VerdictRowClient | None = None, **client_kwargs: Any
) -> list[BaseTool]:
    """The pre-pack tool set (Fleet Check $0.10 / pack $5, ListSmith
    grade $0.10, generic call_route) — kept for backwards compatibility.

    These routes sit ABOVE the pack's $0.05 cap (or are generic), so
    they are not part of the pack surface returned by :func:`get_tools`.
    """
    tools_core = VerdictRowTools(client, **client_kwargs)
    classes = [
        FleetCheckTool,
        FleetCheckPackTool,
        FleetCheckPackStatusTool,
        TokenVerdictTool,
        RouteVerdictTool,
        ListGradeTool,
        CallRouteTool,
    ]
    return [cls(tools_core=tools_core) for cls in classes]


# -- Pack tools (24 paid) + the free feed tool ---------------------------------
#
# Generated from the pack embedded in verdict-row-core: one BaseTool
# subclass per pack tool, with the pack's own name, description (price
# included) and a pydantic args model built from the pack's schema —
# the surface cannot drift from the registry.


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


def _class_name(tool_name: str) -> str:
    return "".join(part.title() for part in tool_name.split("_")) + "Tool"


def _make_pack_tool_class(tool_def: dict) -> type[BaseTool]:
    name = tool_def["name"]
    model = build_args_model(name, tool_def["input_schema"])

    def _run(self, **kwargs: Any) -> str:
        return self._dumps(self._tools().call_pack_tool(name, **kwargs))

    return type(
        _class_name(name),
        (_VerdictRowToolBase,),
        {
            "__module__": __name__,
            "__annotations__": {
                "name": str,
                "description": str,
                "args_schema": type[BaseModel],
            },
            "name": name,
            "description": tool_def["description"],
            "args_schema": model,
            "_run": _run,
            "__doc__": f"CrewAI wrapper for the pack tool {name}.",
        },
    )


def _make_feed_tool_class() -> type[BaseTool]:
    def _run(self, **kwargs: Any) -> str:
        return self._dumps(self._tools().recheck_feed(**kwargs))

    return type(
        "StallRowRecheckFeedTool",
        (_VerdictRowToolBase,),
        {
            "__module__": __name__,
            "__annotations__": {
                "name": str,
                "description": str,
                "args_schema": type[BaseModel],
            },
            "name": FEED_TOOL_NAME,
            "description": FEED_TOOL_SPEC,
            "args_schema": RecheckFeedArgs,
            "_run": _run,
            "__doc__": "CrewAI wrapper for the free recheck-feed tool.",
        },
    )


#: Generated pack tool classes, in pack order (+ feed class last via get_tools).
PACK_TOOL_CLASSES: list[type[BaseTool]] = [
    _make_pack_tool_class(tool_def) for tool_def in PACK_TOOLS
]
FEED_TOOL_CLASS = _make_feed_tool_class()


def get_tools(
    client: VerdictRowClient | None = None, **client_kwargs: Any
) -> list[BaseTool]:
    """Build the pack surface: 24 paid tools + the free feed tool.

    Pass ``signer=...`` (and/or ``fleet_pass=...``, ``transport=...``)
    as client kwargs, or a pre-built ``VerdictRowClient``. Payment is
    handled inside the core client; with no signer a priced call
    returns the parsed 402 challenge as structured JSON. The pre-pack
    Fleet Check / ListSmith tools live on as :func:`get_legacy_tools`.
    """
    tools_core = VerdictRowTools(client, **client_kwargs)
    classes = [*PACK_TOOL_CLASSES, FEED_TOOL_CLASS]
    return [cls(tools_core=tools_core) for cls in classes]


__all__ = [
    "FEED_TOOL_CLASS",
    "PACK_TOOL_CLASSES",
    "CallRouteArgs",
    "CallRouteTool",
    "FleetCheckArgs",
    "FleetCheckPackArgs",
    "FleetCheckPackStatusArgs",
    "FleetCheckPackStatusTool",
    "FleetCheckPackTool",
    "FleetCheckTool",
    "ListGradeArgs",
    "ListGradeTool",
    "RecheckFeedArgs",
    "RouteVerdictArgs",
    "RouteVerdictTool",
    "TokenVerdictArgs",
    "TokenVerdictTool",
    "get_legacy_tools",
    "get_tools",
]
