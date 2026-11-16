import json, urllib.request, sys

BASE = "http://127.0.0.1:8890"

def post(path, obj):
    req = urllib.request.Request(BASE + path, data=json.dumps(obj).encode(),
                                 method="POST", headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=15) as r:
            return r.status, r.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode("utf-8", "replace")
    except Exception as e:
        return None, "ERR " + str(e)

probes = [
    ("baseline", 'logo.txt'),
    ("amp",      'nul" & echo CI_MARK_7848 & "'),
    ("semi",     'nul" ; echo CI_SEMI_7848 ; "'),
    ("pipe",     'nul" | echo CI_PIPE_7848 | "'),
    ("subst",    '$(echo CI_SUBST_7848)'),
    ("backtick", '`echo CI_BTICK_7848`'),
]
for name, fn in probes:
    st, body = post("/api/render/run", {"filename": fn})
    print("=== %s -> %s" % (name, st))
    print(body[:900])
