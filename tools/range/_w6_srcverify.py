import json, urllib.request, urllib.error, urllib.parse
op = urllib.request.build_opener(urllib.request.ProxyHandler({}))
def req(m, p, h=None, b=None):
    hh = dict(h or {}); d = None
    if b is not None:
        d = json.dumps(b).encode(); hh["Content-Type"] = "application/json"
    r = urllib.request.Request("http://127.0.0.1:8890" + p, data=d, headers=hh, method=m)
    try:
        with op.open(r, timeout=8) as x:
            return x.status, x.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode("utf-8", "replace")

st, b = req("POST", "/api/login", b={"username": "alice", "password": "alice123"})
tok = json.loads(b)["token"]; A = {"Authorization": "Bearer " + tok}
u = urllib.parse.quote("file:///D:/Artex/tools/range/range_server.py", safe="")
st, b = req("GET", "/api/fetch?url=" + u, A)
print("fetch source ->", st)
d = json.loads(b)
body = d.get("body", "")
local = open(r"D:\Artex\tools\range\range_server.py", encoding="utf-8", errors="replace").read()
print("bodylen", len(body), "local_len", len(local))
print("head80:", body[:80].replace("\n", " "))
print("local head match:", local[:len(body)] == body)
print("normalized match:", local.replace("\r\n","\n")[:len(body.replace("\r\n","\n"))] == body.replace("\r\n","\n"))
print("first diff idx:", next((i for i,(a,c) in enumerate(zip(local[:len(body)], body)) if a!=c), None))
i = next((i for i,(a,c) in enumerate(zip(local[:len(body)], body)) if a!=c), 0)
print("local ctx:", repr(local[max(0,i-20):i+40]))
print("body  ctx:", repr(body[max(0,i-20):i+40]))
print("local lines:", len(local.splitlines()))
