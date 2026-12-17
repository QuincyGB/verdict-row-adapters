"""Verdict Row local CLI (a component of the buyer SDK).

It computes intent routing, cost comparison and procurement policy on
data the caller supplies. No network, no signing, no payment, no keys.
Route names and required input fields are from captured discovery dated
2026-12-15; prices are always caller-supplied here, never baked in as
current. Run: python3 -m verdict_row_buyer.cli --help
"""
import argparse, json, math, re, sys
from .core import _dec
from .helpers import _norm_id

RULES = [
    (("pre-trade", "pretrade", "before i swap", "go/no-go"), "token-verdict/v1/pre-trade", ["token_address"]),
    (("token risk", "rug", "token verdict"), "token-verdict/v1/verdict", ["address"]),
    (("sanctions", "ofac"), "stall-row/v1/sanctions-check", ["address"]),
    (("wallet trust", "wallet verdict", "poisoning"), "stall-row/v1/wallet-verdict", ["address"]),
    (("gas",), "stall-row/v1/gas-oracle", []),
    (("liquidity", "slippage", "dex depth"), "stall-row/v1/liquidity-check", ["token_address"]),
    (("decode", "what did this transaction"), "stall-row/v1/tx-decoder", ["tx_hash"]),
    (("receipt", "settled"), "stall-row/v1/receipt-verify", ["tx_hash"]),
    (("company", "sec edgar", "gleif", "lei"), "stall-row/v1/company-lookup", ["query"]),
    (("markdown", "page to"), "stall-row/v1/page-to-markdown", ["url"]),
    (("repo", "github"), "stall-row/v1/repo-vitals", ["repo"]),
    (("approval", "allowance"), "lock-smith/v1/approval-check", ["wallet_address"]),
    (("contract", "proxy", "ownership"), "lock-smith/v1/contract-check", ["contract_address"]),
    (("counterparty", "due diligence"), "stall-row/v1/counterparty-report", ["pay_to"]),
    (("grade my listing", "listing grade", "discovery metadata"), "list-smith/v1/grade", ["resource_url"]),
    (("agent card",), "stall-row/v1/card-smith", ["mode"]),
    (("x402 endpoint", "endpoint alive", "trust check"), "route-verdict/v1/check", ["resource_url"]),
]
# Captured pre-trade not_checked says honeypot simulation is NOT checked,
# so this intent must not be routed to it as if it were.
UNSUPPORTED = {"honeypot": "no captured route simulates honeypot sellability; "
                           "pre-trade lists it under not_checked"}

def _hit(keyword, text):
    # Word boundaries: "gas" must not match "gastric", "lei" not "leisure".
    return re.search(r"(?<![a-z0-9])" + re.escape(keyword) + r"(?![a-z0-9])", text) is not None

def route_intent(text):
    t = " ".join(str(text).lower().split())
    for word, why in UNSUPPORTED.items():
        if _hit(word, t):
            return {"route": None, "unsupported": why}
    scored = []
    for keywords, route, required in RULES:
        hits = [k for k in keywords if _hit(k, t)]
        if hits:
            scored.append((len(hits), route, required, hits))
    if not scored:
        return {"route": None, "unsupported": "no captured route matches this intent"}
    best = max(s[0] for s in scored)
    top = [s for s in scored if s[0] == best]
    if len(top) > 1:  # a tie is ambiguity, not an alphabetical coin flip
        return {"route": None, "ambiguous": [{"route": r, "required": req, "matched": h}
                                             for _, r, req, h in top]}
    _, route, required, hits = top[0]
    return {"route": route, "required": required, "matched": hits,
            "note": "re-read live discovery for current price and terms before paying"}

def _nonneg(v, what):
    d = _dec(v, what)
    if d < 0:
        raise ValueError(f"{what} must be >= 0")
    return d

def _int_at_least(v, what, lo=1):
    if isinstance(v, bool) or not isinstance(v, int) or v < lo:
        raise ValueError(f"{what} must be an integer >= {lo}")
    return v

def plan_cost(calls, single_cents, batch_cents=None, batch_size=None,
              pack_cents=None, pack_calls=None, pass_cents=None):
    """Compare only options the caller priced, at capacities the caller
    states: a pack that covers 10 calls is bought ceil(n/10) times."""
    calls = _int_at_least(calls, "calls")
    options = {"singles": _nonneg(single_cents, "single_cents") * calls}
    for name, price, capacity in (("batch", batch_cents, batch_size),
                                  ("pack", pack_cents, pack_calls)):
        if price is None and capacity is None:
            continue
        if price is None:
            raise ValueError(f"{name} needs both a price and an integer capacity >= 1")
        capacity = _int_at_least(capacity, f"{name} capacity")
        options[name] = _nonneg(price, f"{name}_cents") * math.ceil(calls / capacity)
    if pass_cents is not None:
        options["pass"] = _nonneg(pass_cents, "pass_cents")
    cheapest = min(options, key=lambda k: (options[k], k))
    return {"calls": calls, "options_cents": {k: float(v) for k, v in options.items()},
            "cheapest": cheapest, "cheapest_cents": float(options[cheapest]),
            "note": "caller-supplied prices only; verify live terms, pack scope and expiry"}

def _str_set(v, what, norm=False):
    # A bare string is not a collection here: "eip155" in "eip155:8453"
    # would otherwise pass a network check by substring.
    if isinstance(v, (str, bytes)) or not v or not all(isinstance(x, str) and x for x in v):
        raise ValueError(f"{what} must be a non-empty collection of strings")
    return {(_norm_id(x) if norm else x) for x in v}

def decide_policy(challenge, *, max_atomic, payto_allowlist, networks, assets,
                  schemes=("exact",)):
    """Evaluate EVERY accepts entry against caller policy: amount cap,
    payTo allowlist, network, ASSET and scheme. The asset check matters --
    the right amount of the wrong token is still the wrong payment.
    Returns whether any entry may be paid; it pays nothing itself."""
    max_atomic = _int_at_least(max_atomic, "max_atomic", 0)
    allow = _str_set(payto_allowlist, "payto_allowlist", norm=True)
    nets = _str_set(networks, "networks")
    asset_set = _str_set(assets, "assets", norm=True)
    scheme_set = _str_set(schemes, "schemes") if schemes else None
    if not isinstance(challenge, dict) or not isinstance(challenge.get("accepts"), list) \
            or not challenge["accepts"]:
        return {"pay": False, "reasons": ["challenge has no accepts entries"], "entries": []}
    entries = []
    for a in challenge["accepts"]:
        reasons = []
        if not isinstance(a, dict):
            entries.append({"ok": False, "reasons": ["entry is not an object"]}); continue
        try:
            amount = int(a["amount"])
            if isinstance(a["amount"], bool) or amount < 0 or str(a["amount"]).strip() != str(amount):
                raise ValueError
        except (KeyError, TypeError, ValueError):
            reasons.append("amount is not a non-negative integer string"); amount = None
        if amount is not None and amount > max_atomic:
            reasons.append("price above cap")
        if _norm_id(a.get("payTo")) not in allow:
            reasons.append("payTo not allowlisted")
        if a.get("network") not in nets:
            reasons.append("network not allowed")
        if _norm_id(a.get("asset")) not in asset_set:
            reasons.append("asset not allowlisted")
        if scheme_set and a.get("scheme") not in scheme_set:
            reasons.append("scheme not allowed")
        entries.append({"ok": not reasons, "reasons": reasons,
                        "network": a.get("network"), "amount": a.get("amount")})
    ok = [i for i, e in enumerate(entries) if e["ok"]]
    return {"pay": bool(ok), "acceptable_entry_indexes": ok, "entries": entries}

def main(argv=None):
    p = argparse.ArgumentParser(prog="verdict-row",
        description="Local, offline buyer helpers. No network, signing, or payment.")
    sub = p.add_subparsers(dest="command", required=True)
    a = sub.add_parser("intent"); a.add_argument("text", nargs="+")
    a = sub.add_parser("cost"); a.add_argument("--calls", type=int, required=True)
    a.add_argument("--single-cents", required=True)
    for flag in ("--batch-cents", "--pack-cents", "--pass-cents"):
        a.add_argument(flag)
    a.add_argument("--batch-size", type=int); a.add_argument("--pack-calls", type=int)
    a = sub.add_parser("policy")
    a.add_argument("--challenge-json", required=True, help="challenge JSON, or @path to a local file")
    a.add_argument("--max-atomic", type=int, required=True)
    a.add_argument("--payto", action="append", required=True)
    a.add_argument("--network", action="append", required=True)
    a.add_argument("--asset", action="append", required=True)
    args = p.parse_args(argv)
    try:
        if args.command == "intent":
            out = route_intent(" ".join(args.text))
        elif args.command == "cost":
            out = plan_cost(args.calls, args.single_cents, args.batch_cents, args.batch_size,
                            args.pack_cents, args.pack_calls, args.pass_cents)
        else:
            raw = args.challenge_json
            if raw.startswith("@"):
                with open(raw[1:]) as f:
                    raw = f.read()
            out = decide_policy(json.loads(raw), max_atomic=args.max_atomic,
                                payto_allowlist=args.payto, networks=args.network,
                                assets=args.asset)
    except (ValueError, OSError) as e:
        print(json.dumps({"error": str(e)})); return 2
    print(json.dumps(out, indent=2, sort_keys=True))
    return 0

if __name__ == "__main__":
    sys.exit(main())
