// AI SDK 5+ shape (inputSchema, not v4 parameters) per retrieved sources; pin `ai` version at publish.
// TS toolchain / ai / zod NOT installed here — this file is uncompiled; core.js is the tested core.
import { tool } from "ai";
import { z } from "zod";
import { callRoute } from "./core.js";
export const verdictRowTools = (opts: { payingFetch?: typeof fetch; maxUsd?: number } = {}) => ({
  checkX402Endpoint: tool({ description: "Check an x402 endpoint before paying it ($0.03; unpaid returns 402 challenge)",
    inputSchema: z.object({ resource_url: z.string().url() }),
    execute: async (input) => callRoute("checkX402Endpoint", input, opts) }),
  tokenVerdict: tool({ description: "Base token risk verdict ($0.02)",
    inputSchema: z.object({ address: z.string() }),
    execute: async (input) => callRoute("tokenVerdict", input, opts) }),
  recheck: tool({ description: "Recheck an x402 resource for drift ($0.005)",
    inputSchema: z.object({ url: z.string().url() }),
    execute: async (input) => callRoute("recheck", input, opts) }),
});
// Server-only. Set a step limit (stopWhen) and maxUsd cap in your app; payingFetch is your own x402 client.
