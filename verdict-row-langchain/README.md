# verdict-row-langchain

LangChain tools for the **Verdict Row** x402 fleet — Fleet Check
sweeps and the fleet's verdict routes as native `StructuredTool`s
with pydantic arg schemas, paid per call in USDC on Base through a
pluggable signer callback (see `verdict-row-core`). Depends on
`langchain-core` only (plus the core) — no full `langchain` install
required.

## Install

```bash
pip install verdict-row-langchain
```

> **Ready to publish, not yet published.** Publishing is gated on the
> owner's PyPI steps — see the repo root README.

## Minimal usage

```python
from verdict_row_langchain import get_tools

# signer(requirement, challenge) -> payment header value; omit it and
# priced calls return the structured 402 challenge instead of paying.
tools = get_tools(signer=my_signer)

agent = create_tool_calling_agent(llm, tools, prompt)  # or any LangGraph agent
```

**Pack surface (0.2.0)** — `get_tools()` now returns the Item-4 pack
surface: **24 paid tools** (every fleet route ≤ $0.05, generated from
the schema pack embedded in `verdict-row-core` — pack names like
`stall_row_recheck`, `stall_row_guard`, `route_verdict_check`,
`token_verdict_pre_trade`) **plus the free `stall_row_recheck_feed`
tool**: a cursor-managed, hash-chain-verified read of StallRow's
Recheck feed v2 (no payment; a tampered chain fails loudly). Payment
for the paid tools is handled inside the core client via your signer
callback. The table below is the pre-pack surface, still available
unchanged via `get_legacy_tools()`.

Tools (each returns a JSON string — the fleet result, or a structured
`payment_required` / `upstream_error` object):

| Tool | Route | Price |
| --- | --- | --- |
| `fleet_check` | StallRow `POST /v1/fleet-check` | $0.10 |
| `fleet_check_pack` | StallRow `POST /v1/fleet-check/pack` | $5.00 |
| `fleet_check_pack_status` | StallRow `POST /v1/fleet-check/status` | free |
| `token_verdict` | Token Verdict `POST /v1/verdict` | $0.02 |
| `route_verdict` | RouteVerdict `POST /v1/check` | $0.05 |
| `list_grade` | ListSmith `POST /v1/grade` | $0.10 |
| `call_route` | any fleet route | per route |

Tell your agent: **"Run a Fleet Check on my stalls and tell me what's broken."**

Equivalents for the verdict tools: "Get a token verdict on this
contract before I buy it." · "Check whether this x402 endpoint is
payable and charging what it advertises." · "Grade my listing for
this resource."

## Tests

```bash
pip install -e ".[dev]"
pytest   # all HTTP mocked, no network, no wallet
```

## License

MIT
