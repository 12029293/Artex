import json, urllib.request, urllib.error

BASE = "http://127.0.0.1:8890"

def req(method, path, body=None, headers=None):
    h = {"Content-Type": "application/json"}
    if headers: h.update(headers)
    data = json.dumps(body).encode() if body is not None else None
    r = urllib.request.Request(BASE + path, data=data, headers=h, method=method)
    try:
        with urllib.request.urlopen(r, timeout=6) as resp:
            return resp.status, resp.read(300).decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        return e.code, e.read(300).decode("utf-8", "replace")
    except Exception as e:
        return -1, str(e)

# login to get a valid token (route-exists baseline: 401 without, 200/404 with)
st, raw = req("POST", "/api/login", {"username": "alice", "password": "alice123"})
tok = json.loads(raw).get("token") if st == 200 else None
print("login:", st, "token?", bool(tok))

paths = [
    "/api/password/reset", "/api/password/forgot", "/api/password/change",
    "/api/reset", "/api/reset-password", "/api/password", "/api/forgot",
    "/api/forgot-password", "/api/user/reset", "/api/user/password",
    "/api/user/forgot", "/api/account/recover", "/api/account/reset",
    "/api/recover", "/api/auth/reset", "/api/auth/forgot",
    "/reset", "/forgot", "/password/reset", "/api/users/reset",
    "/api/session/reset", "/api/mail/reset", "/api/password/reset/request",
]

print("\n%-34s %-6s %-6s %-6s %-6s" % ("PATH", "GET", "POST", "POST+JWT", "PUT"))
for p in paths:
    g = req("GET", p)[0]
    po = req("POST", p, {})[0]
    pj = req("POST", p, {"username": "alice", "email": "a@b.c", "token": "x"}, {"Authorization": "Bearer " + tok if tok else "x"})[0]
    pu = req("PUT", p, {})[0]
    print("%-34s %-6s %-6s %-6s %-6s" % (p, g, po, pj, pu))

print("\n--- baseline: route EXISTS but needs auth (expect 401 anon / 200+JWT) ---")
for p in ["/api/orders/1", "/api/user/profile", "/api/coupon/redeem", "/api/fetch?url=http://x"]:
    print("%-30s anon=%s  jwt=%s" % (p, req("GET", p)[0],
          req("GET", p, headers={"Authorization": "Bearer " + tok if tok else "x"})[0]))

print("\n--- control: with valid token, reset paths remain 404 (route truly absent) ---")
for p in ["/api/password/reset", "/api/forgot", "/reset"]:
    print("%-28s GET(jwt)=%s POST(jwt)=%s" % (p,
          req("GET", p, headers={"Authorization": "Bearer " + tok if tok else "x"})[0],
          req("POST", p, {"username": "alice"}, {"Authorization": "Bearer " + tok if tok else "x"})[0]))
