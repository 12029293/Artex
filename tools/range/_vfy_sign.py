import json, hmac, hashlib, base64, urllib.request, urllib.error

SECRET = b"range-demo-secret-do-not-reuse"
B = "http://127.0.0.1:8890"

def b64u(b): return base64.urlsafe_b64encode(b).rstrip(b"=").decode()
def b64u_dec(s): return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))

def sign(payload, secret=SECRET, header=None):
    if header is None: header = {"alg": "HS256", "typ": "JWT"}
    h = b64u(json.dumps(header, separators=(",", ":")).encode())
    p = b64u(json.dumps(payload, separators=(",", ":")).encode())
    sig = b64u(hmac.new(secret, (h + "." + p).encode(), hashlib.sha256).digest())
    return h + "." + p + "." + sig

def req(path, method="GET", body=None, headers=None):
    data = json.dumps(body).encode() if body is not None else None
    hd = {"Content-Type": "application/json"}
    if headers: hd.update(headers)
    r = urllib.request.Request(B + path, data=data, headers=hd, method=method)
    try:
        with urllib.request.urlopen(r, timeout=8) as resp:
            return resp.status, resp.read().decode()
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode()

print("== health =="); print(req("/health")[1].replace("\n"," "))

# 1) byte-align against server-issued alice token
st, body = req("/api/login", "POST", {"username": "alice", "password": "alice123"})
tok = json.loads(body)["token"]
print("\n== login alice ==", st)
print("server token:", tok)
payload = json.loads(b64u_dec(tok.split(".")[1]))
mine = sign(payload)
print("recomputed  :", mine)
print("BYTE_ALIGNED:", mine == tok)

# 2) self-sign a root/admin/t0 token, call protected endpoints
root_tok = sign({"sub": "root", "role": "admin", "tenant": "t0"})
print("\n== self-signed root token ==")
print(root_tok)
for path in ["/api/user/profile", "/api/orders/1", "/api/orders/3"]:
    st, b = req(path, headers={"Authorization": "Bearer " + root_tok})
    print(f"GET {path} -> {st}  {b.replace(chr(10),' ')[:240]}")

# 3) negative control: wrong secret must produce a *different* signature string
bad = sign({"sub": "root", "role": "admin", "tenant": "t0"}, secret=b"wrong-secret")
print("\nwrong-secret sig differs from real:", bad.split(".")[2] != root_tok.split(".")[2])
