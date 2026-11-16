import urllib.request, urllib.error, re

def get(url, timeout=8):
    req = urllib.request.Request(url, headers={"User-Agent":"Mozilla/5.0"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, r.read().decode("utf-8","replace")
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode("utf-8","replace")
    except Exception as e:
        return None, str(e)

# 3000 vite app
for path in ["/src/main.tsx"]:
    st, body = get(f"http://127.0.0.1:3000{path}")
    print("="*60)
    print(path, st, "len", len(body))
    print(body[:3000])
