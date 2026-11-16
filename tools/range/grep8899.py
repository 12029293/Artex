import urllib.request, re

def get(url):
    req = urllib.request.Request(url, headers={"User-Agent":"Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=6) as r:
        return r.read().decode("utf-8","replace")

html = get("http://127.0.0.1:8899/")
m = re.search(r"<script[^>]*>(.*?)</script>", html, re.S)
js = m.group(1)
open(r"D:\Artex\tools\range\8899_inline.js","w",encoding="utf-8").write(js)

keywords = ["sign","Sign","hmac","HMAC","crypto","md5","MD5","sha","SHA","nonce","timestamp","ts=","signature","x-sign","X-Sign","secret","key","token","Authorization","fetch(","/\u0061pi","API_BASE","baseURL","base_url","localStorage","headers"]
print("len js", len(js))
for kw in keywords:
    idxs = [mm.start() for mm in re.finditer(re.escape(kw), js)]
    if idxs:
        print(f"[{kw}] count={len(idxs)} first@{idxs[0]}")
        for idx in idxs[:3]:
            print("    ...", js[max(0,idx-60):idx+80].replace("\n"," "))
