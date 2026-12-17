# Verdict Row buyer pack

An offline buyer SDK + CLI, a nine-workflow pack, and OpenAI function
schemas for Verdict Row x402 routes. Operator: Verdict Row.

**What this is, plainly:** local helper code with local tests only. It has
not been tested against a live paid call, a real framework application, or
a production x402 client, and no usage, customer or traction claim is made
for it. There is no network, signing, key handling or payment code in the
package: you inject your own x402 client and **you pay for your own calls**
from your own wallet.

Route names, input/output fields, enums and default prices come from
captured discovery dated **2026-12-15** (`discovery-fixture.json`, examples
and payment terms omitted). Prices and terms can change. **Before paying
anything, re-read the live discovery and the actual 402 challenge**, pass
current `prices_cents` to workflows, and pin the payTo, asset, network and
amount you expect — `decide_policy` and `dependency_drift` exist for that.
`spent_cents` in a workflow result is budget committed to injected calls,
not proof of settlement.

## Contents

- `verdict_row_buyer.core` — strict 402 challenge parsing, fail-closed
  Decimal budget, retry/circuit/pacing decisions, secret redaction
  (signatures, JSON and `key=value` secrets, bearer tokens, JWTs; public
  40-hex addresses kept), cache freshness, multiset receipt reconciliation.
- `verdict_row_buyer.cli` — `intent` (word-boundary routing to a captured
  route; ties are ambiguous, honeypot is explicitly unsupported because
  captured pre-trade lists it under `not_checked`), `cost` (caller-priced
  singles/batch/pack/pass, packs bought `ceil(n/capacity)` times), and
  `policy` (every `accepts` entry checked against amount cap, payTo
  allowlist, network, **asset** and scheme). Prices are never baked into
  the CLI as current.
- `verdict_row_buyer.helpers` — input preflight, dependency drift
  (payTo/asset move = stop paying), gas deferral, pack utilization,
  watchlist diff, price benchmark.
- `verdict_row_buyer.workflows` — nine workflows, each with its own
  decision logic and early stops: pre-trade gate, wallet onboarding
  (sanctions hard stop), approval hygiene, contract triage, counterparty
  diligence, transaction investigation, research ingest (independent
  legs), seller repair + separate post-deploy recheck, agent-card launch.
  The paid call is injected as `call(route, payload) -> dict`; a step is
  never bought over budget or twice, and untyped/unknown results fail
  closed.
- `verdict_row_buyer.openai_tools` — three OpenAI function schemas built
  from the captured input schemas (`pre_trade` / `token_address`,
  `x402_check` / `resource_url`, `company_lookup` / `query`) plus a
  validating injected callable (required, unknown, type, null and enum
  checks before payment is reached). LangChain and CrewAI adapters already
  exist in a separate pack and are not re-claimed here; AutoGen is not
  implemented.

## Run the tests (no install, no network beyond 127.0.0.1)

Standard library only; Python >= 3.10; no runtime dependencies.

```sh
PYTHONPATH=src python3 -m unittest discover -s tests -v
PYTHONPATH=src python3 -m verdict_row_buyer.cli intent pre-trade go/no-go
```

Integration tests run against a localhost mock x402 server
(`tests/mock_x402.py`) with a TEST payTo and fake stub settlement. The mock
validates every payload against the captured fixture, offers a wrong-asset
`accepts` entry first, and records exact call sequences, so early stops and
budget caps are asserted on what was actually requested. No production host
is contacted by the tests.

## Example shape

```python
from verdict_row_buyer.workflows import pretrade_gate

def my_paid_call(route, payload):
    ...  # your x402 client: read the live 402, check policy, pay, return JSON

result = pretrade_gate(my_paid_call, token_address="0x...",
                       budget_cents=10, prices_cents={"verdict": 3, "liquidity": 3, "gas": "0.5"})
```

Supply every current price you rely on; defaults are the 2026-12-15 capture
and exist so the budget arithmetic is visible, not as a price promise.
