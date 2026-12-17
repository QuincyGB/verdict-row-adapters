# x402 unpaid guard (GitHub Action subdirectory)

Composite action that makes one request and, by default, passes only on a
402 response status. That is a status check, not deep challenge/schema
validation. Paid mode is off by default and takes only a pre-signed header
from your own signer; never put a wallet private key in CI. Not listed on
GitHub Marketplace. See `WORKFLOW.md`. Note the guard posts an empty JSON
body, so use it on routes that return 402 before body validation, or adapt
`guard.py` for your route.
