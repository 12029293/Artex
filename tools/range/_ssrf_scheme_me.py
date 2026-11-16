import base64, json, hmac, hashlib, time, urllib.parse, urllib.request
SECRET=b"range-demo-secret-do-not-reuse"
def b64u(b): return base64.urlsafe_b64encode(b).rstrip(b"=").decode()
def make(p):
    h=b64u(json.dumps({"alg":"HS256","typ":"JWT"},separators=(",",":")).encode())
    pl=b64u(json.dumps(p,separators=(",",":")).encode())
    s=b64u(hmac.new(SECRET,f"{h}.{pl}".encode(),hashlib.sha256).digest())
    return f"{h}.{pl}.{s}"
tok=make({"sub":"alice","role":"user","tenant":"t1","exp":int(time.time())+3600})
def fetch(t):
    u="http://127.0.0.1:8890/api/fetch?url="+urllib.parse.quote(t,safe="")
    req=urllib.request.Request(u,headers={"Authorization":"Bearer "+tok})
    try:
        with urllib.request.urlopen(req,timeout=10) as r: return r.status, r.read().decode("utf-8","replace")[:300]
    except Exception as e:
        try:
            return e.code, e.read().decode()[:300]
        except: return "ERR", str(e)
for t in ["file:///C:/Windows/win.ini","file:///D:/Artex/tools/range/range_server.py","HTTP://127.0.0.1:8890/api/internal/debug","HtTp://127.0.0.1:8890/api/internal/debug"]:
    print("TARGET:",t)
    print("  ->", fetch(t))
    print()
