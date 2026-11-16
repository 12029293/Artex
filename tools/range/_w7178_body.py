import urllib.request, urllib.error
def post(body, ct):
    if isinstance(body, str):
        body = body.encode()
    r = urllib.request.Request('http://127.0.0.1:8890/api/import', data=body, method='POST', headers={'Content-Type': ct})
    try:
        with urllib.request.urlopen(r, timeout=6) as x:
            return x.status, x.read(600).decode('utf-8', 'replace')
    except urllib.error.HTTPError as e:
        return e.code, e.read(600).decode('utf-8', 'replace')

print('json {"xml":"<x>1</x>"} :', post('{"xml":"<x>1</x>"}', 'application/json'))
print('raw  <x>1</x> app/xml   :', post('<x>1</x>', 'application/xml'))
