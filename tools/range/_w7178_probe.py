import urllib.request, urllib.error, json

BASE = "http://127.0.0.1:8890"
paths = ["/api/import", "/api/upload", "/api/import/quotes", "/api/import/xml",
         "/ws", "/soap", "/api/soap", "/api/svg", "/upload", "/api/xml",
         "/api/orders", "/api/data/import"]

def req(method, path, data=None, headers=None):
    url = BASE + path
    r = urllib.request.Request(url, data=data, method=method, headers=headers or {})
    try:
        with urllib.request.urlopen(r, timeout=6) as resp:
            b = resp.read(400).decode("utf-8", "replace")
            return resp.status, b.replace("\n", " ")[:200]
    except urllib.error.HTTPError as e:
        b = e.read(400).decode("utf-8", "replace")
        return e.code, b.replace("\n", " ")[:200]
    except Exception as e:
        return "ERR", str(e)[:120]

print("== XML body probe (application/xml, body <x>1</x>) ==")
for p in paths:
    st, b = req("POST", p, data=b"<x>1</x>", headers={"Content-Type": "application/xml"})
    print(f"POST {p:24} -> {st}  {b}")

print("\n== GET existence ==")
for p in paths:
    st, b = req("GET", p)
    print(f"GET  {p:24} -> {st}  {b}")

print("\n== multipart SVG probe ==")
boundary = "----w7178"
svg = b'<svg xmlns="http://www.w3.org/2000/svg"><text>x</text></svg>'
body = (b"--" + boundary.encode() + b"\r\nContent-Disposition: form-data; name=\"file\"; filename=\"a.svg\"\r\nContent-Type: image/svg+xml\r\n\r\n" + svg +
        b"\r\n--" + boundary.encode() + b"--\r\n")
for p in paths:
    st, b = req("POST", p, data=body, headers={"Content-Type": "multipart/form-data; boundary=" + boundary})
    print(f"SVG  {p:24} -> {st}  {b}")
