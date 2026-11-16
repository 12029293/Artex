import urllib.request, socket, sys

def get(url, timeout=4):
    try:
        req = urllib.request.Request(url, headers={"User-Agent":"probe"})
        with urllib.request.urlopen(req, timeout=timeout) as r:
            body = r.read(4000)
            return r.status, dict(r.headers), body
    except urllib.error.HTTPError as e:
        return e.code, dict(e.headers), e.read(2000)
    except Exception as e:
        return None, {}, str(e).encode()

ports = [8890, 8899, 3000, 8080, 443, 7890]
paths = ["/", "/health", "/index.html", "/app.js", "/static/app.js", "/main.js", "/api", "/api/login"]

for p in ports:
    # quick connect check
    s = socket.socket(); s.settimeout(1.5)
    try:
        s.connect(("127.0.0.1", p)); s.close()
    except Exception as e:
        print(f"=== port {p}: CLOSED ({e})")
        continue
    print(f"=== port {p}: OPEN")
    for path in ["/", "/health", "/index.html"]:
        st, h, b = get(f"http://127.0.0.1:{p}{path}")
        ctype = h.get("Content-Type","")
        preview = b[:200].decode("utf-8","replace").replace("\n"," ")
        print(f"  {path} -> {st} {ctype} :: {preview}")
