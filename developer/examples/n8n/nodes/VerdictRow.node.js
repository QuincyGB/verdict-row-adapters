// UNVERIFIED / self-hosted scope. Real n8n node shape (description+execute), but not
// scaffolded with n8n-node CLI, not linted/scanned, TS build not done — do that before publish.
import {callRoute,ROUTES} from "../core.js";
export class VerdictRow{
 description={displayName:"Verdict Row",name:"verdictRow",group:["transform"],version:1,description:"x402 endpoint/token checks; unpaid by default, 402 challenge returned",defaults:{name:"Verdict Row"},inputs:["main"],outputs:["main"],properties:[
  {displayName:"Operation",name:"operation",type:"options",options:Object.keys(ROUTES).map(k=>({name:k,value:k})),default:"recheck"},
  {displayName:"Target",name:"target",type:"string",default:""},
  {displayName:"Max USD",name:"maxUsd",type:"number",default:0.05},
  {displayName:"Payment Signature (optional, pre-signed)",name:"paymentSignature",type:"string",typeOptions:{password:true},default:""}]};
 async execute(){const items=this.getInputData(),out=[];
  for(let i=0;i<items.length;i++){const op=this.getNodeParameter("operation",i),t=this.getNodeParameter("target",i);
   out.push({json:await callRoute(op,{[ROUTES[op].field]:t},{maxUsd:this.getNodeParameter("maxUsd",i),paymentSignature:this.getNodeParameter("paymentSignature",i)||null})});}
  return [out];}
}
