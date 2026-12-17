import sys,pathlib,io,urllib.error
sys.path.insert(0,str(pathlib.Path(__file__).parent/'tools')); from core import call
class Resp(io.BytesIO): status=200
assert call('https://x.example',opener=lambda r: Resp(b'{"verdict":"OK"}'))['data']['verdict']=='OK'
assert call('https://x.example',max_usd=0.01)['error']=='price_above_cap'
def boom(r): raise urllib.error.HTTPError(r.full_url,402,'pay',{},None)
assert call('https://x.example',opener=boom)['paymentRequired']
print('OK dify core mocked')
