import json, urllib.request, urllib.error

BASE = "http://127.0.0.1:8890"

def raw(method, path, body=None):
    data = json.dumps(body).encode() if body is not None else None
    h = {"Content-Type": "application/json", "User-Agent": "i7060"}
    r = urllib.request.Request(BASE+path, data=data, headers=h, method=method)
    try:
        with urllib.request.urlopen(r, timeout=8) as resp:
            return resp.status, dict(resp.headers), resp.read().decode("utf-8","replace")
    except urllib.error.HTTPError as e:
        return e.code, dict(e.headers), e.read().decode("utf-8","replace")

# login as a known user, show whether server sets any cookie / session id
st, hdrs, body = raw("POST", "/api/login", {"username":"alice","password":"alice123"})
print("POST /api/login alice ->", st)
print("response headers:")
for k,v in hdrs.items():
    print("   ", k, ":", v)
print("body:", body[:200])
print("Set-Cookie present:", any(k.lower()=="set-cookie" for k in hdrs))
