import urllib.request, urllib.error, re, json

def get(url, timeout=6, data=None, headers=None):
    h = {"User-Agent":"Mozilla/5.0"}
    if headers: h.update(headers)
    try:
        req = urllib.request.Request(url, data=data, headers=h)
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, dict(r.headers), r.read()
    except urllib.error.HTTPError as e:
        return e.code, dict(e.headers), e.read()
    except Exception as e:
        return None, {}, str(e).encode()

for port in [8899, 3000]:
    print("="*70)
    print("PORT", port)
    st, h, b = get(f"http://127.0.0.1:{port}/")
    html = b.decode("utf-8","replace")
    print("status", st, "len", len(html))
    # print title
    m = re.search(r"<title>(.*?)</title>", html, re.S)
    print("title:", m.group(1).strip() if m else None)
    # find script/link srcs
    srcs = re.findall(r'(?:src|href)="([^"]+)"', html)
    print("assets:")
    for s in srcs:
        print("   ", s)
    # print first part of script tags inline for clues
    inline = re.findall(r"<script[^>]*>(.*?)</script>", html, re.S)
    print("inline scripts:", len(inline))
    for i, s in enumerate(inline):
        print(f"--- inline {i} len {len(s)} ---")
        print(s[:800])
