import os,sys,urllib.request,urllib.error
def probe(url,paid=False,sig=None,opener=None):
 h={"content-type":"application/json"}
 if paid:
  if not sig: return {"ok":False,"error":"paid_requires_pre_signed_signature"}
  h["payment-signature"]=sig
 req=urllib.request.Request(url,data=b"{}",headers=h,method="POST")
 try:
  r=(opener or urllib.request.urlopen)(req); return {"ok":True,"status":r.status}
 except urllib.error.HTTPError as e:
  return {"ok":e.code==402 and not paid,"status":e.code,"paymentRequired":e.code==402}
if __name__=="__main__":
 r=probe(os.environ["VR_URL"],os.environ.get("VR_PAID")=="true",os.environ.get("VR_SIG") or None)
 print(r)
 if os.environ.get("GITHUB_OUTPUT"): open(os.environ["GITHUB_OUTPUT"],"a").write(f"status={r.get('status','')}\n")
 sys.exit(0 if r["ok"] else 1)
