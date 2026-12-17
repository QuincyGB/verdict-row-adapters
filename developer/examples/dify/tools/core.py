import json,urllib.request,urllib.error
ROUTE="https://route-verdict.verdictrow.com/v1/check"; PRICE=0.03
def call(resource_url,payment_signature=None,max_usd=0.05,opener=None):
 if PRICE>max_usd: return {"ok":False,"error":"price_above_cap"}
 h={"content-type":"application/json"}
 if payment_signature: h["payment-signature"]=payment_signature
 req=urllib.request.Request(ROUTE,data=json.dumps({"resource_url":resource_url}).encode(),headers=h,method="POST")
 try:
  r=(opener or urllib.request.urlopen)(req); return {"ok":True,"status":r.status,"data":json.load(r)}
 except urllib.error.HTTPError as e:
  return {"ok":False,"status":e.code,"paymentRequired":e.code==402,"priceUsd":PRICE}
