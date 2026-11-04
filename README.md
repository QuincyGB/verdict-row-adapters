# verdict-row-adapters

Framework adapters that expose the **Verdict Row** x402 fleet's
**Fleet Check** and verdict routes as native agent-framework tools.

The fleet sells, per call in USDC on Base (x402):

- **Fleet Check** — StallRow `POST /v1/fleet-check` ($0.10): sweep
  buyer-supplied stall URLs/origins and get a per-route
  OK / DEGRADED / DOWN table naming the defect on every broken route;
  plus `/v1/fleet-check/pack` ($5, 100 sweeps of one fixed fleet) and
  the free `/v1/fleet-check/status` read.
- **Verdict routes** — Token Verdict `POST /v1/verdict` ($0.02),
  RouteVerdict `POST /v1/check` ($0.05), ListSmith `POST /v1/grade`
  ($0.10), and a generic `call_route` helper for every other fleet
  route. Discovery docs live at each origin's `/.well-known/x402`
  (stall-row / token-verdict / route-verdict / list-smith on Railway).

x402 flow, handled inside the core: request → `402` + payment
requirements → signer callback builds the payment header (EIP-3009
USDC on Base) → retry once with the payment header → `200` + result.
With **no signer configured**, a 402 never fails silently: the tools
return a structured `PaymentRequired` object carrying the parsed
requirements (price, payTo, network, asset).

## Packages

| Package | What it is |
| --- | --- |
| [`verdict-row-core`](verdict-row-core/) | Framework-agnostic core: x402-aware client with a pluggable signer callback + one injectable HTTP transport, and the tools layer every adapter wraps. Depends only on `httpx`. |
| [`verdict-row-langchain`](verdict-row-langchain/) | LangChain `StructuredTool`s with pydantic arg schemas. Depends on `langchain-core` only + the core. |
| [`verdict-row-crewai`](verdict-row-crewai/) | CrewAI `BaseTool`s with pydantic arg schemas. Depends on `crewai` + the core. |

Framework choice: **LangChain + CrewAI** — the two ecosystems the
fleet already ships for (`token-verdict-tools` has LangChain/CrewAI
wrappers for the single Token Verdict service; these adapters extend
that pattern to Fleet Check and the whole row). No fallback was
needed: both frameworks installed and tested cleanly in the repo venv
(tested 2026-10-28: langchain-core 1.7.1, crewai 1.15.33, httpx
0.28.1, pydantic 2.14.1, pytest 9.2.0 — **20 tests, all passing**:
core 10, LangChain 5, CrewAI 5; all HTTP mocked, fake signer only).

## 0.2.0 — the pack surface (2026-11-04)

`get_tools()` in both adapters now returns the **Item-4 pack
surface**: the **24 paid tools** for every fleet route priced
≤ $0.05 (StallRow + RouteVerdict + Token Verdict), generated from the
function-calling schema pack embedded verbatim in `verdict-row-core`
(`function-tools.json` — the same pack the Inspector SDK ships and
verdictrow.com serves), so names, prices and schemas are pinned to
the registry by tests and cannot drift. **Plus the differentiator:**
`stall_row_recheck_feed`, a FREE tool that reads StallRow's Recheck
feed v2 with a managed cursor and full hash-chain verification (the
same chain rule as stall-row-mcp's free feed tool) — verified-
continuous reads no other wrapper can offer, because nobody else's
data is hash-chained. The pre-pack Fleet Check / ListSmith surface
(the table at the top of this README) is unchanged and still
available as `get_legacy_tools()`. Test counts at 0.2.0: **50
passing** (core 25, LangChain 13, CrewAI 12), all HTTP mocked, fake
signer only, $0 spent. Wheels/sdists for 0.2.0 are built under each
package's `dist/`; PyPI publishing remains the gated owner hand-step
below — nothing was published.

This repo is built **on** the fleet's existing client package
(`verdict-row`, at `~/workspace/verdict-row` in the fleet workspace):
same service origins, route/price table, and 402 challenge parsing,
reworked around a signer *callback* so the adapters never hold a
private key.

## Quickstart (either framework)

```bash
pip install verdict-row-langchain   # or: verdict-row-crewai
```

```python
# LangChain
from verdict_row_langchain import get_tools
tools = get_tools(signer=my_signer)          # signer(requirement, challenge) -> header

# CrewAI
from verdict_row_crewai import get_tools
tools = get_tools(signer=my_signer)
```

Tell your agent: **"Run a Fleet Check on my stalls and tell me what's broken."**

## Development

```bash
python3 -m venv .venv
.venv/bin/pip install httpx pytest pydantic "langchain-core>=0.3" crewai
# Each package carries its own pytest config (src layout + core on
# pythonpath for local dev) — run the suites per package:
(cd verdict-row-core && ../.venv/bin/python -m pytest)
(cd verdict-row-langchain && ../.venv/bin/python -m pytest)
(cd verdict-row-crewai && ../.venv/bin/python -m pytest)
```

All tests mock HTTP at the transport layer (`httpx.MockTransport`)
and use a fake signer — no network, no wallet, no paid calls.

## Publishing state — READY TO PUBLISH, NOT PUBLISHED

Nothing in this repo has been published, and nothing here will be
published by an agent. Publishing all three packages to PyPI is
gated on the **owner's pending PyPI Trusted Publisher steps**: the
owner must first create/confirm the pending publisher entries for
`verdict-row-core`, `verdict-row-langchain` and `verdict-row-crewai`
in their own PyPI account session (the same owner-only step that
gates the fleet's other wiring-kit packages — PyPI sign-in /
pending-publisher clicks cannot be done by the agent). Once those
entries exist, publish in dependency order: core first, then the two
adapters.

## License

MIT
