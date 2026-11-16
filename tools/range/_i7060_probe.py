import json, urllib.request, urllib.error

BASE = "http://127.0.0.1:8890"

def req(method, path, body=None, headers=None):
    url = BASE + path
    data = None
    h = {"User-Agent": "i7060-probe"}
    if headers:
        h.update(headers)
    if body is not None:
        data = json.dumps(body).encode()
        h["Content-Type"] = "application/json"
    r = urllib.request.Request(url, data=data, headers=h, method=method)
    try:
        with urllib.request.urlopen(r, timeout=8) as resp:
            b = resp.read().decode("utf-8", "replace")
            return resp.status, b
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode("utf-8", "replace")
    except Exception as e:
        return "ERR", str(e)

print("=== /health ===")
print(req("GET", "/health"))
print("=== / ===")
print(req("GET", "/"))
print("=== /api/openapi.json ===")
print(req("GET", "/api/openapi.json"))

# Enumerate password-reset related endpoints on the LIVE server
reset_paths = [
    "/api/password/reset", "/api/password/forgot", "/api/forgot", "/api/forgot-password",
    "/api/reset", "/api/reset-password", "/api/change-password", "/api/user/password",
    "/api/user/password/reset", "/api/password/reset/request", "/api/login/reset",
    "/api/account/password", "/api/password", "/api/users/password/reset",
    "/api/auth/reset", "/api/auth/forgot", "/forgot", "/reset", "/password/reset",
]
methods = ["POST", "GET", "PUT"]
print("=== reset endpoint enumeration (live) ===")
for p in reset_paths:
    for m in methods:
        st, b = req(m, p, body={"username": "alice", "email": "alice@example.com"} if m in ("POST","PUT") else None)
        # 404 with {"error":"not found"} => route not implemented
        print(f"{m:4} {p:35} -> {st} {b[:120]}")
