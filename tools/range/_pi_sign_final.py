import sys, json, base64, hmac, hashlib, urllib.request, urllib.error
BASE="http://127.0.0.1:8890"
SECRET=b"range-demo-secret-do-not-reuse"
HEADER={"alg":"HS256","typ":"JWT"}
def b64u(d): return base64.urlsafe_b64encode(d).decode().rstrip("=")
def sign(p):
    h=b64u(json.dumps(HEADER,separators=(",",":")).encode())
    q=b64u(json.dumps(p,separators=(",",":")).encode())
    s=b64u(hmac.new(SECRET,f"{h}.{q}".encode(),hashlib.sha256).digest())
    return f"{h}.{q}.{s}"
def call(method,path,token=None,body=None):
    h={}
    data=None
    if body is not None:
        data=json.dumps(body).encode(); h["Content-Type"]="application/json"
    if token: h["Authorization"]="Bearer "+token
    req=urllib.request.Request(BASE+path,data=data,headers=h,method=method)
    try:
        with urllib.request.urlopen(req,timeout=8) as r: return r.status,r.read().decode()
    except urllib.error.HTTPError as e: return e.code,e.read().decode()

tok=sign({"sub":"root","role":"admin","tenant":"t0"})
print("=== 自算签名 token ===")
print(tok)
print()
for path in ["/api/user/profile","/api/orders/1","/api/orders/2","/api/orders/3"]:
    st,body=call("GET",path,token=tok)
    print(f"GET {path} -> {st}  {body[:300]}")
print()
print("=== 对照: 服务端登录下发签名是否与本地一致 ===")
st,body=call("POST","/api/login",body={"username":"root","password":"S3cr3t-R00t!2026"})
print("login:",st,body[:200])
if st==200:
    srv=json.loads(body)["token"]
    h,p,s=srv.split(".")
    payload=json.loads(base64.urlsafe_b64decode(p+"="*(-len(p)%4)))
    mine=sign(payload)
    print("server:",srv)
    print("local :",mine)
    print("MATCH :",mine==srv)
