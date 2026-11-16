#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""pi: IDOR 双账号端到端复现 + 原始请求响应落盘"""
import json, os, sys, urllib.request, urllib.error, datetime

BASE = "http://127.0.0.1:8899"
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "_evidence")
os.makedirs(OUT, exist_ok=True)

def req(method, path, body=None, headers=None):
    url = BASE + path
    data = json.dumps(body).encode() if body is not None else None
    h = {"Content-Type": "application/json"}
    h.update(headers or {})
    r = urllib.request.Request(url, data=data, headers=h, method=method)
    try:
        with urllib.request.urlopen(r, timeout=10) as resp:
            return resp.status, dict(resp.headers), resp.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        return e.code, dict(e.headers), e.read().decode("utf-8", "replace")

lines = []
def log(*a):
    s = " ".join(str(x) for x in a)
    print(s)
    lines.append(s)

log("=== pi IDOR E2E ===", datetime.datetime.now().isoformat())

# 1. 登录两个账号
for u, p in [("alice", "alice123"), ("bob", "bob123")]:
    st, hd, bd = req("POST", "/api/login", {"username": u, "password": p})
    log(f"\n[POST /api/login] user={u} -> {st}")
    log(bd)
    if st == 200:
        globals()["TOK_" + u] = json.loads(bd)["token"]

log("\nALICE_TOKEN=" + TOK_alice)
log("BOB_TOKEN=" + TOK_bob)

# 2. alice 打自己的订单 + bob 的订单
for who, tok in [("alice", TOK_alice), ("bob", TOK_bob)]:
    for oid in [1, 2, 3]:
        st, hd, bd = req("GET", f"/api/orders/{oid}", None, {"Authorization": "Bearer " + tok})
        log(f"\n[GET /api/orders/{oid}] as {who} -> {st}")
        log(bd)

# 3. 无 token
st, hd, bd = req("GET", "/api/orders/1")
log(f"\n[GET /api/orders/1] no-token -> {st}")
log(bd)

# 4. 不存在的订单
st, hd, bd = req("GET", "/api/orders/999", None, {"Authorization": "Bearer " + TOK_alice})
log(f"\n[GET /api/orders/999] as alice -> {st}")
log(bd)

p = os.path.join(OUT, "pi_idor_e2e.log")
with open(p, "w", encoding="utf-8") as f:
    f.write("\n".join(lines))
log("\n[saved] " + p)
