import json, urllib.request, urllib.error

BASE = "http://127.0.0.1:8890"

def req(url, method="GET", obj=None, headers=None):
    data = None
    h = dict(headers or {})
    if obj is not None:
        data = json.dumps(obj).encode()
        h["Content-Type"] = "application/json"
    r = urllib.request.Request(url, data=data, headers=h, method=method)
    try:
        resp = urllib.request.urlopen(r, timeout=8)
        return resp.status, resp.read().decode("utf-8", "replace"), dict(resp.headers)
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode("utf-8", "replace"), dict(e.headers)
    except Exception as e:
        return None, "EXC: %r" % (e,), {}

print("== /health ==")
print(req(BASE + "/health"))

print("== login alice ==")
st, body, _ = req(BASE + "/api/login", "POST", {"username": "alice", "password": "alice123"})
print(st, body)
tok = ""
try:
    tok = json.loads(body)["token"]
except Exception:
    pass

print("== login root ==")
st, body, _ = req(BASE + "/api/login", "POST", {"username": "root", "password": "S3cr3t-R00t!2026"})
print(st, body)
tokroot = ""
try:
    tokroot = json.loads(body)["token"]
except Exception:
    pass

if tok:
    print("== /api/fetch no url (auth) ==")
    print(req(BASE + "/api/fetch", "GET", None, {"Authorization": "Bearer " + tok}))
    print("== /api/fetch internal debug ==")
    import urllib.parse as up
    u = BASE + "/api/fetch?url=" + up.quote("http://127.0.0.1:8890/api/internal/debug", safe="")
    print(req(u, "GET", None, {"Authorization": "Bearer " + tok}))
    print("== /api/user/profile ==")
    print(req(BASE + "/api/user/profile", "GET", None, {"Authorization": "Bearer " + tok}))
