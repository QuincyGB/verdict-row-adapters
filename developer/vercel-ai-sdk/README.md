# Vercel AI SDK tools (example)

Three Verdict Row tools to copy into your own app. The JavaScript core
(`core.js`) is tested offline with mocked fetch; `tools.ts` is NOT compiled
against pinned `ai`/`zod` versions and may need adjustment for your AI SDK
version (AI SDK 5+ `inputSchema` shape). Server-only. Unpaid by default:
a 402 challenge is returned, not paid. Paid use needs your own injected
paying fetch / x402 client, a step limit, and your own spend cap. Prices in
`core.js` are a 2026-12-14 capture; re-read the live 402 before paying.
No registry package, no traction claim.
