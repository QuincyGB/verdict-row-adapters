"""Small buyer-local helpers (SDK components, counted with the SDK).

All offline. Prices, gas readings and pack balances are caller-supplied;
nothing here claims a current price or schedules anything.
"""
import math, re, statistics
from urllib.parse import urlparse
from .core import _dec

_ADDR = re.compile(r"^0x[0-9a-fA-F]{40}$")
_TX = re.compile(r"^0x[0-9a-fA-F]{64}$")

def validate_input(kind, v):
    """Pre-payment input check. Non-strings are invalid, never a crash."""
    if not isinstance(v, str):
        return False
    if kind == "address": return bool(_ADDR.match(v))
    if kind == "tx": return bool(_TX.match(v))
    if kind == "url":
        u = urlparse(v)
        return u.scheme == "https" and bool(u.hostname)
    if kind == "company": return len(v.strip()) >= 2
    return False

def _norm_id(v):
    # EVM addresses are case-insensitive; base58 (Solana) ids are not.
    return v.lower() if isinstance(v, str) and _ADDR.match(v) else v

def dependency_drift(pinned, current):
    """Compare pinned x402 terms with a fresh read. A payTo or asset move
    means stop paying until a human re-pins; amount/network mean review."""
    if not isinstance(pinned, dict) or not isinstance(current, dict):
        raise ValueError("pinned and current must be objects")
    changed = [k for k in ("payTo", "asset", "amount", "network", "scheme")
               if _norm_id(pinned.get(k)) != _norm_id(current.get(k))]
    action = ("stop_paying" if {"payTo", "asset"} & set(changed)
              else "review" if changed else "ok")
    return {"action": action, "changed": changed}

def gas_decision(gas_gwei, threshold_gwei, urgent=False):
    gas, thr = _dec(gas_gwei, "gas_gwei"), _dec(threshold_gwei, "threshold_gwei")
    if gas < 0 or thr < 0:
        raise ValueError("gas values must be >= 0")
    return "run" if urgent or gas <= thr else "defer"

def pack_status(total, used, low=10):
    for name, v in (("total", total), ("used", used), ("low", low)):
        if isinstance(v, bool) or not isinstance(v, int) or v < 0:
            raise ValueError(f"{name} must be an integer >= 0")
    if used > total:
        return {"left": 0, "overused_by": used - total, "action": "reconcile"}
    left = total - used
    return {"left": left, "action": "renew_review" if left <= low else "ok"}

def watchlist_diff(old, new):
    if not isinstance(old, dict) or not isinstance(new, dict):
        raise ValueError("watchlists must be objects")
    return {k: {"was": old.get(k), "now": new.get(k)}
            for k in sorted(set(old) | set(new), key=str) if old.get(k) != new.get(k)}

def watchlist_alerts(old, new):
    return sorted(watchlist_diff(old, new), key=str)

def price_benchmark(price, peers):
    """Median position. Even peer counts use the real median, not the
    upper middle value."""
    p = _dec(price, "price")
    vals = sorted(_dec(x, "peer price") for x in peers)
    if p < 0 or any(v < 0 for v in vals):
        raise ValueError("prices must be >= 0")
    if not vals:
        return {"median": None, "position": "unknown", "n": 0}
    med = statistics.median(vals)
    return {"median": float(med),
            "position": "below" if p < med else "above" if p > med else "at",
            "n": len(vals)}
