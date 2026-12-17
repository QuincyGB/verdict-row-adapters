"""Verdict Row workflow pack: nine buyer workflows, one pack.

The paid call is injected by the caller -- call(route, payload) -> dict --
so this module does no network, signing or payment itself, and the buyer
pays for their own calls with their own x402 client. Route names, input
fields, required output fields, enums and default prices are from captured
discovery dated 2026-12-15 (discovery-fixture.json). Prices can change: a
real buyer must re-read live discovery / the 402 challenge and pass
prices_cents before paying. spent_cents is budget committed to injected
calls, not proof of settlement.
"""
import math
from decimal import Decimal
from .core import _dec, redact

def _nonneg(v, what):
    d = _dec(v, what)
    if d < 0:
        raise ValueError(f"{what} must be >= 0")
    return d

def _number(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)

class _Run:
    """Shared budget + fail-closed bookkeeping. Distinct decision logic
    lives in each workflow below, not here."""
    def __init__(self, call, budget_cents, prices_cents, defaults):
        if prices_cents is not None and not isinstance(prices_cents, dict):
            raise ValueError("prices_cents must be an object")
        self.call = call
        self.budget = _nonneg(budget_cents, "budget_cents")
        merged = dict(defaults); merged.update(prices_cents or {})
        unknown = set(merged) - set(defaults)
        if unknown:
            raise ValueError(f"unknown price keys: {sorted(unknown)}")
        self.prices = {k: _nonneg(v, f"prices_cents[{k!r}]") for k, v in merged.items()}
        self.spent = Decimal(0); self.results = {}; self.calls = []; self.skipped = []
    def attempt(self, name, route, payload, required=()):
        """Return (result, None) or (None, failure). Never calls over
        budget, and never buys the same step twice in one run."""
        if name in self.calls:
            raise ValueError(f"step {name!r} already bought in this run")
        price = self.prices[name]
        if self.spent + price > self.budget:
            return None, {"kind": "blocked_budget", "step": name,
                          "needed_cents": float(price),
                          "remaining_cents": float(self.budget - self.spent)}
        self.spent += price; self.calls.append(name)
        try:
            r = self.call(route, payload)
        except Exception as e:  # settlement unknown; budget stays committed
            # Redacted: a client exception must not leak a key or signature.
            return None, {"kind": "call_error", "step": name,
                          "error": redact(f"{type(e).__name__}: {e}")}
        if not isinstance(r, dict):
            return None, {"kind": "invalid_response", "step": name, "error": "response is not an object"}
        self.results[name] = r
        if r.get("error"):
            return None, {"kind": "route_error", "step": name, "error": redact(str(r["error"]))}
        missing = [k for k in required if k not in r]
        if missing:
            return None, {"kind": "invalid_response", "step": name, "missing_fields": missing}
        return r, None
    def finish(self, status, reason=None, **extra):
        out = {"status": status, "spent_cents": float(self.spent),
               "calls": list(self.calls), "skipped": list(self.skipped),
               "results": self.results}
        if reason is not None:
            out["reason"] = reason
        out.update(extra); return out
    def failed(self, failure):
        st = "blocked_budget" if failure["kind"] == "blocked_budget" else "fail_closed"
        return self.finish(st, failure)

def _payload(**kw):
    return {k: v for k, v in kw.items() if v is not None}



# --- pretrade-gate ---
PRETRADE_ROUTES = {"verdict": "token-verdict/v1/pre-trade",
          "liquidity": "stall-row/v1/liquidity-check",
          "gas": "stall-row/v1/gas-oracle"}
PRETRADE_PRICES_CENTS = {"verdict": 3, "liquidity": 3, "gas": "0.5"}  # captured 2026-12-15

def pretrade_gate(call, *, token_address, budget_cents, chain="base", wallet_address=None,
             spender=None, trade_size_usd=None, allow_caution=False,
             min_liquidity_usd=None, max_slippage_pct=None, max_gas_gwei=None,
             want_gas=True, prices_cents=None):
    # Order is cheapest decisive information first in decision terms:
    # a no-go verdict means liquidity and gas are never bought.
    run = _Run(call, budget_cents, prices_cents, PRETRADE_PRICES_CENTS)
    v, fail = run.attempt("verdict", PRETRADE_ROUTES["verdict"],
        _payload(token_address=token_address, chain=chain,
                 wallet_address=wallet_address, spender=spender),
        required=("verdict", "score", "legs", "degraded", "not_checked"))
    if fail: return run.failed(fail)
    if v["verdict"] not in ("PROCEED", "CAUTION", "ABORT"):
        return run.finish("fail_closed", {"kind": "unknown_verdict", "verdict": v["verdict"]})
    if v["verdict"] == "ABORT":
        run.skipped += ["liquidity", "gas"]
        return run.finish("no_go", "pre-trade verdict ABORT")
    if v["verdict"] == "CAUTION" and not allow_caution:
        run.skipped += ["liquidity", "gas"]
        return run.finish("no_go", "pre-trade verdict CAUTION and allow_caution is False")
    if chain != "base":
        # Captured liquidity-check and gas-oracle are Base routes; buying
        # them for another chain would be paying for the wrong fact.
        run.skipped += ["liquidity", "gas"]
        return run.finish("verdict_only", "liquidity/gas routes are Base-only in captured discovery")
    liq, fail = run.attempt("liquidity", PRETRADE_ROUTES["liquidity"],
        _payload(token_address=token_address, trade_size_usd=trade_size_usd),
        required=("token_address", "status", "source", "best_pair", "pairs"))
    if fail: return run.failed(fail)
    # liquidity status is a free string in the captured schema (example
    # "ok"), so do not invent an enum: decide on the typed fields.
    if not liq["best_pair"] or not liq["pairs"]:
        run.skipped.append("gas")
        return run.finish("no_go", "no DEX pair returned for this token")
    for field, limit, worse in (("liquidity_usd", min_liquidity_usd, lambda x, l: x < l),
                                ("estimated_slippage_pct", max_slippage_pct, lambda x, l: x > l)):
        if limit is None: continue
        if not _number(liq.get(field)) or not _number(limit):
            run.skipped.append("gas")
            return run.finish("fail_closed", {"kind": "threshold_field_absent_or_untyped", "field": field})
        if worse(liq[field], limit):
            run.skipped.append("gas")
            return run.finish("no_go", f"{field}={liq[field]} breaches caller limit {limit}")
    if not want_gas:
        run.skipped.append("gas"); return run.finish("go", "gas not requested")
    gas, fail = run.attempt("gas", PRETRADE_ROUTES["gas"], {},
        required=("chain", "latest_block", "gas_price_gwei", "base_fee_gwei", "trend", "cheapest_window_hint"))
    if fail: return run.failed(fail)
    if max_gas_gwei is not None and not (_number(gas["gas_price_gwei"]) and _number(max_gas_gwei)):
        return run.finish("fail_closed", {"kind": "untyped_gas_price"})
    if max_gas_gwei is not None and gas["gas_price_gwei"] > max_gas_gwei:
        return run.finish("defer", f"gas {gas['gas_price_gwei']} gwei above caller limit {max_gas_gwei}")
    return run.finish("go")


# --- wallet-onboarding ---
WALLET_ROUTES = {"sanctions": "stall-row/v1/sanctions-check",
          "verdict": "stall-row/v1/wallet-verdict",
          "ping": "stall-row/v1/wallet-ping"}
WALLET_PRICES_CENTS = {"sanctions": 3, "verdict": 2, "ping": "0.5"}  # captured 2026-12-15

def wallet_onboarding(call, *, address, budget_cents, allow_caution=False,
             require_existing=True, prices_cents=None):
    run = _Run(call, budget_cents, prices_cents, WALLET_PRICES_CENTS)
    s, fail = run.attempt("sanctions", WALLET_ROUTES["sanctions"], {"address": address},
                          required=("address", "status", "matched", "screen"))
    if fail: return run.failed(fail)
    if s["status"] == "matched" or s["matched"] is True:
        run.skipped += ["verdict", "ping"]
        return run.finish("rejected", "sanctions exact-match: hard stop, nothing else bought")
    if s["status"] != "no_match":
        # "unknown" (or anything unrecognised) is not a pass.
        run.skipped += ["verdict", "ping"]
        return run.finish("fail_closed", {"kind": "sanctions_not_cleared", "status": s["status"]})
    v, fail = run.attempt("verdict", WALLET_ROUTES["verdict"], {"address": address},
        required=("address", "verdict", "score", "sanctions", "poisoning", "reasons"))
    if fail: return run.failed(fail)
    if v["verdict"] not in ("SAFE", "CAUTION", "AVOID"):
        return run.finish("fail_closed", {"kind": "unknown_verdict", "verdict": v["verdict"]})
    if v["verdict"] == "AVOID" or (v["verdict"] == "CAUTION" and not allow_caution):
        run.skipped.append("ping")
        return run.finish("rejected", f"wallet verdict {v['verdict']}")
    p, fail = run.attempt("ping", WALLET_ROUTES["ping"], {"address": address},
        required=("address", "exists", "is_contract", "eth_balance_wei",
                  "tx_count_band", "last_activity", "active"))
    if fail: return run.failed(fail)
    if require_existing and not p["exists"]:
        return run.finish("rejected", "wallet does not exist on Base at read time")
    return run.finish("accepted", caution=(v["verdict"] == "CAUTION"),
                      is_contract=p["is_contract"], active=p["active"])


# --- approval-hygiene ---
APPROVAL_ROUTES = {"audit": "stall-row/v1/allowance-audit",
          "check": "lock-smith/v1/approval-check"}
APPROVAL_PRICES_CENTS = {"audit": "0.5", "check": 3}  # captured 2026-12-15

def approval_hygiene(call, *, address, budget_cents, deep_scan=False, prices_cents=None):
    # Cheap curated-spender audit first. The broader approval-check (a
    # stated recent block window, current allowances) is bought only when
    # the cheap leg finds something, cannot state its result, or the
    # caller asks for a deep scan. A clean curated audit is reported as
    # exactly that -- never as "no approvals".
    run = _Run(call, budget_cents, prices_cents, APPROVAL_PRICES_CENTS)
    a, fail = run.attempt("audit", APPROVAL_ROUTES["audit"], {"address": address},
        required=("address", "tokens_held_checked", "spenders_checked",
                  "active_approvals", "unlimited_approvals", "summary"))
    if fail: return run.failed(fail)
    # Captured schema: active_approvals is array|string and
    # unlimited_approvals integer|string; a string means the leg could not
    # state a typed result, so escalate instead of guessing.
    untyped = not isinstance(a["active_approvals"], list) or not isinstance(a["unlimited_approvals"], int) or isinstance(a["unlimited_approvals"], bool)
    found = (isinstance(a["active_approvals"], list) and bool(a["active_approvals"])) or \
            (isinstance(a["unlimited_approvals"], int) and not isinstance(a["unlimited_approvals"], bool) and a["unlimited_approvals"] > 0)
    if not (found or untyped or deep_scan):
        run.skipped.append("check")
        return run.finish("clean_curated_only",
            "no active approvals among the curated spenders checked; other spenders were not scanned")
    c, fail = run.attempt("check", APPROVAL_ROUTES["check"], {"wallet_address": address},
        required=("ok", "service", "check_version", "wallet", "network",
                  "verdict", "summary", "coverage", "approvals", "counts"))
    if fail: return run.failed(fail)
    if c["verdict"] not in ("HIGH_RISK", "FINDINGS", "LOW_RISK", "NO_LIVE_APPROVALS_FOUND"):
        return run.finish("fail_closed", {"kind": "unknown_verdict", "verdict": c["verdict"]})
    status = {"HIGH_RISK": "action_needed", "FINDINGS": "review",
              "LOW_RISK": "low_risk", "NO_LIVE_APPROVALS_FOUND": "none_found_in_window"}[c["verdict"]]
    return run.finish(status, escalated_because=("untyped_curated_result" if untyped else
                                                 "curated_findings" if found else "deep_scan_requested"),
                      counts=c["counts"])


# --- contract-triage ---
CONTRACT_ROUTES = {"check": "lock-smith/v1/contract-check",
          "watch": "lock-smith/v1/contract-watch",
          "audit": "lock-smith/v1/audit"}
CONTRACT_PRICES_CENTS = {"check": 10, "watch": 3, "audit": 10}  # captured 2026-12-15
_CHANGE_FLAGS = ("implementation_changed", "admin_changed", "beacon_changed",
                 "owner_changed", "source_verification_changed", "verdict_changed")

def contract_triage(call, *, contract_address, budget_cents, monitor=True,
             endpoint_url=None, audit_endpoint=False, prices_cents=None):
    # lock-smith/v1/audit audits an x402 ENDPOINT (endpoint_url), not a
    # contract -- the old route list chained it blindly. Here it runs only
    # when the caller names an endpoint AND either forces it or the watch
    # delta shows the contract changed under that endpoint.
    run = _Run(call, budget_cents, prices_cents, CONTRACT_PRICES_CENTS)
    c, fail = run.attempt("check", CONTRACT_ROUTES["check"], {"contract_address": contract_address},
        required=("ok", "service", "check_version", "contract", "network",
                  "is_contract", "verdict", "summary", "signals"))
    if fail: return run.failed(fail)
    if c["verdict"] not in ("HIGH_RISK", "FINDINGS", "LOW_RISK", "NOT_A_CONTRACT"):
        return run.finish("fail_closed", {"kind": "unknown_verdict", "verdict": c["verdict"]})
    if c["verdict"] == "NOT_A_CONTRACT" or not c["is_contract"]:
        run.skipped += ["watch", "audit"]
        return run.finish("not_a_contract", "nothing to watch or audit")
    changed, flags = False, []
    if monitor:
        w, fail = run.attempt("watch", CONTRACT_ROUTES["watch"], {"contract_address": contract_address},
            required=("ok", "service", "watch_version", "contract", "network",
                      "status", "current", "delta"))
        if fail: return run.failed(fail)
        if w["status"] not in ("baseline_established", "delta"):
            return run.finish("fail_closed", {"kind": "unknown_watch_status", "status": w["status"]})
        delta = w["delta"] if isinstance(w["delta"], dict) else {}
        flags = [f for f in _CHANGE_FLAGS if delta.get(f)]
        changed = bool(delta.get("changed")) or bool(flags)
    else:
        run.skipped.append("watch")
    if endpoint_url and (audit_endpoint or changed):
        a, fail = run.attempt("audit", CONTRACT_ROUTES["audit"], {"endpoint_url": endpoint_url},
            required=("ok", "service", "audit_version", "target", "verdict",
                      "summary", "terms_observed", "checks", "probes_used", "scope_note"))
        if fail: return run.failed(fail)
        if a["verdict"] not in ("SECURE", "FINDINGS", "EXPOSED"):
            return run.finish("fail_closed", {"kind": "unknown_audit_verdict", "verdict": a["verdict"]})
        return run.finish("escalated" if changed else "audited",
                          changed=changed, change_flags=flags, audit_verdict=a["verdict"])
    run.skipped.append("audit")
    return run.finish("changed" if changed else "triaged",
                      changed=changed, change_flags=flags, verdict=c["verdict"])


# --- counterparty-dd ---
COUNTERPARTY_ROUTES = {"company": "stall-row/v1/company-lookup",
          "report": "stall-row/v1/counterparty-report",
          "repo": "stall-row/v1/repo-vitals"}
COUNTERPARTY_PRICES_CENTS = {"company": 3, "report": 10, "repo": "0.5"}  # captured 2026-12-15

def counterparty_dd(call, *, pay_to, budget_cents, company_query=None, country=None,
             require_company_match=True, chain=None, token_address=None,
             service_url=None, listing_url=None, repo=None, prices_cents=None):
    # The report is the expensive leg (10c). If the caller named a company
    # and it does not resolve, do not buy a report about a payTo whose
    # claimed identity is ambiguous -- unless the caller says otherwise.
    run = _Run(call, budget_cents, prices_cents, COUNTERPARTY_PRICES_CENTS)
    if company_query:
        co, fail = run.attempt("company", COUNTERPARTY_ROUTES["company"],
            _payload(query=company_query, country=country),
            required=("query", "status", "confidence", "company", "candidates",
                      "sources", "attribution", "limits"))
        if fail: return run.failed(fail)
        if co["status"] not in ("matched", "ambiguous", "no_match"):
            return run.finish("fail_closed", {"kind": "unknown_company_status", "status": co["status"]})
        if require_company_match and co["status"] != "matched":
            run.skipped += ["report", "repo"]
            return run.finish("identity_unresolved",
                f"company lookup {co['status']}; report not bought (set require_company_match=False to proceed anyway)",
                candidates=co["candidates"])
    else:
        run.skipped.append("company")
    rep, fail = run.attempt("report", COUNTERPARTY_ROUTES["report"],
        _payload(pay_to=pay_to, chain=chain, token_address=token_address,
                 service_url=service_url, listing_url=listing_url),
        required=("pay_to", "generated_at", "legs_ok", "legs"))
    if fail: return run.failed(fail)
    if not isinstance(rep["legs_ok"], list) or not rep["legs_ok"]:
        run.skipped.append("repo")
        return run.finish("fail_closed", {"kind": "no_report_legs_ok",
                                          "legs_failed": rep.get("legs_failed", [])})
    degraded = bool(rep.get("legs_failed") or rep.get("legs_unavailable"))
    if not repo:
        run.skipped.append("repo")
        return run.finish("degraded" if degraded else "complete", degraded=degraded)
    rv, fail = run.attempt("repo", COUNTERPARTY_ROUTES["repo"], {"repo": repo},
        required=("repo", "stars", "forks", "open_issues", "archived", "health_score", "verdict"))
    if fail:  # repo vitals are supporting evidence, not the DD itself
        return run.finish("degraded", {"repo_leg_failed": fail}, degraded=True)
    return run.finish("degraded" if degraded else "complete", degraded=degraded,
                      repo_archived=rv["archived"], repo_health_score=rv["health_score"])


# --- tx-investigation ---
TX_ROUTES = {"decode": "stall-row/v1/tx-decoder",
          "receipt": "stall-row/v1/receipt-verify"}
TX_PRICES_CENTS = {"decode": "0.5", "receipt": "0.2"}  # captured 2026-12-15

def tx_investigation(call, *, tx_hash, budget_cents, receipt_predicate=None,
             expect_pay_to=None, expect_amount_units=None, prices_cents=None):
    # receipt-verify answers a USDC-Transfer question. Captured decoder
    # status is a free string (example "success") with no enum, so this
    # code invents no status values: by default the receipt leg runs only
    # when the decoder actually returned ERC-20 transfers. A caller who
    # knows more (e.g. only a specific token) passes receipt_predicate,
    # called with the decoder result.
    run = _Run(call, budget_cents, prices_cents, TX_PRICES_CENTS)
    d, fail = run.attempt("decode", TX_ROUTES["decode"], {"tx_hash": tx_hash},
        required=("tx_hash", "value_eth", "status", "erc20_transfers", "summary"))
    if fail: return run.failed(fail)
    if not isinstance(d["tx_hash"], str) or not isinstance(tx_hash, str) \
            or d["tx_hash"].lower() != tx_hash.lower():
        return run.finish("fail_closed", {"kind": "tx_hash_mismatch", "returned": d["tx_hash"]})
    if not isinstance(d["erc20_transfers"], list):
        return run.finish("fail_closed", {"kind": "untyped_transfers"})
    want = receipt_predicate(d) if receipt_predicate else bool(d["erc20_transfers"])
    if not want:
        run.skipped.append("receipt")
        return run.finish("decoded_only",
            "no ERC-20 transfers for the receipt verifier to verify"
            if not receipt_predicate else "caller receipt_predicate declined")
    r, fail = run.attempt("receipt", TX_ROUTES["receipt"], {"tx_hash": tx_hash},
        required=("tx_hash", "network", "payer", "pay_to", "amount_units", "settled"))
    if fail: return run.failed(fail)
    if not isinstance(r["tx_hash"], str) or r["tx_hash"].lower() != tx_hash.lower():
        return run.finish("fail_closed", {"kind": "receipt_tx_hash_mismatch",
                                          "returned": r["tx_hash"]})
    mismatches = []
    if expect_pay_to and (r["pay_to"] or "").lower() != expect_pay_to.lower():
        mismatches.append("pay_to")
    if expect_amount_units is not None and r["amount_units"] != expect_amount_units:
        mismatches.append("amount_units")
    if mismatches:
        return run.finish("mismatch", {"fields": mismatches}, settled=r["settled"])
    return run.finish("settled" if r["settled"] else "not_settled", settled=r["settled"])


# --- research-ingest ---
RESEARCH_ROUTES = {"page": "stall-row/v1/page-to-markdown",
          "company": "stall-row/v1/company-lookup",
          "repo": "stall-row/v1/repo-vitals"}
RESEARCH_PRICES_CENTS = {"page": "0.5", "company": 3, "repo": "0.5"}  # captured 2026-12-15
_RESEARCH_REQUIRED = {"page": ("url", "final_url", "markdown", "word_count"),
             "company": ("query", "status", "confidence", "company", "candidates",
                         "sources", "attribution", "limits"),
             "repo": ("repo", "stars", "forks", "open_issues", "archived",
                      "health_score", "verdict")}

def research_ingest(call, *, budget_cents, url=None, company_query=None, country=None,
             repo=None, order=("page", "company", "repo"), prices_cents=None):
    # Research legs are independent evidence, unlike the pack's gates:
    # one leg failing or not fitting the remaining budget must not throw
    # away the others. Legs run in caller priority order; an unaffordable
    # leg is skipped and cheaper later legs still run.
    wanted = {}
    if url: wanted["page"] = {"url": url}
    if company_query: wanted["company"] = _payload(query=company_query, country=country)
    if repo: wanted["repo"] = {"repo": repo}
    if not wanted: raise ValueError("supply at least one of url, company_query, repo")
    if len(order) != len(RESEARCH_ROUTES) or set(order) != set(RESEARCH_ROUTES):
        raise ValueError("order must be a permutation of page/company/repo")
    run = _Run(call, budget_cents, prices_cents, RESEARCH_PRICES_CENTS)
    failures = {}
    for name in order:
        if name not in wanted:
            run.skipped.append(name); continue
        _, fail = run.attempt(name, RESEARCH_ROUTES[name], wanted[name], required=_RESEARCH_REQUIRED[name])
        if fail:
            failures[name] = fail
            run.results.pop(name, None)
    flags = []
    co = run.results.get("company")
    if co and co["status"] == "ambiguous": flags.append("company_ambiguous")
    if co and co["status"] == "no_match": flags.append("company_no_match")
    if run.results.get("repo", {}).get("archived"): flags.append("repo_archived")
    if run.results.get("page", {}).get("word_count") == 0: flags.append("page_empty")
    status = "complete" if not failures else "partial" if run.results else "failed"
    return run.finish(status, failures=failures, flags=flags)


# --- seller-repair-loop ---
SELLER_REPAIR_ROUTES = {"grade": "list-smith/v1/grade",
          "fix": "list-smith/v1/fix",
          "recheck": "stall-row/v1/recheck"}
SELLER_REPAIR_PRICES_CENTS = {"grade": 3, "fix": 10, "recheck": "0.5"}  # captured 2026-12-15
_GRADE_FIELDS = ("resource_url", "graded_at", "reachable", "http_status",
                 "x402_valid", "terms", "extension_present", "sdk_validation",
                 "schema_quality", "defects", "score", "fix_available")

def seller_repair(call, *, resource_url, budget_cents, sample_output=None,
             name=None, category=None, mode=None, prices_cents=None):
    # Phase 1 only. The repaired package must be deployed by the seller
    # before a recheck means anything, so recheck is a separate function
    # below -- the old list bought it in the same breath as the fix.
    run = _Run(call, budget_cents, prices_cents, SELLER_REPAIR_PRICES_CENTS)
    g, fail = run.attempt("grade", SELLER_REPAIR_ROUTES["grade"],
        _payload(resource_url=resource_url, sample_output=sample_output),
        required=_GRADE_FIELDS)
    if fail: return run.failed(fail)
    if not isinstance(g["defects"], list):
        return run.finish("fail_closed", {"kind": "untyped_defects"})
    if not g["defects"]:
        run.skipped += ["fix", "recheck"]
        return run.finish("clean", "grade returned no defects; fix not bought", score=g["score"])
    if not g["fix_available"]:
        run.skipped += ["fix", "recheck"]
        return run.finish("not_repairable_here",
            "defects present but fix_available is False (no valid challenge to repair against)",
            defects=g["defects"], score=g["score"])
    if sample_output is None:
        # Captured fix input requires sample_output; do not pay 10c to
        # discover a validation error, and never fabricate a sample.
        run.skipped += ["fix", "recheck"]
        return run.finish("needs_sample_output",
            "fix requires one real sample_output from the endpoint", defects=g["defects"])
    f, fail = run.attempt("fix", SELLER_REPAIR_ROUTES["fix"],
        _payload(resource_url=resource_url, sample_output=sample_output,
                 name=name, category=category, mode=mode),
        required=("resource_url", "graded_at", "ok", "failure",
                  "score_before", "defects", "package", "notes"))
    if fail: return run.failed(fail)
    run.skipped.append("recheck")
    if not f["ok"] or not f["package"]:
        return run.finish("fix_failed", {"failure": f["failure"]})
    return run.finish("repair_ready",
        "seller deploys the package, then calls recheck_repair(); nothing was deployed here",
        score_before=f["score_before"])

def recheck_repair(call, *, resource_url, budget_cents, watch_id=None, prices_cents=None):
    """Phase 2, after the seller says the repair is deployed."""
    run = _Run(call, budget_cents, prices_cents, SELLER_REPAIR_PRICES_CENTS)
    r, fail = run.attempt("recheck", SELLER_REPAIR_ROUTES["recheck"],
        _payload(url=resource_url, watch_id=watch_id),
        required=("watch_id", "url", "kind", "status", "changes",
                  "current", "checked_at", "summary"))
    if fail: return run.failed(fail)
    if r["status"] not in ("BASELINE", "UNCHANGED", "CHANGED"):
        return run.finish("fail_closed", {"kind": "unknown_recheck_status", "status": r["status"]})
    return run.finish(r["status"].lower(), changes=r["changes"],
                      note="CHANGED shows the surface moved; re-grade to prove defects are gone")


# --- agent-card-launch ---
AGENT_CARD_ROUTES = {"card": "stall-row/v1/card-smith",
          "grade": "list-smith/v1/grade",
          "check": "route-verdict/v1/check"}
AGENT_CARD_PRICES_CENTS = {"card": 3, "grade": 3, "check": 3}  # captured 2026-12-15

def agent_card_launch(call, *, budget_cents, card=None, name=None, description=None,
             skills=None, resource_url=None, allow_card_defects=False,
             prices_cents=None):
    # A supplied card is graded; otherwise one is generated from fields.
    # Listing grade / trust check are bought only for a structurally
    # valid card (or explicit caller override) and only when a resource
    # URL exists -- and the trust check is skipped for a route the grade
    # already showed unreachable or not x402-valid.
    if card is None and not (name and description):
        raise ValueError("supply card=... to grade, or name+description to generate")
    run = _Run(call, budget_cents, prices_cents, AGENT_CARD_PRICES_CENTS)
    payload = ({"mode": "grade", "card": card} if card is not None else
               _payload(mode="generate", name=name, description=description, skills=skills))
    c, fail = run.attempt("card", AGENT_CARD_ROUTES["card"], payload, required=("mode", "validation"))
    if fail: return run.failed(fail)
    val = c["validation"]
    if not isinstance(val, dict) or not all(k in val for k in ("valid_structure", "score", "defects")):
        return run.finish("fail_closed", {"kind": "untyped_validation"})
    if not val["valid_structure"] and not allow_card_defects:
        run.skipped += ["grade", "check"]
        return run.finish("card_needs_work", {"defects": val["defects"]}, card_score=val["score"])
    if not resource_url:
        run.skipped += ["grade", "check"]
        return run.finish("card_ready", "no resource_url supplied; listing legs not bought",
                          card_score=val["score"])
    g, fail = run.attempt("grade", AGENT_CARD_ROUTES["grade"], {"resource_url": resource_url},
        required=("resource_url", "graded_at", "reachable", "http_status",
                  "x402_valid", "terms", "extension_present", "sdk_validation",
                  "schema_quality", "defects", "score", "fix_available"))
    if fail: return run.failed(fail)
    if not g["reachable"] or not g["x402_valid"]:
        run.skipped.append("check")
        return run.finish("route_not_ready",
            {"reachable": g["reachable"], "x402_valid": g["x402_valid"], "defects": g["defects"]})
    k, fail = run.attempt("check", AGENT_CARD_ROUTES["check"], {"resource_url": resource_url},
        required=("resource_url", "checked_at", "verdict", "score", "reasons",
                  "liveness", "terms", "schema_quality", "catalog", "diff"))
    if fail: return run.failed(fail)
    if k["verdict"] not in ("TRUSTED", "CAUTION", "AVOID"):
        return run.finish("fail_closed", {"kind": "unknown_verdict", "verdict": k["verdict"]})
    return run.finish("launch_ready" if k["verdict"] == "TRUSTED" and not g["defects"]
                      else "launch_with_findings",
                      trust_verdict=k["verdict"], listing_defects=g["defects"])
