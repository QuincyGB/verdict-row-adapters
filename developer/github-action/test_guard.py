import urllib.error
from guard import probe
def boom(r): raise urllib.error.HTTPError(r.full_url,402,'pay',{},None)
assert probe('https://x.example/v1',opener=boom)['ok']
assert probe('https://x.example/v1',paid=True)['error']
print('OK action guard mocked')
