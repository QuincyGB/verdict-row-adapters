"""Pack coverage tests: the paid surface is generated from the
embedded Item-4 pack and pinned to it — names, prices, stalls, paths
and schemas can never drift from the registry snapshot."""

from __future__ import annotations

import base64
import copy
import json

import httpx

from verdict_row_core import (
    FUNCTION_TOOLS_PACK,
    PACK_ROUTES,
    PACK_TOOLS,
    ROUTES,
    VerdictRowClient,
    VerdictRowTools,
    build_args_model,
    get_pack_tool,
    pack_price_units,
)

from conftest import CHALLENGE, Recorder


def challenge_for(amount: str) -> httpx.Response:
    challenge = copy.deepcopy(CHALLENGE)
    challenge["accepts"][0]["amount"] = amount
    encoded = base64.b64encode(json.dumps(challenge).encode()).decode()
    return httpx.Response(
        402, headers={"payment-required": encoded}, json={"error": "payment required"}
    )


def signer_for(amount: str):
    def _signer(requirement, challenge):
        assert requirement["amount"] == amount
        return "fake-payment-header-value"

    return _signer


# -- Inventory pinned to the embedded pack ------------------------------------


def test_pack_inventory_is_24_tools():
    assert FUNCTION_TOOLS_PACK["kind"] == "verdict-row-function-tools/v1"
    assert FUNCTION_TOOLS_PACK["tool_count"] == 24
    assert len(PACK_ROUTES) == 24
    assert len(PACK_TOOLS) == 24
    names = [route["name"] for route in PACK_ROUTES]
    assert len(set(names)) == 24
    assert sorted(names) == sorted(tool["name"] for tool in PACK_TOOLS)


def test_every_pack_price_at_or_under_cap_and_in_route_table():
    for route in PACK_ROUTES:
        units = int(route["amount_units_base"])
        assert 0 < units <= 50_000
        assert pack_price_units(route["name"]) == units
        # The client's own price table agrees with the pack.
        assert ROUTES[(route["stall"], route["path"])] == units
        # The price rides in the tool description an LLM reads.
        assert route["price_display"] in get_pack_tool(route["name"])["description"]
        assert route["amount_units_base"] in get_pack_tool(route["name"])["description"]


def test_pack_schemas_are_valid_object_schemas():
    for tool in PACK_TOOLS:
        schema = tool["input_schema"]
        assert schema["type"] == "object"
        properties = schema.get("properties") or {}
        for required in schema.get("required") or []:
            assert required in properties
        # The generated pydantic model accepts exactly the schema's fields.
        model = build_args_model(tool["name"], schema)
        assert set(model.model_fields) == set(properties)
        if not schema.get("required"):
            model()  # required-less tools construct empty
        # (tools with required fields are exercised via the invoke tests)


def test_build_args_model_required_fields():
    model = build_args_model("stall_row_recheck", get_pack_tool("stall_row_recheck")["input_schema"])
    instance = model(url="https://example.com/v1/x")
    assert instance.url == "https://example.com/v1/x"
    assert instance.pack_id is None


# -- Mocked paid invoke through the pack dispatch -------------------------------


def test_pack_tool_paid_flow_gas_oracle():
    recorder = Recorder(
        [challenge_for("1000"), httpx.Response(200, json={"gas_price_gwei": "0.05"})]
    )
    client = VerdictRowClient(transport=recorder.transport, signer=signer_for("1000"))
    tools = VerdictRowTools(client)
    result = tools.call_pack_tool("stall_row_gas_oracle")
    assert result == {"gas_price_gwei": "0.05"}
    assert len(recorder.requests) == 2
    assert str(recorder.requests[0].url).endswith("/v1/gas-oracle")
    assert recorder.requests[1].headers["X-PAYMENT"] == "fake-payment-header-value"


def test_pack_tool_routes_cross_stall_and_sends_body():
    recorder = Recorder(
        [challenge_for("20000"), httpx.Response(200, json={"verdict": "SOLID", "score": 88})]
    )
    client = VerdictRowClient(transport=recorder.transport, signer=signer_for("20000"))
    tools = VerdictRowTools(client)
    result = tools.call_pack_tool(
        "token_verdict_verdict", address="0xabc", chain=None
    )
    assert result["verdict"] == "SOLID"
    url = str(recorder.requests[0].url)
    assert url.startswith("https://token-verdict-production.up.railway.app")
    assert url.endswith("/v1/verdict")
    # None-valued optionals are dropped from the wire body.
    assert json.loads(recorder.requests[0].content) == {"address": "0xabc"}


def test_pack_tool_no_signer_returns_payment_required():
    recorder = Recorder([challenge_for("5000")])
    tools = VerdictRowTools(VerdictRowClient(transport=recorder.transport))
    result = tools.call_pack_tool("stall_row_recheck", url="https://example.com/v1/x")
    assert result["error"] == "payment_required"
    assert result["accepts"][0]["amount"] == "5000"


def test_pack_tool_unknown_name_is_structured_error():
    tools = VerdictRowTools(VerdictRowClient(transport=Recorder([]).transport))
    result = tools.call_pack_tool("no_such_tool")
    assert result["error"] == "invalid_request"
