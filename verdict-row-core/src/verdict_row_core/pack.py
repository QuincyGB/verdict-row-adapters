"""The Item-4 function-calling schema pack, embedded verbatim.

``function-tools.json`` beside this module is a byte copy of the
fleet's canonical pack (generated from ``route_registry.json`` by the
fleet-checker's ``function_tools.py``; the same file the Inspector SDK
ships and verdictrow.com serves). It carries every fleet route priced
<= $0.05 — 24 tools — with names, descriptions (price included),
request schemas (Anthropic + OpenAI formats) and the route index
(stall, path, exact price in USDC atomic units).

Everything the framework adapters expose as *paid* tools is generated
from this pack, so names and prices can never drift from the
registry: the test suites pin the generated inventory against the
embedded pack itself.
"""

from __future__ import annotations

import json
from importlib import resources
from typing import Any

_PACK_TEXT = (
    resources.files("verdict_row_core")
    .joinpath("function-tools.json")
    .read_text(encoding="utf-8")
)

#: The full pack: route index + OpenAI tools + Anthropic tools.
FUNCTION_TOOLS_PACK: dict = json.loads(_PACK_TEXT)

#: One entry per paid tool: name, stall, path, resource, price fields.
PACK_ROUTES: list[dict] = FUNCTION_TOOLS_PACK["routes"]

#: Anthropic-format tool definitions (name, description, input_schema).
PACK_TOOLS: list[dict] = FUNCTION_TOOLS_PACK["anthropic"]

#: OpenAI-format tool definitions.
PACK_OPENAI_TOOLS: list[dict] = FUNCTION_TOOLS_PACK["openai"]

_ROUTES_BY_NAME = {route["name"]: route for route in PACK_ROUTES}
_TOOLS_BY_NAME = {tool["name"]: tool for tool in PACK_TOOLS}


def get_pack_route(name: str) -> dict:
    """The route-index entry for one pack tool (KeyError if unknown)."""
    return _ROUTES_BY_NAME[name]


def get_pack_tool(name: str) -> dict:
    """The Anthropic-format definition for one pack tool."""
    return _TOOLS_BY_NAME[name]


def pack_price_units(name: str) -> int:
    """Exact price of one pack tool in USDC atomic units."""
    return int(_ROUTES_BY_NAME[name]["amount_units_base"])


# -- JSON Schema -> pydantic args model -------------------------------------

_TYPE_MAP: dict[str, Any] = {
    "string": str,
    "integer": int,
    "number": float,
    "boolean": bool,
    "array": list,
    "object": dict,
}


def _annotation_for(prop: dict) -> Any:
    """Best-effort Python annotation for one JSON-schema property."""
    from typing import Optional

    raw_type = prop.get("type")
    nullable = False
    if isinstance(raw_type, list):
        non_null = [t for t in raw_type if t != "null"]
        nullable = len(non_null) != len(raw_type)
        raw_type = non_null[0] if non_null else "string"
    base = _TYPE_MAP.get(raw_type or "string", str)
    if raw_type == "array":
        item_type = _TYPE_MAP.get((prop.get("items") or {}).get("type"), Any)
        base = list[item_type]  # type: ignore[valid-type]
    if prop.get("enum") and raw_type == "string":
        base = str  # enum values ride in the field description
    return Optional[base] if nullable else base


def build_args_model(tool_name: str, input_schema: dict):
    """Build a pydantic model from a pack tool's JSON input schema.

    Required properties become required fields; optional properties
    default to the schema's ``default`` when one is declared, else
    ``None``. Enum choices and numeric bounds are carried in the field
    description / constraints where the schema states them, so the
    model an LLM sees stays faithful to the pack.
    """
    from pydantic import Field, create_model

    properties: dict = input_schema.get("properties") or {}
    required: set = set(input_schema.get("required") or [])
    fields: dict[str, Any] = {}
    for prop_name, prop in properties.items():
        prop = prop or {}
        annotation = _annotation_for(prop)
        description = prop.get("description")
        if prop.get("enum"):
            choices = ", ".join(str(v) for v in prop["enum"])
            description = (
                f"{description} One of: {choices}." if description else f"One of: {choices}."
            )
        kwargs: dict[str, Any] = {}
        if description:
            kwargs["description"] = description
        if prop.get("type") == "integer" or (
            isinstance(prop.get("type"), list) and "integer" in prop["type"]
        ):
            if "minimum" in prop:
                kwargs["ge"] = prop["minimum"]
            if "maximum" in prop:
                kwargs["le"] = prop["maximum"]
        if prop_name in required and "default" not in prop:
            fields[prop_name] = (annotation, Field(..., **kwargs))
        elif "default" in prop:
            fields[prop_name] = (annotation, Field(default=prop["default"], **kwargs))
        else:
            fields[prop_name] = (annotation, Field(default=None, **kwargs))
    model_name = "".join(part.title() for part in tool_name.split("_")) + "Args"
    return create_model(model_name, **fields)


__all__ = [
    "FUNCTION_TOOLS_PACK",
    "PACK_OPENAI_TOOLS",
    "PACK_ROUTES",
    "PACK_TOOLS",
    "build_args_model",
    "get_pack_route",
    "get_pack_tool",
    "pack_price_units",
]
