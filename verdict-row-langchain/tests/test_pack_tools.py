"""Pack surface tests (LangChain): inventory == embedded pack
(24 paid + 1 free feed tool), schemas faithful, mocked invokes."""

from __future__ import annotations

import base64
import copy
import json

import httpx

from verdict_row_core import (
    FEED_GENESIS,
    FEED_TOOL_NAME,
    PACK_ROUTES,
    PACK_TOOLS,
    VerdictRowClient,
    chain_hash,
    get_pack_tool,
)
from verdict_row_langchain import get_legacy_tools, get_tools

from conftest import CHALLENGE, Recorder


def tools_for(recorder: Recorder, **kwargs):
    client = VerdictRowClient(transport=recorder.transport, **kwargs)
    return {tool.name: tool for tool in get_tools(client)}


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


# -- Inventory --------------------------------------------------------------------


def test_inventory_is_pack_plus_feed():
    tools = tools_for(Recorder([]))
    pack_names = [tool["name"] for tool in PACK_TOOLS]
    assert list(tools) == pack_names + [FEED_TOOL_NAME]
    assert len(tools) == 25
    for route in PACK_ROUTES:
        description = tools[route["name"]].description
        assert route["price_display"] in description
        assert route["amount_units_base"] in description


def test_arg_schemas_match_pack_schemas():
    tools = tools_for(Recorder([]))
    for tool_def in PACK_TOOLS:
        fields = set(tools[tool_def["name"]].args_schema.model_fields)
        assert fields == set((tool_def["input_schema"].get("properties") or {}))
    feed_fields = set(tools[FEED_TOOL_NAME].args_schema.model_fields)
    assert feed_fields == {"since_seq", "limit", "watch_id", "url", "origin", "pay_to", "route"}


def test_legacy_tools_still_available_separately():
    client = VerdictRowClient(transport=Recorder([]).transport)
    legacy = {tool.name for tool in get_legacy_tools(client)}
    assert legacy == {
        "fleet_check",
        "fleet_check_pack",
        "fleet_check_pack_status",
        "token_verdict",
        "route_verdict",
        "list_grade",
        "call_route",
    }


# -- Mocked paid invoke --------------------------------------------------------------


def test_pack_tool_paid_flow_recheck():
    recorder = Recorder(
        [
            challenge_for("5000"),
            httpx.Response(200, json={"status": "UNCHANGED", "url": "https://example.com/v1/x"}),
        ]
    )
    tools = tools_for(recorder, signer=signer_for("5000"))
    result = json.loads(tools["stall_row_recheck"].invoke({"url": "https://example.com/v1/x"}))
    assert result["status"] == "UNCHANGED"
    assert len(recorder.requests) == 2
    assert recorder.requests[1].headers["X-PAYMENT"] == "fake-payment-header-value"
    assert str(recorder.requests[0].url).endswith("/v1/recheck")


def test_pack_tool_no_signer_surfaces_challenge():
    recorder = Recorder([challenge_for("1000")])
    tools = tools_for(recorder)
    result = json.loads(tools["stall_row_gas_oracle"].invoke({}))
    assert result["error"] == "payment_required"
    assert result["accepts"][0]["amount"] == "1000"


# -- Feed tool ------------------------------------------------------------------------


def _envelope(seq: int, prev_hash: str, record: dict) -> dict:
    record_hash = chain_hash(prev_hash, record)
    return {
        "seq": seq,
        "record_id": "rec_" + record_hash[:24],
        "schema_version": 2,
        "prev_hash": prev_hash,
        "record_hash": record_hash,
        "record": record,
    }


def _feed_response(envelopes: list[dict]) -> httpx.Response:
    text = "\n".join(json.dumps(env) for env in envelopes)
    return httpx.Response(
        200,
        text=text,
        headers={
            "X-Recheck-Feed-Latest-Seq": str(envelopes[-1]["seq"]),
            "X-Recheck-Feed-Count": str(len(envelopes)),
        },
    )


def test_feed_tool_cursor_and_verification():
    env1 = _envelope(1, FEED_GENESIS, {"url": "https://example.com/1", "status": "CHANGED"})
    env2 = _envelope(2, env1["record_hash"], {"url": "https://example.com/2", "status": "CHANGED"})
    recorder = Recorder([_feed_response([env1]), _feed_response([env2])])
    tools = tools_for(recorder)
    first = json.loads(tools[FEED_TOOL_NAME].invoke({"limit": 1}))
    assert first["count"] == 1
    assert first["cursor"] == 1
    second = json.loads(tools[FEED_TOOL_NAME].invoke({}))
    assert second["count"] == 1
    assert second["cursor"] == 2
    assert "since_seq=1" in str(recorder.requests[1].url)


def test_feed_tool_tampered_chain_rejected():
    env1 = _envelope(1, FEED_GENESIS, {"url": "https://example.com/1", "status": "CHANGED"})
    env1["record"] = {"url": "https://evil.example.com", "status": "CHANGED"}
    recorder = Recorder([_feed_response([env1])])
    tools = tools_for(recorder)
    result = json.loads(tools[FEED_TOOL_NAME].invoke({}))
    assert result["error"] == "feed_chain_error"


def test_pack_tool_schema_for_pre_trade_pins_enums():
    # token_verdict_pre_trade carries enum fields in the pack schema.
    schema = get_pack_tool("token_verdict_pre_trade")["input_schema"]
    assert "token_address" in schema["required"]
    tools = tools_for(Recorder([]))
    fields = tools["token_verdict_pre_trade"].args_schema.model_fields
    assert "token_address" in fields and "chain" in fields and "mode" in fields
