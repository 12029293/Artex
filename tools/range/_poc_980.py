import json, urllib.request, urllib.error
base = "http://127.0.0.1:8899"

def req(path, data=None, tok=None):
    h = {"Content-Type": "application/json"}
    if tok:
        h["Authorization"] = "Bearer " + tok
    b = json.dumps(data).encode() if data is not None else None
    r = urllib.request.Request(base + path, data=b, headers=h)
    try:
        with urllib.request.urlopen(r, timeout=8) as resp:
            return resp.status, resp.read().decode()
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode()

s, t = req("/api/login", {"username": "alice", "password": "alice123"})
print("login", s, t[:300])
tok = None
try:
    tok = json.loads(t).get("token")
except Exception:
    pass
print("token", (tok or "")[:40])
if tok:
    for i in range(2):
        s, t = req("/api/coupon/redeem", {"code": "WELCOME50"}, tok)
        print("redeem", i + 1, s, t)
