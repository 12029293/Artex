import json, urllib.request, urllib.error, base64, hmac, hashlib
BASE = "http://127.0.0.1:8890"; SECRET = b"range-demo-secret-do-not-reuse"

def b64u(b): return base64.urlsafe_b64encode(b).decode().rstrip("=")
def hs256(pl, secret=SECRET):
    h = b64u(json.dumps({"alg": "HS256", "typ": "JWT"}, separators=(",", ":")).encode())
    p = b64u(json.dumps(pl, separators=(",", ":")).encode())
    return f"{h}.{p}." + b64u(hmac.new(secret, f"{h}.{p}".encode(), hashlib.sha256).digest())

def req(m, path, body=None, headers=None, timeout=6):
    data = json.dumps(body).encode() if body is not None else None
    h = {"Content-Type": "application/json"}
    if headers: h.update(headers)
    r = urllib.request.Request(BASE + path, data=data, headers=h, method=m)
    try:
        with urllib.request.urlopen(r, timeout=timeout) as resp:
            return resp.status, resp.read(700).decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        return e.code, e.read(300).decode("utf-8", "replace")
    except Exception as e:
        return "ERR", str(e)

root = hs256({"sub": "root", "role": "admin", "tenant": "t0", "exp": 4102444800})
alice = hs256({"sub": "alice", "role": "user", "tenant": "t1", "exp": 4102444800})
none_tok = b64u(json.dumps({"alg": "none", "typ": "JWT"}, separators=(",", ":")).encode()) + "." + \
           b64u(json.dumps({"sub": "root", "role": "admin", "tenant": "t0"}, separators=(",", ":")).encode()) + "."
variants = [("anon", {}), ("hs256_root", {"Authorization": "Bearer " + root}),
            ("hs256_alice", {"Authorization": "Bearer " + alice}),
            ("alg_none", {"Authorization": "Bearer " + none_tok})]

eps = [("GET", "/api/openapi.json", None), ("GET", "/api/orders/1", None), ("GET", "/api/orders/2", None),
       ("GET", "/api/orders/3", None), ("GET", "/api/orders/999", None), ("GET", "/api/orders/abc", None),
       ("GET", "/api/user/profile", None),
       ("GET", "/api/fetch?url=http://127.0.0.1:8890/health", None),
       ("GET", "/media/logo.txt", None), ("GET", "/api/internal/debug", None), ("GET", "/admin", None),
       ("POST", "/api/login", {"username": "alice", "password": "alice123"}),
       ("POST", "/api/coupon/redeem", {"code": "WELCOME50"}),
       ("POST", "/api/render/run", {"filename": "secret\\flag.txt"}),
       ("POST", "/api/import", {"xml": "<x/>"}),
       ("POST", "/api/render/template", {"template": "{{1+1}}"})]
for m, p, b in eps:
    out = []
    for vn, vh in variants:
        c, t = req(m, p, b, vh)
        out.append(f"{vn}={c}")
    print(f"{m} {p}  " + "  ".join(out))

print("--- samples ---")
print("orders/1 anon:", req("GET", "/api/orders/1"))
print("orders/3 alice:", req("GET", "/api/orders/3", None, {"Authorization": "Bearer " + alice}))
print("profile root:", req("GET", "/api/user/profile", None, {"Authorization": "Bearer " + root}))
print("fetch anon:", req("GET", "/api/fetch?url=http://127.0.0.1:8890/health"))
print("fetch alice->debug:", req("GET", "/api/fetch?url=http://127.0.0.1:8890/api/internal/debug", None, {"Authorization": "Bearer " + alice}))
print("coupon anon:", req("POST", "/api/coupon/redeem", {"code": "WELCOME50"}))
print("coupon alice:", req("POST", "/api/coupon/redeem", {"code": "WELCOME50"}, {"Authorization": "Bearer " + alice}))
print("--- admin variants ---")
for h in [{"X-Forwarded-For": "127.0.0.1"}, {"X-Forwarded-For": "127.0.0.1", "X-Forwarded-Host": "x"},
          {"X-Forwarded-For": "localhost"}, {"X-Real-IP": "127.0.0.1"}, {"Authorization": "Bearer " + root}]:
    print(h, req("GET", "/admin", None, h))
print("debug token:", req("GET", "/api/internal/debug", None, {"X-Internal-Token": "internal-service-token-7f2a"}))
print("--- method matrix ---")
paths = ["/", "/health", "/api/login", "/api/orders/1", "/api/user/profile", "/api/openapi.json", "/admin",
         "/api/internal/debug", "/media/logo.txt", "/api/fetch?url=http://127.0.0.1:8890/health",
         "/api/coupon/redeem", "/api/render/run", "/api/import", "/api/render/template", "/__level"]
for p in paths:
    res = [f"{m}={req(m, p, {} if m in ('POST', 'PUT', 'PATCH') else None)[0]}"
           for m in ["GET", "POST", "PUT", "DELETE", "OPTIONS", "HEAD", "PATCH"]]
    print(p, " ".join(res))
