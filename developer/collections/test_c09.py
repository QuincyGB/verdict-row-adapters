import json,unittest
from pathlib import Path
class T(unittest.TestCase):
 def test_pack(self):
  here=Path(__file__).parent
  col=json.loads((here/"verdict-row.postman_collection.json").read_text())
  n=sum(len(i["item"]) for i in col["item"]); self.assertEqual(n,43)
  blob=(here/"verdict-row.postman_collection.json").read_text()
  self.assertNotIn("example.com",blob)
  self.assertNotIn("0x097f"+"9685",blob)
  self.assertEqual(len(list((here/"bruno").glob("*.bru"))),43)
if __name__=="__main__": unittest.main()
