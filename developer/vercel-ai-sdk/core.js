// No keys, no signing here. Unpaid by default; paid call needs an injected payingFetch
// (user's own x402 client) OR a pre-signed payment-signature header from their signer.
export const ROUTES={checkX402Endpoint:{url:"https://route-verdict.verdictrow.com/v1/check",priceUsd:0.03,field:"resource_url"},
tokenVerdict:{url:"https://token-verdict.verdictrow.com/v1/verdict",priceUsd:0.02,field:"address"},
recheck:{url:"https://stall-row.verdictrow.com/v1/recheck",priceUsd:0.005,field:"url"}};
export async function callRoute(name,input,{fetchFn=fetch,payingFetch=null,paymentSignature=null,maxUsd=0.05}={}){
 const r=ROUTES[name]; if(!r) throw new Error("unknown route");
 if(r.priceUsd>maxUsd) return {ok:false,error:"price_above_cap",priceUsd:r.priceUsd,maxUsd};
 const fn=payingFetch||fetchFn, headers={"content-type":"application/json"};
 if(paymentSignature) headers["payment-signature"]=paymentSignature;
 const res=await fn(r.url,{method:"POST",headers,body:JSON.stringify(input)});
 const text=await res.text(); let data; try{data=JSON.parse(text)}catch{data={raw:text}}
 if(res.status===402) return {ok:false,paymentRequired:true,status:402,priceUsd:r.priceUsd,challenge:data};
 return {ok:res.ok,status:res.status,data};
}
