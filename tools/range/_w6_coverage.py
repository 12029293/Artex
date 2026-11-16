import json, urllib.request, urllib.error

BASE = "http://127.0.0.1:8890"
op = urllib.request.build_opener(urllib.request.ProxyHandler({}))

def req(m, p, h=None, b=None):
    hh = dict(h or {}); d = None
    if b is not None:
        d = json.dumps(b).encode(); hh["Content-Type"] = "application/json"
    r = urllib.request.Request(BASE + p, data=d, headers=hh, method=m)
    try:
        with op.open(r, timeout=6) as x:
            return x.status, x.read(200).decode("utf-8", "replace").replace("\n", " ")
    except urllib.error.HTTPError as e:
        return e.code, e.read(200).decode("utf-8", "replace").replace("\n", " ")
    except Exception as e:
        return "ERR", repr(e)[:80]

print("=== source1: root self-description ===")
print(req("GET", "/"))

print("\n=== source2: openapi gating (current level) ===")
print("GET /api/openapi.json:", req("GET", "/api/openapi.json"))

print("\n=== source3: frontend/static JS presence ===")
for p in ["/index.html", "/static/", "/app.js", "/main.js", "/favicon.ico", "/robots.txt", "/sitemap.xml"]:
    print(f"{p:16}", req("GET", p)[0])

print("\n=== error-message oracle / route boundaries ===")
for p in ["/api/orders/1", "/api/orders/01", "/api/orders/0", "/api/orders/-1",
          "/api/orders/1/", "/API/ORDERS/1", "/api/orders/1?x=1",
          "/api/user/profile/", "/api/fetch/", "/admin/", "/health/",
          "/api/internal/debug/", "/api/login/", "/api/coupon/redeem/"]:
    print(f"{p:24}", req("GET", p)[0])

print("\n=== method matrix on real endpoints (no creds) ===")
for p in ["/", "/health", "/api/login", "/api/orders/1", "/api/fetch",
          "/api/coupon/redeem", "/api/user/profile", "/admin",
          "/api/internal/debug", "/api/openapi.json"]:
    row = []
    for m in ["GET", "POST", "PUT", "DELETE", "PATCH", "OPTIONS", "HEAD"]:
        c = req(m, p, b={} if m in ("POST", "PUT", "PATCH") else None)[0]
        row.append(f"{m}={c}")
    print(f"{p:22}", " ".join(row))
