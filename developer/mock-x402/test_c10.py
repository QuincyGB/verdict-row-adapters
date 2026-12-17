import base64,json,sys,threading,unittest,urllib.request,urllib.error
from http.server import HTTPServer
from pathlib import Path
sys.path.insert(0,str(Path(__file__).parent))
from mock_server import H,TEST_PAYTO
class T(unittest.TestCase):
 @classmethod
 def setUpClass(cls):
  cls.srv=HTTPServer(("127.0.0.1",0),H); cls.port=cls.srv.server_address[1]
  threading.Thread(target=cls.srv.serve_forever,daemon=True).start()
 @classmethod
 def tearDownClass(cls): cls.srv.shutdown()
 def post(self,headers=None):
  req=urllib.request.Request(f"http://127.0.0.1:{self.port}/v1/verdict",data=b"{}",headers={"Content-Type":"application/json",**(headers or {})},method="POST")
  try:
   with urllib.request.urlopen(req,timeout=5) as r: return r.status,dict(r.headers),r.read()
  except urllib.error.HTTPError as e: return e.code,dict(e.headers),e.read()
 def test_flow(self):
  s,h,b=self.post(); self.assertEqual(s,402)
  chal=json.loads(base64.b64decode(h["PAYMENT-REQUIRED"])); self.assertEqual(chal["accepts"][0]["payTo"],TEST_PAYTO)
  sig=base64.b64encode(json.dumps({"amount":"20000","expires":9999999999}).encode()).decode()
  s,h,b=self.post({"PAYMENT-SIGNATURE":sig}); self.assertEqual(s,200); self.assertIn("PAYMENT-RESPONSE",h)
  bad=base64.b64encode(json.dumps({"amount":"1","expires":9999999999}).encode()).decode()
  self.assertEqual(self.post({"PAYMENT-SIGNATURE":bad})[0],402)
if __name__=="__main__": unittest.main()
