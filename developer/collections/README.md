# Postman + Bruno collections

43 Verdict Row x402 routes as captured 2026-12-14. Routes and prices can
change; re-read live discovery and the actual 402 challenge before paying.
An unpaid call returns 402 `PAYMENT-REQUIRED`. Neither collection signs:
set `PAYMENT_SIGNATURE` only from your own x402 signer, never a private key.
Sample inputs are examples; placeholders such as `owner/repository` and
`pin_REPLACE_BEFORE_PAYING` must be replaced before a paid call. No keys
included, no traction claim.

Test (offline): `python3 -m unittest test_c09.py`
