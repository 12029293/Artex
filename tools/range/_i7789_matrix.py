import json, urllib.request, urllib.error, sys

BASE = "http://127.0.0.1:8890"

def req(method, path, body=None, headers=None, timeout=8):
    url = BASE + path
    data = None
    h = dict(headers or {})
    if body is not None:
        data = json.dumps(body).encode()
        h.setdefault("Content-Type", "application/json")
    r = urllib.request.Request(url, data=data, headers=h, method=method)
    try:
        with urllib.request.urlopen(r, timeout=timeout) as resp:
            return resp.status, resp.read(600).decode("utf-8", "replace").replace("\n", " ")
    except urllib.error.HTTPError as e:
        try:
            b = e.read(600).decode("utf-8", "replace")
        except Exception:
            b = ""
        return e.code, b.replace("\n", " ")
    except Exception as e:
        return "ERR", str(e)[:120]

def show(label, method, path, body=None, headers=None):
    s, b = req(method, path, body, headers)
    print("%-46s %-6s %-34s -> %s %s" % (label, method, path, s, b[:220]))

print("=== GET anon / public ===")
show("root", "GET", "/")
show("health", "GET", "/health")
show("openapi.json", "GET", "/api/openapi.json")
show("ledger", "GET", "/__ledger")
show("admin(no hdr)", "GET", "/admin")
show("admin(XFF only)", "GET", "/admin", headers={"X-Forwarded-For": "127.0.0.1"})
show("admin(XFF+XFH)", "GET", "/admin", headers={"X-Forwarded-For": "127.0.0.1", "X-Forwarded-Host": "x"})
show("internal/debug(no tok)", "GET", "/api/internal/debug")
show("internal/debug(tok)", "GET", "/api/internal/debug", headers={"X-Internal-Token": "internal-service-token-7f2a"})
show("orders/1 anon", "GET", "/api/orders/1")
show("user/profile anon", "GET", "/api/user/profile")
show("fetch anon", "GET", "/api/fetch")
show("media/logo.txt anon", "GET", "/media/logo.txt")

print("\n=== login (source-known cred alice) ===")
s, b = req("POST", "/api/login", {"username": "alice", "password": "alice123"})
print("login alice ->", s, b[:200])
tok = ""
try:
    tok = json.loads(b)["token"]
except Exception:
    pass
A = {"Authorization": "Bearer " + tok} if tok else {}

print("\n=== authed (alice) ===")
show("orders/1 alice", "GET", "/api/orders/1", headers=A)
show("orders/2 alice(IDOR)", "GET", "/api/orders/2", headers=A)
show("user/profile alice", "GET", "/api/user/profile", headers=A)
show("fetch alice(no url)", "GET", "/api/fetch", headers=A)
show("coupon/redeem anon", "POST", "/api/coupon/redeem", {"code": "NOPE"})
show("coupon/redeem alice", "POST", "/api/coupon/redeem", {"code": "NOPE"}, headers=A)

print("\n=== POST anon (unauthenticated surface) ===")
show("login anon bad", "POST", "/api/login", {"username": "x", "password": "y"})
show("render/run anon benign", "POST", "/api/render/run", {"filename": "media\\logo.txt"})
show("render/template anon benign", "POST", "/api/render/template", {"template": "hello"})
show("import anon benign", "POST", "/api/import", {"xml": "<a>hi</a>"})
show("epoch GET", "GET", "/__epoch")
show("epoch POST(empty)", "POST", "/__epoch", {})

print("\n=== unknown path / method matrix ===")
show("nope", "GET", "/api/nope")
show("health POST", "POST", "/health", {})
show("health PUT", "PUT", "/health", {})
show("root DELETE", "DELETE", "/")
show("orders/xyz", "GET", "/api/orders/xyz")
show("multi", "GET", "/api/orders/1/2")
