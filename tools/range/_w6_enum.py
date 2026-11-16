import json, urllib.request, urllib.error, time

BASE = "http://127.0.0.1:8890"
opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))

def req(method, path, headers=None, body=None):
    h = dict(headers or {})
    data = None
    if body is not None:
        data = json.dumps(body).encode(); h["Content-Type"] = "application/json"
    r = urllib.request.Request(BASE + path, data=data, headers=h, method=method)
    try:
        with opener.open(r, timeout=6) as resp:
            return resp.status, resp.read(300).decode("utf-8", "replace").replace("\n", " ")
    except urllib.error.HTTPError as e:
        return e.code, e.read(300).decode("utf-8", "replace").replace("\n", " ")
    except Exception as e:
        return "ERR", repr(e)[:120]

paths = [
 "/", "/health", "/api/openapi.json", "/openapi.json", "/swagger.json", "/api/swagger.json",
 "/swagger", "/docs", "/api/docs", "/redoc", "/api", "/api/health", "/static/", "/index.html",
 "/favicon.ico", "/api/spec", "/api/routes", "/api/login", "/api/logout", "/api/user/profile",
 "/api/user", "/api/users", "/api/orders", "/api/orders/1", "/api/orders/abc", "/api/fetch",
 "/admin", "/api/internal/debug", "/__level", "/media/logo.txt", "/api/render/run",
 "/api/import", "/api/render/template", "/api/coupon/redeem", "/api/coupon", "/robots.txt",
 "/api/v1/orders/1", "/api/debug",
]
print("level:", req("GET", "/health"))
print(f"{'path':28} {'GET':>18} {'POST':>18} {'PUT':>10}")
for p in paths:
    g = req("GET", p)
    po = req("POST", p, body={})
    pu = req("PUT", p, body={})
    print(f"{p:28} {str(g[0])+':'+g[1][:60]:>18} {str(po[0])+':'+po[1][:45]:>18} {pu[0]:>10}")
