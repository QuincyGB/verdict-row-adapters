import base64, json, unittest
from verdict_row_buyer import *
from verdict_row_buyer import workflows as W
from verdict_row_buyer.openai_tools import FIXTURE, adapters

class Core(unittest.TestCase):
    def test_challenge_strict(self):
        enc = lambda o: base64.b64encode(json.dumps(o).encode()).decode()
        self.assertEqual(parse_challenge(enc({"x": 1})), {"x": 1})
        self.assertEqual(parse_challenge(enc({"x": 1}).rstrip("=")), {"x": 1})
        self.assertEqual(parse_challenge(
            base64.urlsafe_b64encode(json.dumps({"a": "??>>"}).encode())), {"a": "??>>"})
        for bad in ("", "!!!not-base64!!!", "!!!" + enc({"x": 1}), enc([1]), enc("t"), "A"):
            with self.assertRaises(ValueError): parse_challenge(bad)
    def test_budget_retry_redact(self):
        b = Budget("1.5")
        for _ in range(3): b.spend("0.5")
        self.assertEqual((b.spent, b.remaining), (1.5, 0))
        for fn in (lambda: Budget(-1), lambda: b.spend(-5), lambda: b.spend("0.1"),
                   lambda: Budget("nan"), lambda: Budget(True)):
            with self.assertRaises(ValueError): fn()
        self.assertEqual(retry_decision(503, 0, paid=True), "verify_receipt_first")
        self.assertEqual(retry_decision(429, 0), "backoff")
        self.assertNotIn("supersecretvalue", redact('{"api_key": "supersecretvalue"}'))
        self.assertNotIn("supersecretvalue", redact("password=supersecretvalue"))
        self.assertNotIn("a" * 20, redact("0x" + "a" * 130))
        self.assertEqual(redact("0x" + "c" * 40), "0x" + "c" * 40)
        self.assertFalse(cache_ok(200, 150, 60))
    def test_policy_asset_and_collections(self):
        chal = {"accepts": [
            {"scheme": "exact", "network": "eip155:8453", "amount": "1",
             "payTo": "0x" + "a" * 40, "asset": "0x" + "b" * 40},
            {"scheme": "exact", "network": "eip155:8453", "amount": "30000",
             "payTo": "0x" + "A" * 40, "asset": "0x" + "c" * 40}]}
        kw = dict(max_atomic=50000, payto_allowlist=["0x" + "a" * 40],
                  networks=["eip155:8453"], assets=["0x" + "c" * 40])
        self.assertEqual(decide_policy(chal, **kw)["acceptable_entry_indexes"], [1])
        with self.assertRaises(ValueError):  # substring network trap
            decide_policy(chal, **{**kw, "networks": "eip155:8453"})
        # Solana-style ids stay case-sensitive
        sol = {"accepts": [{"scheme": "exact", "network": "solana:mainnet", "amount": "1",
                            "payTo": "AbC", "asset": "XyZ"}]}
        self.assertFalse(decide_policy(sol, max_atomic=9, payto_allowlist=["abc"],
                                       networks=["solana:mainnet"], assets=["XyZ"])["pay"])
    def test_intent_and_cost(self):
        self.assertIsNone(route_intent("gastric bypass")["route"])
        self.assertIsNone(route_intent("leisure travel")["route"])
        self.assertIsNone(route_intent("is this a honeypot")["route"])
        self.assertEqual(len(route_intent("gas and markdown")["ambiguous"]), 2)
        self.assertEqual(plan_cost(25, "0.5", pack_cents=5, pack_calls=10)["options_cents"]["pack"], 15.0)
        for fn in (lambda: plan_cost(True, 3), lambda: plan_cost(10, 1, pack_cents=4),
                   lambda: plan_cost(10, -1)):
            with self.assertRaises(ValueError): fn()
    def test_helpers(self):
        self.assertTrue(validate_input("address", "0x" + "a" * 40))
        self.assertFalse(validate_input("address", 123))
        self.assertFalse(validate_input("url", "https://"))
        self.assertEqual(price_benchmark(2, [1, 3]), {"median": 2.0, "position": "at", "n": 2})
        self.assertEqual(pack_status(10, 15)["action"], "reconcile")
        self.assertEqual(dependency_drift({"payTo": "a", "asset": "x"},
                                          {"payTo": "a", "asset": "y"})["action"], "stop_paying")
        self.assertEqual(watchlist_alerts({"a": 1}, {"a": 2, "b": 1}), ["a", "b"])
        self.assertEqual(gas_decision(9, 5), "defer")

class WorkflowDefects(unittest.TestCase):
    def test_duplicate_order_rejected_before_any_call(self):
        calls = []
        with self.assertRaises(ValueError):
            W.research_ingest(lambda r, p: calls.append(r), budget_cents=99,
                              url="https://e.example", order=("page", "page", "company", "repo"))
        self.assertEqual(calls, [])
    def test_untyped_fields_fail_closed_not_crash(self):
        r = W.tx_investigation(lambda r, p: {"tx_hash": 123, "value_eth": "0", "status": "s",
                                             "erc20_transfers": [], "summary": "s"},
                               tx_hash="0x" + "ab" * 32, budget_cents=99)
        self.assertEqual(r["status"], "fail_closed")
        resp = {W.PRETRADE_ROUTES["verdict"]: {"verdict": "PROCEED", "score": 1, "legs": {},
                                               "degraded": False, "not_checked": "x"},
                W.PRETRADE_ROUTES["liquidity"]: {"token_address": "t", "status": "ok",
                    "source": "s", "best_pair": {"p": 1}, "pairs": [{}],
                    "liquidity_usd": "lots"}}
        r = W.pretrade_gate(lambda r, p: resp[r], token_address="t", budget_cents=99,
                            min_liquidity_usd=1)
        self.assertEqual(r["status"], "fail_closed")
    def test_receipt_hash_mismatch_and_exception_redaction(self):
        tx = "0x" + "ab" * 32
        resp = {W.TX_ROUTES["decode"]: {"tx_hash": tx, "value_eth": "0", "status": "s",
                                        "erc20_transfers": [{}], "summary": "s"},
                W.TX_ROUTES["receipt"]: {"tx_hash": "0x" + "cd" * 32, "network": "n",
                    "payer": "a", "pay_to": "b", "amount_units": 1, "settled": True}}
        self.assertEqual(W.tx_investigation(lambda r, p: resp[r], tx_hash=tx,
                                            budget_cents=99)["status"], "fail_closed")
        def boom(r, p): raise RuntimeError("api_key=supersecretvalue")
        r = W.wallet_onboarding(boom, address="w", budget_cents=99)
        self.assertNotIn("supersecretvalue", json.dumps(r))
    def test_fixture_prices_and_fields_match_workflows_and_cli(self):
        from verdict_row_buyer.cli import RULES
        from decimal import Decimal
        packs = [(W.PRETRADE_ROUTES, W.PRETRADE_PRICES_CENTS), (W.WALLET_ROUTES, W.WALLET_PRICES_CENTS),
                 (W.APPROVAL_ROUTES, W.APPROVAL_PRICES_CENTS), (W.CONTRACT_ROUTES, W.CONTRACT_PRICES_CENTS),
                 (W.COUNTERPARTY_ROUTES, W.COUNTERPARTY_PRICES_CENTS), (W.TX_ROUTES, W.TX_PRICES_CENTS),
                 (W.RESEARCH_ROUTES, W.RESEARCH_PRICES_CENTS),
                 (W.SELLER_REPAIR_ROUTES, W.SELLER_REPAIR_PRICES_CENTS),
                 (W.AGENT_CARD_ROUTES, W.AGENT_CARD_PRICES_CENTS)]
        for routes, prices in packs:
            for k, route in routes.items():
                self.assertEqual(Decimal(str(prices[k])),
                                 Decimal(FIXTURE["routes"][route]["price_cents_captured"]), route)
        for _, route, required in RULES:
            self.assertEqual(required, FIXTURE["routes"][route]["input"].get("required", []), route)
        self.assertEqual(adapters()["autogen"]["status"], "not implemented")

if __name__ == "__main__":
    unittest.main()
