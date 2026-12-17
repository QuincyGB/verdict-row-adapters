"""Verdict Row buyer SDK, workflow pack and OpenAI tool schemas.

Offline by design: no network, signing, keys or payment in this package.
The buyer injects their own x402 client and pays for their own calls.
"""
from .core import (Budget, Breaker, cache_ok, contract, error_action, fresh,
                   metric, pace, parse_challenge, reconcile, redact,
                   retry_decision)
from .helpers import (dependency_drift, gas_decision, pack_status,
                      price_benchmark, validate_input, watchlist_alerts,
                      watchlist_diff)
def __getattr__(name):
    # Lazy so `python3 -m verdict_row_buyer.cli` runs without a warning.
    if name in ("decide_policy", "plan_cost", "route_intent"):
        from . import cli
        return getattr(cli, name)
    raise AttributeError(name)

__version__ = "0.1.0"
__all__ = ["Budget", "Breaker", "cache_ok", "contract", "decide_policy",
           "dependency_drift", "error_action", "fresh", "gas_decision",
           "metric", "pace", "pack_status", "parse_challenge", "plan_cost",
           "price_benchmark", "reconcile", "redact", "retry_decision",
           "route_intent", "validate_input", "watchlist_alerts",
           "watchlist_diff"]
