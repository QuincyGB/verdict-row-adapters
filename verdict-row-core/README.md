# verdict-row-core

Framework-agnostic core for the **Verdict Row** x402 fleet: an
x402-aware client plus a tools layer exposing **Fleet Check**
(StallRow) and the fleet's verdict routes as plain Python functions
returning dicts. The LangChain (`verdict-row-langchain`) and CrewAI
(`verdict-row-crewai`) adapters in this repo wrap this core — if your
framework isn't covered, wrap `VerdictRowTools` yourself in ~30 lines.

Built on the fleet's existing client package (`verdict-row`,
`~/workspace/verdict-row`): same service origins, route/price table
and 402 challenge parsing. The difference is payment: this core holds
**no private key**. You supply a *signer callback*:

```python
signer(requirement: dict, challenge: dict) -> str | dict
```

It receives the parsed, Base-selected payment requirement and returns
the payment header value (or a headers dict / x402 payload dict). The
client calls it on a 402 and retries exactly once with the payment
header (`X-PAYMENT`, plus `PAYMENT-SIGNATURE`, the x402 v2 spelling
the live fleet reads). **No signer → no silent failure:** the call
raises `PaymentRequired`, a structured exception carrying the parsed
requirements (price, payTo, network, asset) so an agent can show its
user exactly what a call costs before paying.

All HTTP goes through one injectable `httpx` transport
(`VerdictRowClient(transport=...)`), so tests — yours and ours — mock
everything. No wallet is ever needed to run the test suite.

## Install

```bash
pip install verdict-row-core
```

> **Ready to publish, not yet published.** Publishing is gated on the
> owner's PyPI steps — see the repo root README.

## Minimal usage

```python
from verdict_row_core import VerdictRowClient, VerdictRowTools

# No signer: priced calls return/raise the structured 402 challenge.
tools = VerdictRowTools(VerdictRowClient())

# With a signer callback (build the EIP-3009 USDC-on-Base payment
# header however you like — e.g. wrap the `verdict-row` package's
# eth-account signer, a Coinbase/CDP wallet, or a hardware signer):
tools = VerdictRowTools(VerdictRowClient(signer=my_signer))

sweep = tools.fleet_check(urls=["https://my-stall.example.com"])
verdict = tools.token_verdict("0x833589fCD6eDb6E08f4c7C32D4f71b54bdA02913")
```

## Tools

**Pack surface (0.2.0)** — `call_pack_tool(name, **args)` dispatches
to any of the **24 paid tools** in the embedded Item-4 function-calling
schema pack (`function-tools.json`, generated from the fleet's route
registry): every fleet route priced ≤ $0.05 across StallRow,
RouteVerdict and Token Verdict, under their stable pack names
(`stall_row_recheck`, `stall_row_guard`, `route_verdict_check`,
`token_verdict_pre_trade`, …). Names, prices and schemas are read from
the pack, never hand-typed — `PACK_ROUTES` / `PACK_TOOLS` /
`pack_price_units()` expose them, and the tests pin them to the pack.

**The free feed tool** — `recheck_feed(...)` reads StallRow's Recheck
feed v2 (free `GET /v1/recheck/feed?v=2`): a cursor-managed,
hash-chain-verified stream of recheck records. The tool resumes from
its stored cursor, recomputes every envelope's hash (and, unfiltered,
seq continuity + prev_hash linkage) and returns a `feed_chain_error`
dict instead of data when the chain does not verify.

**Legacy surface** (kept, unchanged):

| Tool | Route | Price |
| --- | --- | --- |
| `fleet_check(urls / resources / origins)` | StallRow `POST /v1/fleet-check` | $0.10 |
| `fleet_check_pack(...)` | StallRow `POST /v1/fleet-check/pack` | $5.00 |
| `fleet_check_pack_status(pack_id)` | StallRow `POST /v1/fleet-check/status` | free |
| `token_verdict(address, chain)` | Token Verdict `POST /v1/verdict` | $0.02 |
| `route_verdict(resource_url)` | RouteVerdict `POST /v1/check` | $0.05 |
| `list_grade(resource_url, sample_output)` | ListSmith `POST /v1/grade` | $0.10 |
| `call_route(service, path, body)` | any fleet route | per route |

Tell your agent: **"Run a Fleet Check on my stalls and tell me what's broken."**

## Tests

```bash
pip install -e ".[dev]"
pytest   # all HTTP mocked, no network, no wallet
```

## License

MIT
