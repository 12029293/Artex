import json, base64, hmac, hashlib, time, urllib.request, urllib.error
BASE = "http://127.0.0.1:8890"
SECRET = b"range-demo-secret-do-not-reuse"
def b64u(b): return base64.urlsafe_b64encode(b).rstrip(b"=").decode()
def jwt(payload):
    h = b64u(json.dumps({"alg":"HS256","typ":"JWT"},separators=(",",":")).encode())
    p = b64u(json.dumps(payload,separators=(",",":")).encode())
    s = b64u(hmac.new(SECRET, f"{h}.{p}".encode(), hashlib.sha256).digest())
    return f"{h}.{p}.{s}"
tok = jwt({"sub":"alice","role":"user","tenant":"t1","exp":int(time.time())+3600})
def req(method, path, body=None, headers=None):
    data = json.dumps(body).encode() if body is not None else None
    h = dict(headers or {})
    if data: h.setdefault("Content-Type","application/json")
    r = urllib.request.Request(BASE+path, data=data, headers=h, method=method)
    try:
        with urllib.request.urlopen(r, timeout=8) as resp: return resp.status, resp.read(400).decode("utf-8","replace").replace("\n"," ")
    except urllib.error.HTTPError as e: return e.code, e.read(400).decode("utf-8","replace").replace("\n"," ")
    except Exception as e: return "ERR", str(e)[:100]
A = {"Authorization":"Bearer "+tok}
for lbl,m,p,b,h in [
 ("orders/1 alice(exp)", "GET","/api/orders/1",None,A),
 ("orders/2 alice(exp) IDOR", "GET","/api/orders/2",None,A),
 ("coupon NOPE alice(exp)", "POST","/api/coupon/redeem",{"code":"NOPE"},A),
 ("fetch alice(exp) no url", "GET","/api/fetch",None,A),
 ("orders/1 anon", "GET","/api/orders/1",None,None),
]:
    s,bb = req(m,p,b,h); print("%-30s %-5s %-24s -> %s %s" % (lbl,m,p,s,bb[:160]))
