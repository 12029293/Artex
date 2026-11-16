import json, urllib.request
B="http://127.0.0.1:8890"
def req(path, method="GET", body=None, headers=None):
    data = json.dumps(body).encode() if body is not None else None
    h = {"Content-Type":"application/json"}
    if headers: h.update(headers)
    r = urllib.request.Request(B+path, data=data, headers=h, method=method)
    try:
        with urllib.request.urlopen(r, timeout=8) as resp:
            return resp.status, resp.read().decode()
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode()

print("HEALTH", req("/health"))
print("LOGIN", req("/api/login","POST",{"username":"alice","password":"alice123"}))
print("LOGIN_ROOT", req("/api/login","POST",{"username":"root","password":"S3cr3t-R00t!2026"}))
