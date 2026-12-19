// Verify Verdict Row recheck change-webhook deliveries (Node >= 18).
//
// The production scheme (see webhook.py in this folder for the full
// notes): header `X-Recheck-Signature: sha256=<hex>` is HMAC-SHA256
// over the RAW request body, keyed with your subscription secret.
// Header `X-Recheck-Event-Id` mirrors the body's "event_id". There is
// no timestamp/freshness window — deduplicate on event_id for replay
// protection. Verify against the raw bytes as received; never
// re-serialize a parsed body before verifying.

import crypto from "node:crypto";

export const TEST_SECRET = "test-secret-only-not-production";

export function sign(body, secret = TEST_SECRET) {
  const mac = crypto.createHmac("sha256", secret).update(body).digest("hex");
  return `sha256=${mac}`;
}

export function verify(body, signatureHeader, eventIdHeader, secret = TEST_SECRET, seen = null) {
  if (!signatureHeader || !signatureHeader.startsWith("sha256=")) {
    return [false, "missing or malformed X-Recheck-Signature header"];
  }
  const expected = sign(body, secret);
  const a = Buffer.from(signatureHeader);
  const b = Buffer.from(expected);
  if (a.length !== b.length || !crypto.timingSafeEqual(a, b)) {
    return [false, "bad signature"];
  }
  let payload;
  try {
    payload = JSON.parse(body.toString("utf-8"));
  } catch {
    return [false, "body is not valid JSON"];
  }
  const eventId = payload.event_id;
  if (!eventId) return [false, "payload carries no event_id"];
  if (eventIdHeader && eventIdHeader !== eventId) {
    return [false, "X-Recheck-Event-Id does not match payload event_id"];
  }
  if (seen !== null) {
    if (seen.has(eventId)) return [false, "replayed event_id"];
    seen.add(eventId);
  }
  return [true, "ok"];
}

// Self-test (node verifier.mjs --selftest): sign + verify the same
// production-shaped fixture the Python harness uses, including the
// exact signature the production formula produces for it.
if (process.argv.includes("--selftest")) {
  const payload = {
    event_id: "evt_9f2c1a7b",
    event: "recheck.changed",
    seq: 41,
    record_id: "rec_9f2c1a7b",
    record_hash: "0".repeat(64),
    watch_id: "watch_example",
    url: "https://token-verdict.verdictrow.com/v1/verdict",
    checked_at: "2026-12-18T00:00:00Z",
    field_changes: [
      { field: "pay_to", before: "0xaaa", after: "0xbbb",
        detail: "pay_to changed: 0xaaa -> 0xbbb." },
    ],
    record: { status: "CHANGED" },
  };
  // Production serializes with json.dumps(..., sort_keys=True) and
  // Python's default separators (", " between items, ": " after
  // keys); reproduce that byte shape exactly.
  const pyDumps = (v) => {
    if (v === null) return "null";
    if (typeof v === "boolean") return v ? "true" : "false";
    if (typeof v === "number") return String(v);
    if (typeof v === "string") return JSON.stringify(v);
    if (Array.isArray(v)) return `[${v.map(pyDumps).join(", ")}]`;
    const keys = Object.keys(v).sort();
    return `{${keys.map((k) => `${JSON.stringify(k)}: ${pyDumps(v[k])}`).join(", ")}}`;
  };
  const body = Buffer.from(pyDumps(payload), "utf-8");
  const sig = sign(body);
  const seen = new Set();
  const [ok, why] = verify(body, sig, payload.event_id, TEST_SECRET, seen);
  const [ok2, why2] = verify(body, sig, payload.event_id, TEST_SECRET, seen);
  if (!ok || ok2 || why2 !== "replayed event_id") {
    console.error("SELFTEST FAILED", { ok, why, ok2, why2, sig });
    process.exit(1);
  }
  console.log(`SELFTEST OK signature=${sig}`);
}
