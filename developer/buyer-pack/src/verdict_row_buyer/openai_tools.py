"""OpenAI function schemas + an injected paid-call callable.

That is all this module contains. LangChain and CrewAI adapters already
exist in a separate Verdict Row adapters pack and are not re-implemented
or claimed as new here. AutoGen is not implemented. Fields, types and
enums come from captured discovery dated 2026-12-15
(discovery-fixture.json): pre_trade token_address, x402_check
resource_url, company_lookup query. No signing or keys: the caller
injects their own x402 paid-call function and pays for their own calls.
Re-read live discovery and the 402 challenge before paying.
"""
import json
from importlib import resources

FIXTURE = json.loads(resources.files(__package__).joinpath(
    "discovery-fixture.json").read_text(encoding="utf-8"))

_TOOLS = [("pre_trade", "token-verdict/v1/pre-trade"),
          ("x402_check", "route-verdict/v1/check"),
          ("company_lookup", "stall-row/v1/company-lookup")]

def _tool(name, route_key):
    r = FIXTURE["routes"][route_key]
    return {"name": name, "route_key": route_key, "route": r["resource"],
            "required": list(r["input"].get("required", [])),
            "properties": r["input"].get("properties", {}),
            "description": r["description"]}

TOOLS = [_tool(n, k) for n, k in _TOOLS]

def openai_schemas():
    """Schemas built from the captured input schemas, so enums and
    descriptions cannot drift from the fixture by hand-copying."""
    return [{"type": "function",
             "function": {"name": t["name"], "description": t["description"],
                          "parameters": {"type": "object",
                                         "properties": t["properties"],
                                         "required": list(t["required"]),
                                         "additionalProperties": False}}}
            for t in TOOLS]

def adapters():
    """Honest status, not pretend framework code."""
    return {"openai": {"status": "in this pack", "tools": [t["name"] for t in TOOLS]},
            "langchain": {"status": "already exists elsewhere; not in this pack, not new"},
            "crewai": {"status": "already exists elsewhere; not in this pack, not new"},
            "autogen": {"status": "not implemented"}}

def make_callable(tool, paid_call):
    """Validate against the captured schema before the injected paid call
    is ever reached: required present and non-empty, no unknown args,
    string types, null only where the schema allows it, enums enforced."""
    def call(**kw):
        unknown = sorted(set(kw) - set(tool["properties"]))
        if unknown:
            raise ValueError(f"unknown args for {tool['name']}: {unknown}")
        for name, value in kw.items():
            spec = tool["properties"][name]
            types = spec.get("type", "string")
            types = types if isinstance(types, list) else [types]
            if value is None:
                if "null" not in types:
                    raise ValueError(f"{name} may not be null")
                continue
            if "string" in types and (not isinstance(value, str) or not value.strip()):
                raise ValueError(f"{name} must be a non-empty string")
            if spec.get("enum") and value not in spec["enum"]:
                raise ValueError(f"{name} must be one of {spec['enum']}")
        missing = [r for r in tool["required"] if kw.get(r) is None]
        if missing:
            raise ValueError(f"missing required args: {missing}")
        return paid_call(tool["route"], kw)
    return call
