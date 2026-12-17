"""Integration tests against a localhost mock x402 server.

Every paid call here is a stub on 127.0.0.1 with a TEST payTo: no real
payment, key, chain or production host is involved. The mock validates
payloads against the captured discovery fixture and offers a wrong-asset
accepts entry first, so policy has to pick the right one.
"""
import json, os, subprocess, sys, tempfile, unittest
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from mock_x402 import NETWORK, TEST_ASSET, TEST_PAYTO, MockClient, MockX402
from verdict_row_buyer import plan_cost, reconcile, redact, route_intent
from verdict_row_buyer import workflows as W
from verdict_row_buyer.openai_tools import FIXTURE, TOOLS, make_callable, openai_schemas

T = "0x" + "11" * 20; WAL = "0x" + "22" * 20; TXH = "0x" + "ab" * 32
U = "https://service.example/v1/x"
V = lambda v="PROCEED": {"verdict": v, "score": 10, "legs": {}, "degraded": False, "not_checked": "x"}
LIQ = {"token_address": T, "status": "ok", "source": "s", "best_pair": {"pair": "A/B"},
       "pairs": [{}], "liquidity_usd": 50000, "estimated_slippage_pct": 0.4}
GAS = {"chain": "base", "latest_block": 1, "gas_price_gwei": 0.1, "base_fee_gwei": 0.1,
       "trend": "flat", "cheapest_window_hint": "now"}
SANC = lambda st="no_match", m=False: {"address": WAL, "status": st, "matched": m, "screen": "ofac"}
WV = lambda v="SAFE": {"address": WAL, "verdict": v, "score": 90, "sanctions": {}, "poisoning": {}, "reasons": []}
PING = {"address": WAL, "exists": True, "is_contract": False, "eth_balance_wei": "1",
        "tx_count_band": "1-10", "last_activity": "t", "active": True}
AUD = lambda a=None, u=0: {"address": WAL, "tokens_held_checked": 2, "spenders_checked": 10,
                           "active_approvals": a or [], "unlimited_approvals": u, "summary": "s"}
APP = lambda v="HIGH_RISK": {"ok": True, "service": "lock-smith", "check_version": "1.0",
    "wallet": WAL, "network": NETWORK, "verdict": v, "summary": "s", "coverage": {},
    "approvals": [{}], "counts": {"live": 1, "unlimited": 1, "high": 1}}
CC = lambda v="FINDINGS", ic=True: {"ok": True, "service": "lock-smith", "check_version": "1.0",
    "contract": T, "network": NETWORK, "is_contract": ic, "verdict": v, "summary": "s", "signals": {}}
CW = lambda st="baseline_established", d=None: {"ok": True, "service": "lock-smith",
    "watch_version": "1.0", "contract": T, "network": NETWORK, "status": st, "current": {}, "delta": d}
EA = {"ok": True, "service": "lock-smith", "audit_version": "1.0", "target": U,
      "verdict": "SECURE", "summary": {}, "terms_observed": {}, "checks": [],
      "probes_used": 8, "scope_note": "n"}
CO = lambda st="matched": {"query": "Acme", "status": st, "confidence": 0.9, "company": {},
    "candidates": [{}, {}], "sources": [], "attribution": "a", "limits": "l"}
REP = lambda ok=None, failed=None: {"pay_to": WAL, "generated_at": "t",
    "legs_ok": ["wallet"] if ok is None else ok, "legs_failed": failed or [], "legs": {}}
RV = {"repo": "o/r", "stars": 1, "forks": 0, "open_issues": 0, "archived": True,
      "health_score": 20, "verdict": "v"}
DEC = lambda tr=None: {"tx_hash": TXH, "value_eth": "0", "status": "success",
    "erc20_transfers": [{"from": WAL, "to": T}] if tr is None else tr, "summary": "s"}
REC = {"tx_hash": TXH, "network": NETWORK, "payer": WAL, "pay_to": T,
       "amount_units": 30000, "settled": True}
PAGE = {"url": U, "final_url": U, "markdown": "# x", "word_count": 10}
GRADE = lambda defects=None, fix=True, reachable=True, valid=True: {"resource_url": U,
    "graded_at": "t", "reachable": reachable, "http_status": 402, "x402_valid": valid,
    "terms": {}, "extension_present": True, "sdk_validation": {}, "schema_quality": {},
    "defects": [{"name": "d", "severity": "major", "detail": "x"}] if defects is None else defects,
    "score": 70, "fix_available": fix}
FIX = {"resource_url": U, "graded_at": "t", "ok": True, "failure": None, "score_before": 70,
       "defects": [], "package": {"description": "d"}, "notes": []}
RECHK = {"watch_id": "w", "url": U, "kind": "x402", "status": "CHANGED",
         "changes": ["schema"], "current": {}, "checked_at": "t", "summary": "s"}
CARD = lambda valid=True: {"mode": "grade", "validation": {
    "valid_structure": valid, "score": 90 if valid else 55,
    "defects": [] if valid else [{"name": "missing url"}]}}
CHECK = {"resource_url": U, "checked_at": "t", "verdict": "TRUSTED", "score": 90,
         "reasons": [], "liveness": {}, "terms": {}, "schema_quality": {}, "catalog": {}, "diff": {}}

class Base(unittest.TestCase):
    def run_mock(self, responses, fn):
        s = MockX402(responses)
        try:
            c = MockClient(s)
            return fn(c), s, c
        finally:
            s.close()

class SdkEndToEnd(Base):
    def test_intent_cost_challenge_policy_budget_receipt_redaction(self):
        intent = route_intent("pre-trade go/no-go before I swap")
        self.assertEqual(intent["route"], "token-verdict/v1/pre-trade")
        self.assertEqual(intent["required"], ["token_address"])
        self.assertEqual(plan_cost(25, "0.5", pack_cents=5, pack_calls=10)["cheapest"], "singles")
        route = intent["route"]
        result, s, c = self.run_mock({route: V()},
            lambda c: c.call(route, {"token_address": T, "chain": "base"}))
        self.assertEqual(result["verdict"], "PROCEED")
        # Policy skipped the wrong-asset accepts[0] and paid accepts[1].
        self.assertEqual(len(c.challenges[0]["accepts"]), 2)
        self.assertEqual(c.budget.spent, 3.0)
        self.assertEqual(reconcile(c.local + ["mock-tx-missing"], c.receipts + ["mock-tx-extra"]),
                         {"matched": c.local, "missing": ["mock-tx-missing"],
                          "unexpected": ["mock-tx-extra"]})
        log = redact('sig 0x' + "a" * 130 + ' {"api_key": "supersecretvalue"} addr ' + T)
        self.assertNotIn("supersecretvalue", log); self.assertNotIn("a" * 20, log)
        self.assertIn(T, log)

    def test_cli_subprocess_against_mock_challenge(self):
        s = MockX402({})
        try:
            status, headers, chal = s.post("token-verdict/v1/pre-trade", {"token_address": T})
        finally:
            s.close()
        self.assertEqual(status, 402)
        with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as f:
            json.dump(chal, f); path = f.name
        env = dict(os.environ)
        def cli(*args):
            r = subprocess.run([sys.executable, "-m", "verdict_row_buyer.cli", *args],
                               capture_output=True, text=True, env=env, timeout=30)
            return r.returncode, json.loads(r.stdout)
        code, out = cli("policy", "--challenge-json", "@" + path, "--max-atomic", "50000",
                        "--payto", TEST_PAYTO, "--network", NETWORK, "--asset", TEST_ASSET)
        self.assertEqual(code, 0); self.assertEqual(out["acceptable_entry_indexes"], [1])
        self.assertEqual(cli("intent", "decode", "this", "transaction")[1]["route"],
                         "stall-row/v1/tx-decoder")
        self.assertEqual(cli("cost", "--calls", "10", "--single-cents", "3",
                             "--pack-cents", "20", "--pack-calls", "10")[1]["cheapest"], "pack")
        self.assertEqual(cli("cost", "--calls", "0", "--single-cents", "3")[0], 2)

    def test_wrong_field_name_is_refused_by_mock_schema(self):
        s = MockX402({})
        try:
            self.assertEqual(s.post("token-verdict/v1/pre-trade", {"address": T})[0], 422)
            self.assertEqual(s.post("route-verdict/v1/check", {"url": U})[0], 422)
        finally:
            s.close()

class Workflows(Base):
    # (name, responses, call, expected status, expected exact paid route sequence)
    def check(self, responses, fn, status, routes, spent=None):
        r, s, c = self.run_mock(responses, fn)
        self.assertEqual(r["status"], status, r)
        self.assertEqual([x[0] for x in s.seen], routes)
        self.assertEqual(s.unpaid, routes)  # no blocked step even probes
        if spent is not None:
            self.assertEqual(r["spent_cents"], spent)
            self.assertEqual(c.budget.spent, spent)
        return r, s

    def test_pretrade(self):
        R = W.PRETRADE_ROUTES
        self.check({R["verdict"]: V(), R["liquidity"]: LIQ, R["gas"]: GAS},
            lambda c: W.pretrade_gate(c.call, token_address=T, budget_cents=99),
            "go", [R["verdict"], R["liquidity"], R["gas"]], 6.5)
        self.check({R["verdict"]: V("ABORT")},
            lambda c: W.pretrade_gate(c.call, token_address=T, budget_cents=99),
            "no_go", [R["verdict"]], 3)
        self.check({R["verdict"]: V()},
            lambda c: W.pretrade_gate(c.call, token_address=T, budget_cents=5),
            "blocked_budget", [R["verdict"]], 3)

    def test_wallet(self):
        R = W.WALLET_ROUTES
        self.check({R["sanctions"]: SANC(), R["verdict"]: WV(), R["ping"]: PING},
            lambda c: W.wallet_onboarding(c.call, address=WAL, budget_cents=99),
            "accepted", list(R.values()), 5.5)
        self.check({R["sanctions"]: SANC("matched", True)},
            lambda c: W.wallet_onboarding(c.call, address=WAL, budget_cents=99),
            "rejected", [R["sanctions"]], 3)
        self.check({R["sanctions"]: SANC()},
            lambda c: W.wallet_onboarding(c.call, address=WAL, budget_cents=4),
            "blocked_budget", [R["sanctions"]], 3)

    def test_approval(self):
        R = W.APPROVAL_ROUTES
        r, s = self.check({R["audit"]: AUD([{"spender": T}], 1), R["check"]: APP()},
            lambda c: W.approval_hygiene(c.call, address=WAL, budget_cents=99),
            "action_needed", list(R.values()), 3.5)
        self.assertEqual(s.seen[1][1], {"wallet_address": WAL})
        self.check({R["audit"]: AUD()},
            lambda c: W.approval_hygiene(c.call, address=WAL, budget_cents=99),
            "clean_curated_only", [R["audit"]], 0.5)
        self.check({R["audit"]: AUD([{}])},
            lambda c: W.approval_hygiene(c.call, address=WAL, budget_cents=1),
            "blocked_budget", [R["audit"]], 0.5)

    def test_contract(self):
        R = W.CONTRACT_ROUTES
        changed = CW("delta", {"changed": True, "implementation_changed": True, "changes": []})
        r, s = self.check({R["check"]: CC(), R["watch"]: changed, R["audit"]: EA},
            lambda c: W.contract_triage(c.call, contract_address=T, budget_cents=99, endpoint_url=U),
            "escalated", list(R.values()), 23)
        self.assertEqual(s.seen[2][1], {"endpoint_url": U})
        self.check({R["check"]: CC("NOT_A_CONTRACT", False)},
            lambda c: W.contract_triage(c.call, contract_address=T, budget_cents=99,
                                        endpoint_url=U, audit_endpoint=True),
            "not_a_contract", [R["check"]], 10)
        self.check({R["check"]: CC()},
            lambda c: W.contract_triage(c.call, contract_address=T, budget_cents=11),
            "blocked_budget", [R["check"]], 10)

    def test_counterparty(self):
        R = W.COUNTERPARTY_ROUTES
        self.check({R["company"]: CO(), R["report"]: REP(), R["repo"]: RV},
            lambda c: W.counterparty_dd(c.call, pay_to=WAL, company_query="Acme",
                                        repo="o/r", budget_cents=99),
            "complete", list(R.values()), 13.5)
        self.check({R["company"]: CO("ambiguous")},
            lambda c: W.counterparty_dd(c.call, pay_to=WAL, company_query="Acme", budget_cents=99),
            "identity_unresolved", [R["company"]], 3)
        self.check({R["company"]: CO()},
            lambda c: W.counterparty_dd(c.call, pay_to=WAL, company_query="Acme", budget_cents=5),
            "blocked_budget", [R["company"]], 3)

    def test_tx(self):
        R = W.TX_ROUTES
        self.check({R["decode"]: DEC(), R["receipt"]: REC},
            lambda c: W.tx_investigation(c.call, tx_hash=TXH, budget_cents=99,
                                         expect_pay_to=T, expect_amount_units=30000),
            "settled", list(R.values()), 0.7)
        self.check({R["decode"]: DEC(tr=[])},
            lambda c: W.tx_investigation(c.call, tx_hash=TXH, budget_cents=99),
            "decoded_only", [R["decode"]], 0.5)
        self.check({R["decode"]: DEC()},
            lambda c: W.tx_investigation(c.call, tx_hash=TXH, budget_cents="0.6"),
            "blocked_budget", [R["decode"]], 0.5)

    def test_research(self):
        R = W.RESEARCH_ROUTES
        self.check({R["page"]: PAGE, R["company"]: CO(), R["repo"]: RV},
            lambda c: W.research_ingest(c.call, budget_cents=99, url=U,
                                        company_query="Acme", repo="o/r"),
            "complete", list(R.values()), 4.0)
        # Independent legs: a failing page does not lose company/repo.
        r, s = self.check({R["page"]: RuntimeError("fetch down"), R["company"]: CO("ambiguous"),
                           R["repo"]: RV},
            lambda c: W.research_ingest(c.call, budget_cents=99, url=U,
                                        company_query="Acme", repo="o/r"),
            "partial", list(R.values()))
        self.assertEqual(set(r["results"]), {"company", "repo"})
        # Budget: 3c company does not fit, cheaper later repo still runs.
        self.check({R["page"]: PAGE, R["repo"]: RV},
            lambda c: W.research_ingest(c.call, budget_cents=1, url=U,
                                        company_query="Acme", repo="o/r"),
            "partial", [R["page"], R["repo"]], 1.0)

    def test_seller_repair(self):
        R = W.SELLER_REPAIR_ROUTES
        self.check({R["grade"]: GRADE(), R["fix"]: FIX},
            lambda c: W.seller_repair(c.call, resource_url=U, sample_output={"a": 1},
                                      budget_cents=99),
            "repair_ready", [R["grade"], R["fix"]], 13)
        self.check({R["grade"]: GRADE(defects=[])},
            lambda c: W.seller_repair(c.call, resource_url=U, sample_output={"a": 1},
                                      budget_cents=99),
            "clean", [R["grade"]], 3)
        self.check({R["grade"]: GRADE()},
            lambda c: W.seller_repair(c.call, resource_url=U, sample_output={"a": 1},
                                      budget_cents=5),
            "blocked_budget", [R["grade"]], 3)
        r, s = self.check({R["recheck"]: RECHK},
            lambda c: W.recheck_repair(c.call, resource_url=U, budget_cents=99),
            "changed", [R["recheck"]], 0.5)
        self.assertEqual(s.seen[0][1], {"url": U})

    def test_agent_card(self):
        R = W.AGENT_CARD_ROUTES
        self.check({R["card"]: CARD(), R["grade"]: GRADE(defects=[]), R["check"]: CHECK},
            lambda c: W.agent_card_launch(c.call, card={"name": "A"}, resource_url=U,
                                          budget_cents=99),
            "launch_ready", list(R.values()), 9)
        self.check({R["card"]: CARD(False)},
            lambda c: W.agent_card_launch(c.call, card={"name": "A"}, resource_url=U,
                                          budget_cents=99),
            "card_needs_work", [R["card"]], 3)
        self.check({R["card"]: CARD()},
            lambda c: W.agent_card_launch(c.call, card={"name": "A"}, resource_url=U,
                                          budget_cents=4),
            "blocked_budget", [R["card"]], 3)

class Framework(Base):
    def test_schemas_match_captured_discovery(self):
        schemas = {s["function"]["name"]: s["function"] for s in openai_schemas()}
        self.assertEqual({n: f["parameters"]["required"] for n, f in schemas.items()},
                         {"pre_trade": ["token_address"], "x402_check": ["resource_url"],
                          "company_lookup": ["query"]})
        for t in TOOLS:
            cap = FIXTURE["routes"][t["route_key"]]
            self.assertEqual(schemas[t["name"]]["parameters"]["properties"],
                             cap["input"]["properties"])
            self.assertEqual(schemas[t["name"]]["description"], cap["description"])
            self.assertFalse(schemas[t["name"]]["parameters"]["additionalProperties"])

    def test_injected_callable_over_mock_never_contacts_route_host(self):
        responses = {"token-verdict/v1/pre-trade": V(), "route-verdict/v1/check": CHECK,
                     "stall-row/v1/company-lookup": CO()}
        s = MockX402(responses)
        try:
            c = MockClient(s)
            by_url = {t["route"]: t["route_key"] for t in TOOLS}
            # The injected callable maps the route URL to 127.0.0.1; the
            # production host in the schema is never contacted in tests.
            paid = lambda url, kw: c.call(by_url[url], kw)
            calls = {t["name"]: make_callable(t, paid) for t in TOOLS}
            self.assertEqual(calls["pre_trade"](token_address=T, chain="base",
                                                mode="compact")["verdict"], "PROCEED")
            self.assertEqual(calls["x402_check"](resource_url=U)["verdict"], "TRUSTED")
            self.assertEqual(calls["company_lookup"](query="Acme", country="CA")["status"],
                             "matched")
            self.assertEqual([x[0] for x in s.seen], list(responses))
            for bad in (lambda: calls["pre_trade"](address=T),
                        lambda: calls["pre_trade"](token_address=T, chain=123),
                        lambda: calls["pre_trade"](token_address=T, mode="bogus"),
                        lambda: calls["x402_check"](url=U),
                        lambda: calls["company_lookup"](query="  ")):
                with self.assertRaises(ValueError):
                    bad()
            self.assertEqual(len(s.seen), 3)  # invalid calls never reach payment
        finally:
            s.close()

if __name__ == "__main__":
    unittest.main()
