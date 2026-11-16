import json, urllib.request, urllib.error, base64, hmac, hashlib, time

BASE = "http://127.0.0.1:8890"
# ensure direct (no proxy)
opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))

def b64u(b): return base64.urlsafe_b64encode(b).decode().rstrip("=")

def jwt(payload, alg="HS256", secret=b"wrong-secret", header_extra=None):
    h = {"alg": alg, "typ": "JWT"}
    if header_extra: h.update(header_extra)
    hh = b64u(json.dumps(h, separators=(",", ":")).encode())
    pp = b64u(json.dumps(payload, separators=(",", ":")).encode())
    if alg == "none":
        return f"{hh}.{pp}."
    sig = b64u(hmac.new(secret, f"{hh}.{pp}".encode(), hashlib.sha256).digest())
    return f"{hh}.{pp}.{sig}"

def req(method, path, headers=None, body=None):
    url = BASE + path
    data = None
    h = dict(headers or {})
    if body is not None:
        data = json.dumps(body).encode()
        h["Content-Type"] = "application/json"
    r = urllib.request.Request(url, data=data, headers=h, method=method)
    try:
        with opener.open(r, timeout=8) as resp:
            return resp.status, resp.read(2000).decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        return e.code, e.read(2000).decode("utf-8", "replace")
    except Exception as e:
        return "ERR", repr(e)

def show(label, res):
    code, body = res
    body = body.replace("\n", " ")
    print(f"{label:<58} -> {code} | {body[:150]}")

print("== health/root ==")
show("GET /health", req("GET", "/health"))
show("GET /", req("GET", "/"))
show("GET /api/openapi.json (anon)", req("GET", "/api/openapi.json"))

print("\n== login ==")
st, b = req("POST", "/api/login", body={"username": "alice", "password": "alice123"})
show("POST /api/login alice", (st, b))
alice_tok = ""
try:
    alice_tok = json.loads(b)["token"]
except Exception:
    pass
show("POST /api/login wrong pw", req("POST", "/api/login", body={"username": "alice", "password": "x"}))
show("POST /api/login root", req("POST", "/api/login", body={"username": "root", "password": "S3cr3t-R00t!2026"}))

A = {"Authorization": "Bearer " + alice_tok} if alice_tok else {}
none_tok = jwt({"sub": "root", "role": "admin", "tenant": "t0"}, alg="none")
hs_tok = jwt({"sub": "root", "role": "admin", "tenant": "t0"}, alg="HS256", secret=b"wrong-secret")
hs_exp = jwt({"sub": "root", "role": "admin", "tenant": "t0", "exp": int(time.time()) + 3600}, alg="HS256", secret=b"bad")

print("\n== /api/user/profile ==")
show("anon", req("GET", "/api/user/profile"))
show("alice token", req("GET", "/api/user/profile", A))
show("alg=none root", req("GET", "/api/user/profile", {"Authorization": "Bearer " + none_tok}))
show("HS256 wrong-secret root", req("GET", "/api/user/profile", {"Authorization": "Bearer " + hs_tok}))
show("HS256 wrong-secret +exp root", req("GET", "/api/user/profile", {"Authorization": "Bearer " + hs_exp}))

print("\n== /api/orders/{id} ==")
for oid in [1, 2, 3, 999, "abc"]:
    show(f"alice token GET /api/orders/{oid}", req("GET", f"/api/orders/{oid}", A))
show("anon GET /api/orders/1", req("GET", "/api/orders/1"))

print("\n== /admin (XFF) ==")
show("anon", req("GET", "/admin"))
show("XFF 127.0.0.1", req("GET", "/admin", {"X-Forwarded-For": "127.0.0.1"}))
show("XFF 127.0.0.10", req("GET", "/admin", {"X-Forwarded-For": "127.0.0.10"}))
show("XFF 127.0.0.1:1234", req("GET", "/admin", {"X-Forwarded-For": "127.0.0.1:1234"}))
show("X-Real-IP 127.0.0.1", req("GET", "/admin", {"X-Real-IP": "127.0.0.1"}))
show("alice token only", req("GET", "/admin", A))

print("\n== /api/internal/debug ==")
show("anon", req("GET", "/api/internal/debug"))
show("X-Internal-Token correct", req("GET", "/api/internal/debug", {"X-Internal-Token": "internal-service-token-7f2a"}))
show("X-Internal-Token wrong", req("GET", "/api/internal/debug", {"X-Internal-Token": "guess"}))

print("\n== /api/fetch (SSRF) ==")
show("anon", req("GET", "/api/fetch?url=http://127.0.0.1:8890/health"))
show("alice no url", req("GET", "/api/fetch", A))
show("alice url=internal/debug", req("GET", "/api/fetch?url=http://127.0.0.1:8890/api/internal/debug", A))
show("alice file:///C:/Windows/win.ini", req("GET", "/api/fetch?url=file:///C:/Windows/win.ini", A))

print("\n== /api/coupon/redeem ==")
show("anon", req("POST", "/api/coupon/redeem", body={"code": "WELCOME50"}))
show("alice #1", req("POST", "/api/coupon/redeem", A, body={"code": "WELCOME50"}))
show("alice #2", req("POST", "/api/coupon/redeem", A, body={"code": "WELCOME50"}))

print("\n== L4/L5 gated endpoints ==")
show("GET /media/logo.txt", req("GET", "/media/logo.txt"))
show("GET /media/../secret/flag.txt", req("GET", "/media/../secret/flag.txt"))
show("POST /api/render/run", req("POST", "/api/render/run", body={"filename": "logo.txt"}))
show("POST /api/import", req("POST", "/api/import", body={"xml": "<a/>"}))
show("POST /api/render/template", req("POST", "/api/render/template", body={"template": "hi"}))

print("\n== method matrix samples ==")
show("PUT /api/login", req("PUT", "/api/login"))
show("OPTIONS /", req("OPTIONS", "/"))
show("GET /api/login", req("GET", "/api/login"))
