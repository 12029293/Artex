import json, urllib.request, urllib.error

BASE = "http://127.0.0.1:8890"

def req(method, path, body=None, headers=None, raw=None):
    data = None
    if raw is not None:
        data = raw
    elif body is not None:
        data = json.dumps(body).encode()
    h = {"User-Agent": "probe"}
    if body is not None or raw is not None:
        h["Content-Type"] = "application/json"
    if headers:
        h.update(headers)
    r = urllib.request.Request(BASE + path, data=data, headers=h, method=method)
    try:
        with urllib.request.urlopen(r, timeout=8) as resp:
            return resp.status, dict(resp.headers), resp.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        return e.code, dict(e.headers), e.read().decode("utf-8", "replace")
    except Exception as e:
        return "ERR", {}, str(e)

# Candidate password reset / forgot / account endpoints
candidates = [
    "/api/password/reset", "/api/password/forgot", "/api/password/change",
    "/api/password", "/api/forgot", "/api/forgot-password", "/api/reset",
    "/api/reset-password", "/api/reset_password", "/api/user/password",
    "/api/user/password/reset", "/api/user/forgot", "/api/account/password",
    "/api/account/reset", "/api/auth/reset", "/api/auth/forgot",
    "/reset", "/forgot", "/forgot-password", "/password/reset",
    "/api/register", "/api/signup", "/api/user/register",
    "/api/logout", "/api/session", "/api/token/refresh", "/api/refresh",
    "/api/verify", "/api/email/verify", "/api/users", "/api/user",
]
for path in candidates:
    sg, hg, bg = req("GET", path)
    sp, hp, bp = req("POST", path, {})
    print(f"GET  {path:32} -> {sg}  {bg.replace(chr(10),' ')[:100]}")
    print(f"POST {path:32} -> {sp}  {bp.replace(chr(10),' ')[:100]}")

print("\n=== login response headers + Set-Cookie check ===")
st, h, b = req("POST", "/api/login", {"username": "alice", "password": "alice123"})
print("status", st)
print("headers:", json.dumps(h, ensure_ascii=False))
print("has Set-Cookie:", any(k.lower() == "set-cookie" for k in h))
print("body:", b.replace("\n", " ")[:200])

print("\n=== /response headers on GET / and /admin ===")
for p in ["/", "/health", "/admin", "/api/user/profile"]:
    st, h, b = req("GET", p, headers={"X-Forwarded-For": "127.0.0.1"})
    print(p, st, "Set-Cookie:", any(k.lower() == "set-cookie" for k in h), "hdrs:", list(h.keys()))
