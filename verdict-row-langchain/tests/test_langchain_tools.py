"""LangChain adapter tests. All HTTP mocked via httpx.MockTransport."""

from __future__ import annotations

import json

import httpx

from verdict_row_core import VerdictRowClient
from verdict_row_langchain import get_legacy_tools

from conftest import FLEET_CHECK_RESULT, Recorder, challenge_response, fake_signer


def tools_for(recorder: Recorder, **kwargs):
    client = VerdictRowClient(transport=recorder.transport, **kwargs)
    return {tool.name: tool for tool in get_legacy_tools(client)}


def invoke(tool, **kwargs):
    return json.loads(tool.invoke(kwargs))


# -- Schema shape ---------------------------------------------------------------


def test_tool_names_and_arg_schemas():
    tools = tools_for(Recorder([]))
    assert set(tools) == {
        "fleet_check",
        "fleet_check_pack",
        "fleet_check_pack_status",
        "token_verdict",
        "route_verdict",
        "list_grade",
        "call_route",
    }
    assert "urls" in tools["fleet_check"].args_schema.model_fields
    assert "pack_id" in tools["fleet_check_pack_status"].args_schema.model_fields
    assert "address" in tools["token_verdict"].args_schema.model_fields
    assert "chain" in tools["token_verdict"].args_schema.model_fields
    assert "resource_url" in tools["route_verdict"].args_schema.model_fields
    assert "resource_url" in tools["list_grade"].args_schema.model_fields
    call_fields = tools["call_route"].args_schema.model_fields
    assert {"service", "path", "body"} <= set(call_fields)
    # LangChain exposes a JSON schema an LLM can read.
    schema = tools["fleet_check"].args
    assert "urls" in schema


# -- 402 -> payment -> 200 --------------------------------------------------------


def test_fleet_check_paid_flow():
    recorder = Recorder(
        [challenge_response(), httpx.Response(200, json=FLEET_CHECK_RESULT)]
    )
    tools = tools_for(recorder, signer=fake_signer)
    result = invoke(tools["fleet_check"], urls=["https://example.com/v1/thing"])
    assert result["summary"]["down"] == 1
    assert result["resources"][0]["verdict"] == "DOWN"
    assert len(recorder.requests) == 2
    assert recorder.requests[1].headers["X-PAYMENT"] == "fake-payment-header-value"


def test_token_verdict_paid_flow():
    recorder = Recorder(
        [challenge_response(), httpx.Response(200, json={"verdict": "SOLID", "score": 91})]
    )
    tools = tools_for(recorder, signer=fake_signer)
    result = invoke(tools["token_verdict"], address="0xabc", chain="base")
    assert result == {"verdict": "SOLID", "score": 91}
    assert recorder.requests[1].headers["PAYMENT-SIGNATURE"] == "fake-payment-header-value"


# -- No signer -> structured PaymentRequired ---------------------------------------


def test_no_signer_returns_structured_payment_required():
    recorder = Recorder([challenge_response()])
    tools = tools_for(recorder)
    result = invoke(tools["fleet_check"], origins=["https://example.com"])
    assert result["error"] == "payment_required"
    assert result["accepts"][0]["amount"] == "100000"
    assert result["accepts"][0]["network"] == "eip155:8453"
    assert len(recorder.requests) == 1


# -- Upstream error ------------------------------------------------------------------


def test_upstream_error_returned_as_structured_dict():
    recorder = Recorder([httpx.Response(502, json={"error": "bad gateway"})])
    tools = tools_for(recorder, signer=fake_signer)
    result = invoke(tools["route_verdict"], resource_url="https://example.com/v1/x")
    assert result["error"] == "upstream_error"
    assert result["status"] == 502
