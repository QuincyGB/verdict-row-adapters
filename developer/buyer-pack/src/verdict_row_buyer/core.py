"""Verdict Row buyer SDK core.

No network, no signing, no keys: signing and payment stay in the buyer's
own x402 client. Money is Decimal internally so half-cent routes do not
drift (0.5c x 3 must be exactly 1.5c).
"""
import base64, binascii, json, math, re, time
from collections import Counter
from decimal import Decimal, InvalidOperation

def _dec(v, what):
    if isinstance(v, bool):
        raise ValueError(f"{what} is not a number: {v!r}")
    try:
        d = Decimal(str(v))
    except (InvalidOperation, ValueError):
        raise ValueError(f"{what} is not a number: {v!r}")
    if not d.is_finite():
        raise ValueError(f"{what} must be finite")
    return d

_B64 = re.compile(r"^[A-Za-z0-9+/=_-]+$")

def parse_challenge(h):
    """Decode a base64 (standard or urlsafe, padding optional) 402
    challenge header into a dict. Strict charset: garbage embedded in an
    otherwise valid header is rejected, not silently discarded."""
    if isinstance(h, bytes):
        h = h.decode("ascii", "strict")
    if not isinstance(h, str) or not h.strip():
        raise ValueError("empty challenge header")
    s = h.strip()
    if not _B64.match(s) or ("+" in s or "/" in s) and ("-" in s or "_" in s):
        raise ValueError("challenge header is not clean base64")
    core = s.rstrip("=")
    if "=" in core or len(core) % 4 == 1:
        raise ValueError("challenge header has invalid base64 padding")
    core += "=" * (-len(core) % 4)
    try:
        raw = base64.b64decode(core, altchars=b"-_", validate=False)
        obj = json.loads(raw)
    except (binascii.Error, ValueError, UnicodeDecodeError) as e:
        raise ValueError(f"undecodable challenge header: {e}") from e
    if not isinstance(obj, dict):
        raise ValueError("challenge is not a JSON object")
    return obj

class Budget:
    """Fail-closed spend cap. Negative caps/spends are rejected."""
    def __init__(self, cap_cents):
        self._cap = _dec(cap_cents, "cap_cents")
        if self._cap < 0:
            raise ValueError("cap_cents must be >= 0")
        self._spent = Decimal(0)
    @property
    def cap(self): return float(self._cap)
    @property
    def spent(self): return float(self._spent)
    @property
    def remaining(self): return float(self._cap - self._spent)
    def can_afford(self, cents):
        n = _dec(cents, "cents")
        return n >= 0 and self._spent + n <= self._cap
    def spend(self, cents):
        n = _dec(cents, "cents")
        if n < 0:
            raise ValueError("spend must be >= 0")
        if self._spent + n > self._cap:
            raise ValueError(f"budget: {n}c would exceed cap {self._cap}c (spent {self._spent}c)")
        self._spent += n
        return self.remaining

def retry_decision(status, attempt, paid=False, max_attempts=3):
    if attempt < 0 or max_attempts < 1:
        raise ValueError("bad attempt counts")
    if paid:
        return "verify_receipt_first"  # never blindly re-pay
    if status == 429:
        return "backoff" if attempt < max_attempts else "stop"
    return "retry" if status in (502, 503, 504) and attempt < max_attempts else "stop"

class Breaker:
    def __init__(self, n=3):
        if isinstance(n, bool) or not isinstance(n, int) or n < 1:
            raise ValueError("breaker threshold must be an integer >= 1")
        self.n = n; self.f = 0
    def record(self, ok): self.f = 0 if ok else self.f + 1
    @property
    def open(self): return self.f >= self.n

def pace(last, now, min_gap=1.0):
    if min_gap < 0:
        raise ValueError("min_gap must be >= 0")
    return max(0.0, min_gap - (now - last))

def error_action(status):
    return {400: "fix_input", 401: "stop", 402: "pay_if_policy", 403: "stop",
            404: "fix_route", 405: "fix_method", 413: "shrink_body",
            422: "fix_input", 429: "backoff",
            500: "retry_unpaid_only", 502: "retry_unpaid_only",
            503: "retry_unpaid_only", 504: "retry_unpaid_only"}.get(status, "stop")

def cache_ok(ts, now, ttl, clock_skew=0):
    # A timestamp from the future is not fresh; it is a bad clock or bad data.
    return ttl >= 0 and -clock_skew <= (now - ts) <= ttl

def fresh(as_of, now, max_age, clock_skew=0):
    return cache_ok(as_of, now, max_age, clock_skew)

def contract(obj, required):
    return isinstance(obj, dict) and all(k in obj for k in required)

# Order matters: JSON-style secrets and 130-hex signatures first, or a
# 64-hex rule eats half of a signature and leaves the rest in the log.
# 40-hex addresses are public identifiers and are kept.
_SECRET_KEYS = (r"payment-signature|x-payment|authorization|api[_-]?key|"
                r"access[_-]?token|secret|password|private[_-]?key")
_REDACTIONS = [
    (re.compile(r'(?i)("(?:' + _SECRET_KEYS + r')"\s*:\s*)"(?:[^"\\]|\\.)*"'),
     r'\1"<redacted>"'),
    (re.compile(r"0x[0-9a-fA-F]{130}\b"), "0x<signature-redacted>"),
    (re.compile(r"0x[0-9a-fA-F]{64}\b"), "0x<hash-or-key-redacted>"),
    (re.compile(r"(?i)\b(bearer)\s+[A-Za-z0-9._~+/=-]{8,}"), r"\1 <redacted>"),
    (re.compile(r"(?i)\b(" + _SECRET_KEYS + r")\b\s*[:=]\s*\S+"),
     r"\1: <redacted>"),
    (re.compile(r"\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\b"),
     "<jwt-redacted>"),
]

def redact(text):
    if not isinstance(text, str):
        raise TypeError("redact expects text")
    for pattern, repl in _REDACTIONS:
        text = pattern.sub(repl, text)
    return text

def metric(name, value, ts=None):
    if not name or not isinstance(name, str):
        raise ValueError("metric name required")
    if isinstance(value, float) and not math.isfinite(value):
        raise ValueError("metric value must be finite")
    return {"name": name, "value": value, "ts": int(time.time() if ts is None else ts)}

def reconcile(local, receipts):
    """Multiset reconciliation: duplicates count, and receipts nobody
    recorded locally are surfaced as unexpected."""
    lo, rc = Counter(local), Counter(receipts)
    expand = lambda c: sorted(x for x, n in c.items() for _ in range(n))
    return {"matched": expand(lo & rc), "missing": expand(lo - rc),
            "unexpected": expand(rc - lo)}
