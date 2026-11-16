import base64,hashlib,hmac,json,time
def b64u(b):
    return base64.urlsafe_b64encode(b).decode().rstrip("=")
def make(payload, alg="HS256", secret=b"range-demo-secret-do-not-reuse"):
    h=b64u(json.dumps({"alg":alg,"typ":"JWT"},separators=(",",":")).encode())
    p=b64u(json.dumps(payload,separators=(",",":")).encode())
    if alg.lower()=="none":
        return f"{h}.{p}."
    sig=b64u(hmac.new(secret,f"{h}.{p}".encode(),hashlib.sha256).digest())
    return f"{h}.{p}.{sig}"
print(make({"sub":"alice","role":"user","tenant":"t1","exp":int(time.time())+3600}))
print(make({"sub":"root","role":"admin","tenant":"t0","exp":int(time.time())+3600},"none"))
