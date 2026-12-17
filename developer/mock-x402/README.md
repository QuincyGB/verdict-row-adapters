# Mock x402 server (test only)

Standard-library localhost mock for testing 402 -> sign -> retry ->
`PAYMENT-RESPONSE` handling offline. TEST payTo only, fake stub settlement
that says so, error modes for expired / wrong-amount / 502. Never point a
real signer or real funds at it.

Run: `python3 mock_server.py [port]` (default 8402, 127.0.0.1)
Test: `python3 -m unittest test_c10.py`
