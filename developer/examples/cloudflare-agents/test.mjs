import assert from "node:assert"; import {callRoute,ROUTES} from "./core.js";
const mock=(status,body)=>async()=>({ok:status<300,status,text:async()=>JSON.stringify(body)});
assert.equal(Object.keys(ROUTES).length,3);
assert.equal((await callRoute("recheck",{url:"https://x.example"},{fetchFn:mock(402,{x402Version:2})})).paymentRequired,true);
assert.equal((await callRoute("checkX402Endpoint",{resource_url:"https://x.example"},{fetchFn:mock(200,{verdict:"OK"}),maxUsd:0.01})).error,"price_above_cap");
assert.equal((await callRoute("tokenVerdict",{address:"0x0"},{payingFetch:mock(200,{verdict:"CAUTION"})})).data.verdict,"CAUTION");
console.log("OK mocked core");
