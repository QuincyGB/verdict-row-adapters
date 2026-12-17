# Verdict Row developer pack

Operator: Verdict Row. Licence: the MIT licence of this repository.

Local helper code and examples for Verdict Row x402 routes. No usage,
customer, traction, uptime or SLA claim is made for anything here. Prices
and route lists in examples are dated captures (2026-12-14/15); before
paying anything, re-read live discovery and the actual 402 challenge and
pin payTo, asset, network and amount. Nothing here holds a private key:
paid calls need your own x402 client/signer, and you pay for your own calls.

| Directory | Status |
|---|---|
| `buyer-pack/` | Offline Python buyer SDK + CLI, nine workflows, OpenAI function schemas. Local tests only; no network, signing or payment code; not tested against a live paid call or a real framework app. Not on PyPI. |
| `vercel-ai-sdk/` | Example. JavaScript core tested offline; TypeScript wrapper NOT compiled against pinned `ai`/`zod`. |
| `collections/` | Postman + Bruno collections, 43 routes as captured 2026-12-14. No native signing; replace placeholders before paying. |
| `mock-x402/` | Localhost mock x402 server, TEST payTo only, fake stub settlement. |
| `github-action/` | Composite GitHub Action subdirectory (unpaid 402 status guard by default). Not listed on GitHub Marketplace; status check only, not deep challenge validation. |
| `examples/n8n/` | UNVERIFIED self-hosted example. Signing not proven; not on npm, not n8n verified/Cloud. |
| `examples/dify/` | UNVALIDATED example. Dify SDK wrapper untested, no validator/.difypkg run, not submitted. |
| `examples/cloudflare-agents/` | UNCOMPILED example with TODOs. Exact current Cloudflare Agents signatures must be verified before use; nothing deployed. |
