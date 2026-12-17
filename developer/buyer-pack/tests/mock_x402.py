"""Localhost mock x402 server for integration tests (stdlib only).

TEST payTo and TEST asset, never production terms. Stub settlement is
fake and says so: the "signature" is base64 JSON the test client builds
from the challenge, no key and no chain anywhere. The server validates
every payload against the captured discovery fixture (required fields
present, no unknown fields), so a workflow sending a wrong field name
fails here rather than in production.
"""
import base64, json, threading, urllib.error, urllib.request
from decimal import Decimal
from http.server import BaseHTTPRequestHandler, HTTPServer
from verdict_row_buyer import Budget, decide_policy, parse_challenge
from verdict_row_buyer.openai_tools import FIXTURE

TEST_PAYTO = "0x000000000000000000000000000000000000dEaD"
TEST_ASSET = "0x0000000000000000000000000000000000000a55"
WRONG_ASSET = "0x0000000000000000000000000000000000000bad"
NETWORK = "eip155:8453"

def atomic(route):
    return str(int(Decimal(FIXTURE["routes"][route]["price_cents_captured"]) * 10000))

class MockX402:
    def __init__(self, responses):
        self.responses = responses      # route -> dict, or Exception to raise as 502
        self.seen = []                  # (route, payload) for PAID calls only
        self.unpaid = []
        self.n = 0
        outer = self
        class H(BaseHTTPRequestHandler):
            def log_message(self, *a): pass
            def _j(self, code, obj, headers=None):
                body = json.dumps(obj).encode()
                self.send_response(code)
                for k, v in (headers or {}).items(): self.send_header(k, v)
                self.send_header("Content-Type", "application/json")
                self.end_headers(); self.wfile.write(body)
            def do_POST(self):
                route = self.path.lstrip("/")
                length = int(self.headers.get("Content-Length") or 0)
                payload = json.loads(self.rfile.read(length) or b"{}")
                if route not in FIXTURE["routes"]:
                    return self._j(404, {"error": "unknown route", "mock": True})
                spec = FIXTURE["routes"][route]["input"]
                missing = [k for k in spec.get("required", []) if k not in payload]
                unknown = sorted(set(payload) - set(spec.get("properties", {})))
                if missing or unknown:
                    return self._j(422, {"error": f"schema: missing={missing} unknown={unknown}",
                                         "mock": True})
                sig = self.headers.get("PAYMENT-SIGNATURE")
                if not sig:
                    outer.unpaid.append(route)
                    # First entry is a trap: right amount, WRONG asset.
                    chal = {"x402Version": 2, "error": "payment required",
                            "resource": {"url": f"http://127.0.0.1/{route}",
                                         "mimeType": "application/json"},
                            "accepts": [
                                {"scheme": "exact", "network": NETWORK,
                                 "amount": atomic(route), "asset": WRONG_ASSET,
                                 "payTo": TEST_PAYTO, "maxTimeoutSeconds": 300},
                                {"scheme": "exact", "network": NETWORK,
                                 "amount": atomic(route), "asset": TEST_ASSET,
                                 "payTo": TEST_PAYTO, "maxTimeoutSeconds": 300,
                                 "extra": {"mock": True, "warning": "TEST payTo"}}]}
                    enc = base64.b64encode(json.dumps(chal).encode()).decode()
                    return self._j(402, chal, {"PAYMENT-REQUIRED": enc})
                try:
                    o = json.loads(base64.b64decode(sig))
                except Exception:
                    return self._j(402, {"error": "unparseable mock signature", "mock": True})
                if (o.get("amount") != atomic(route) or o.get("asset") != TEST_ASSET
                        or o.get("payTo") != TEST_PAYTO):
                    return self._j(402, {"error": "terms mismatch", "settled": False, "mock": True})
                outer.seen.append((route, payload))
                r = outer.responses.get(route)
                if r is None:
                    return self._j(500, {"error": f"no canned response for {route}", "mock": True})
                if isinstance(r, Exception):
                    return self._j(502, {"error": str(r), "settled": False, "mock": True})
                outer.n += 1
                receipt = base64.b64encode(json.dumps(
                    {"success": True, "mock": True, "tx": f"mock-tx-{outer.n}",
                     "network": NETWORK, "route": route}).encode()).decode()
                return self._j(200, r, {"PAYMENT-RESPONSE": receipt})
        self.srv = HTTPServer(("127.0.0.1", 0), H)
        self.port = self.srv.server_address[1]
        threading.Thread(target=self.srv.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True).start()
    def close(self):
        self.srv.shutdown(); self.srv.server_close()
    def post(self, route, payload, headers=None):
        req = urllib.request.Request(
            f"http://127.0.0.1:{self.port}/{route}",
            data=json.dumps(payload).encode(),
            headers={"Content-Type": "application/json", **(headers or {})}, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=5) as r:
                return r.status, dict(r.headers), json.loads(r.read())
        except urllib.error.HTTPError as e:
            return e.code, dict(e.headers), json.loads(e.read())

class MockClient:
    """Test buyer client: unpaid 402 -> parse -> policy -> budget -> stub
    payment -> receipt. This is test scaffolding, not shipped signing code."""
    def __init__(self, server, budget_cents=10000, max_atomic=10**9):
        self.s = server; self.budget = Budget(budget_cents)
        self.max_atomic = max_atomic; self.receipts = []; self.local = []
        self.challenges = []
    def call(self, route, payload):
        status, headers, body = self.s.post(route, payload)
        if status != 402:
            raise RuntimeError(f"expected 402, got {status}: {body}")
        chal = parse_challenge(headers["PAYMENT-REQUIRED"])
        self.challenges.append(chal)
        d = decide_policy(chal, max_atomic=self.max_atomic,
                          payto_allowlist=[TEST_PAYTO], networks=[NETWORK],
                          assets=[TEST_ASSET])
        if not d["pay"]:
            raise RuntimeError(f"policy refused: {d}")
        entry = chal["accepts"][d["acceptable_entry_indexes"][0]]
        self.budget.spend(Decimal(entry["amount"]) / 10000)
        sig = base64.b64encode(json.dumps(
            {"amount": entry["amount"], "asset": entry["asset"],
             "payTo": entry["payTo"], "mock": True}).encode()).decode()
        status, headers, body = self.s.post(route, payload, {"PAYMENT-SIGNATURE": sig})
        if status != 200:
            raise RuntimeError(f"paid call failed {status}: {body}")
        receipt = parse_challenge(headers["PAYMENT-RESPONSE"])
        self.receipts.append(receipt["tx"]); self.local.append(receipt["tx"])
        return body
