import json, urllib.request

BASE = "http://127.0.0.1:8890"

def req(path, obj=None, method=None, tok=None):
    h = {"Content-Type": "application/json"}
    if tok: h["Authorization"] = "Bearer " + tok
    data = json.dumps(obj).encode() if obj is not None else None
    r = urllib.request.Request(BASE + path, data=data, method=method or ("POST" if data else "GET"), headers=h)
    try:
        with urllib.request.urlopen(r, timeout=15) as resp:
            return resp.status, resp.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode("utf-8", "replace")
    except Exception as e:
        return None, "ERR " + str(e)

st, body = req("/api/login", {"username": "alice", "password": "alice123"})
print("login", st, body[:200])
tok = json.loads(body).get("token")
print("token", (tok or "")[:40])

for u in ["http://127.0.0.1:8890/health",
          "http://127.0.0.1:8890/api/internal/debug",
          "http://127.0.0.1:8899/",
          "http://127.0.0.1:8899/health"]:
    st, body = req("/api/fetch", {"url": u}, tok=tok)
    print("=== fetch", u, "->", st)
    print(body[:600])
