"""C10 local mock x402 server + stub facilitator (stdlib only).
Mechanism: buyer devs test 402->sign->retry->PAYMENT-RESPONSE offline.
Gate: publish location. Dedup: fixture_stall is internal degraded fixture;
RV /sandbox is status only. Honesty: TEST payTo labelled, NEVER ops payTo;
stub settlement is fake and says so; error modes expired/wrong-amount/502.
Run: python3 mock_server.py [port]  (default 8402, localhost)
"""
import base64,json,sys
from http.server import BaseHTTPRequestHandler,HTTPServer
TEST_PAYTO="0x000000000000000000000000000000000000dEaD"  # TEST ONLY, labelled
ROUTES={"/v1/verdict":{"amount":"20000","price":"$0.02"},"/v1/check":{"amount":"30000","price":"$0.03"}}
def challenge(path):
 return {"x402Version":2,"error":"payment required","resource":{"url":f"http://127.0.0.1{path}","mimeType":"application/json"},
  "accepts":[{"scheme":"exact","network":"eip155:8453","amount":ROUTES[path]["amount"],"asset":"0x833589fCD6eDb6E08f4c7C32D4f71b54bdA02913","payTo":TEST_PAYTO,"maxTimeoutSeconds":300,"extra":{"mock":True,"warning":"TEST payTo, not production"}}]}
def stub_verify(sig,path):
 """sig = base64 JSON {amount,expires} in mock mode."""
 try: o=json.loads(base64.b64decode(sig))
 except Exception: return False,"unparseable mock signature"
 if o.get("expires",0)<1: return False,"expired"
 if str(o.get("amount"))!=ROUTES[path]["amount"]: return False,"wrong amount"
 return True,"ok"
class H(BaseHTTPRequestHandler):
 def log_message(self,*a): pass
 def do_POST(self):
  length=int(self.headers.get("Content-Length") or 0); self.rfile.read(length)
  if self.path not in ROUTES: return self._j(404,{"error":"not_found","mock":True})
  sig=self.headers.get("PAYMENT-SIGNATURE") or self.headers.get("X-PAYMENT")
  if not sig:
   body=json.dumps(challenge(self.path)).encode()
   self.send_response(402); self.send_header("PAYMENT-REQUIRED",base64.b64encode(body).decode()); self.send_header("Content-Type","application/json"); self.end_headers(); return self.wfile.write(body)
  ok,why=stub_verify(sig,self.path)
  if not ok: return self._j(402,{"error":why,"settled":False,"mock":True})
  if self.headers.get("X-Mock-Upstream")=="502": return self._j(502,{"error":"upstream_unavailable","settled":False,"mock":True})
  resp=base64.b64encode(json.dumps({"success":True,"mock":True,"tx":"0xMOCK","network":"eip155:8453"}).encode()).decode()
  body=json.dumps({"mock":True,"result":"ok","warning":"stub settlement, no real payment"}).encode()
  self.send_response(200); self.send_header("PAYMENT-RESPONSE",resp); self.send_header("Content-Type","application/json"); self.end_headers(); self.wfile.write(body)
 def _j(self,code,obj):
  body=json.dumps(obj).encode(); self.send_response(code); self.send_header("Content-Type","application/json"); self.end_headers(); self.wfile.write(body)
if __name__=="__main__":
 port=int(sys.argv[1]) if len(sys.argv)>1 else 8402
 print(f"mock x402 on 127.0.0.1:{port} TEST payTo {TEST_PAYTO}")
 HTTPServer(("127.0.0.1",port),H).serve_forever()
