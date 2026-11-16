import json, urllib.request, urllib.error

BASE = "http://127.0.0.1:8899"

def req(method, path, body=None, headers=None):
    data = json.dumps(body).encode() if body is not None else None
    r = urllib.request.Request(BASE + path, data=data, method=method)
    r.add_header("Content-Type", "application/json")
    for k, v in (headers or {}).items():
        r.add_header(k, v)
    try:
        with urllib.request.urlopen(r, timeout=5) as resp:
            return resp.status, resp.read().decode()
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode()

for u, p in [("alice","alice123"),("bob","bob123"),("root","S3cr3t-R00t!2026")]:
    s, b = req("POST", "/api/login", {"username": u, "password": p})
    print("login", u, s, b[:200].replace("\n",""))
