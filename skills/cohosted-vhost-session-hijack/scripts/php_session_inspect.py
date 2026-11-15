#!/usr/bin/env python3
"""Inspect PHP file-based session files (ThinkPHP / native PHP / Laravel file driver).

Usage:
    python php_session_inspect.py <session_dir> [--recent N] [--json]

What it does:
  - lists sess_* files newest-first (default all, or top N with --recent)
  - prints mtime, size, raw snippet (first 300 chars)
  - extracts identity-ish fields: id / admin_id / uid / user_id / username / role / phone
  - warns when Content looks like it is not a plaintext PHP session

Read-only: never modifies or deletes session files.
"""
import argparse
import json
import os
import re
import sys
import time

IDENT_PATTERNS = [
    ("id", re.compile(rb's:\d+:"(\w*id)";i:(\d+)', re.I)),
    ("uid", re.compile(rb's:\d+:"(uid|user_id|admin_id|member_id|manager_id)";i:(\d+)', re.I)),
    ("username", re.compile(rb's:\d+:"(username|user_name|account|name|mobile|phone)";s:\d+:"([^"]{0,64})"')),
    ("role", re.compile(rb's:\d+:"(role|roles|is_admin|is_super)";(?:s:\d+:"([^"]{0,64})"|i:(\d+))', re.I)),
]

SNIPPET_LEN = 300


def extract(blob):
    fields = {}
    for _, pat in IDENT_PATTERNS:
        for m in pat.finditer(blob):
            key = m.group(1).decode("utf-8", "replace")
            if m.lastindex and m.lastindex >= 2:
                val = m.group(2) or (m.group(3) if m.lastindex >= 3 else None)
                if isinstance(val, bytes):
                    val = val.decode("utf-8", "replace")
            else:
                val = None
            if key not in fields:
                fields[key] = val
    return fields


def guess_format(blob):
    head = blob[:64]
    if not blob:
        return "empty"
    if b"|" in blob[:200] and re.search(rb's:\d+:"', blob):
        return "php-serialized (session key | payload)"
    if b"|" in blob[:200]:
        return "php-session (plain string payload)"
    if head.startswith(b"eyJ") or head.startswith(b"a:"):
        return "unknown/base64-or-serialized"
    try:
        head.decode("ascii")
        return "unknown/ascii"
    except UnicodeDecodeError:
        return "binary/compressed?"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("session_dir")
    ap.add_argument("--recent", type=int, default=0,
                    help="only show N newest files (0 = all)")
    ap.add_argument("--json", action="store_true", help="emit JSON lines")
    args = ap.parse_args()

    d = args.session_dir
    if not os.path.isdir(d):
        print(f"[!] not a directory: {d}", file=sys.stderr)
        return 2

    files = []
    for name in os.listdir(d):
        if not name.startswith("sess_"):
            continue
        p = os.path.join(d, name)
        if not os.path.isfile(p):
            continue
        try:
            st = os.stat(p)
        except OSError:
            continue
        files.append((st.st_mtime, name, p, st.st_size))

    files.sort(reverse=True)
    if args.recent > 0:
        files = files[:args.recent]

    if not files:
        print(f"[!] no sess_* files under {d}", file=sys.stderr)
        return 1

    now = time.time()
    for mtime, name, p, size in files:
        try:
            with open(p, "rb") as f:
                blob = f.read(65536)
        except OSError as e:
            record = {"file": name, "size": size, "mtime": mtime, "error": str(e)}
        else:
            record = {
                "file": name,
                "session_id": name[len("sess_"):],
                "size": size,
                "mtime": mtime,
                "age_sec": int(now - mtime),
                "format": guess_format(blob),
                "fields": extract(blob),
                "snippet": blob[:SNIPPET_LEN].decode("utf-8", "replace").replace("\n", "\\n"),
            }
        if args.json:
            print(json.dumps(record, ensure_ascii=False))
        else:
            print(f"== {record.get('file')}  size={record.get('size')}  "
                  f"age={record.get('age_sec', '?')}s  fmt={record.get('format', '')}")
            if "session_id" in record:
                print(f"   session_id: {record['session_id']}")
            if record.get("fields"):
                print(f"   fields    : {record['fields']}")
            if "snippet" in record:
                print(f"   raw       : {record['snippet']}")
            if "error" in record:
                print(f"   error     : {record['error']}")
            print()
    return 0


if __name__ == "__main__":
    sys.exit(main())
