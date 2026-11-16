import urllib.request, urllib.error
O = urllib.request.build_opener(urllib.request.ProxyHandler({}))
for u in ("http://127.0.0.1:8899/", "http://127.0.0.1:8899/health", "http://127.0.0.1:8899/openapi.json"):
    try:
        with O.open(u, timeout=6) as r:
            b = r.read(600).decode("utf-8","replace")
            print("URL", u, "->", r.status, dict(r.headers).get("Server"), "\n", b, "\n---")
    except urllib.error.HTTPError as e:
        print("URL", u, "-> HTTPError", e.code, e.read(300).decode("utf-8","replace"), "\n---")
    except Exception as e:
        print("URL", u, "->", type(e).__name__, e, "\n---")
