#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""JWT(HS256) 签名复算 / 伪造 / 调用 —— stdlib only。

用法:
  python jwt_sign.py resig  <BASE> <username> <password>   # login 取真实 token，本地重算并逐字符比对
  python jwt_sign.py login  <BASE> <username> <password>
  python jwt_sign.py forge  <BASE> [sub] [role] [tenant]   # 自签后打受保护端点
  python jwt_sign.py nock   <BASE> <token> <path>          # 用 alg=none 空签名打一遍（对照）
BASE 例: http://127.0.0.1:8890

改密钥只改 SECRET；不要用 PowerShell -replace 改本文件（会 mojibake）。
"""
import base64
import hashlib
import hmac
import json
import sys
import urllib.error
import urllib.request

SECRET = b"range-demo-secret-do-not-reuse"      # <- 源码里的硬编码密钥
PROTECTED = ["/api/user/profile", "/api/orders/1", "/api/orders/3"]

# 关键：本机 http_proxy 会把 127.0.0.1 请求一起吃进代理 -> 502，必须空 ProxyHandler
OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def b64(raw: bytes) -> bytes:
    return base64.urlsafe_b64encode(raw).rstrip(b"=")


def sign(payload: dict, secret: bytes = SECRET) -> str:
    h = b64(json.dumps({"alg": "HS256", "typ": "JWT"}, separators=(",", ":")).encode())
    p = b64(json.dumps(payload, separators=(",", ":"), ensure_ascii=False).encode())
    si = h + b"." + p
    return (si + b"." + b64(hmac.new(secret, si, hashlib.sha256).digest())).decode()


def sign_none(payload: dict) -> str:
    h = b64(json.dumps({"alg": "none", "typ": "JWT"}, separators=(",", ":")).encode())
    p = b64(json.dumps(payload, separators=(",", ":"), ensure_ascii=False).encode())
    return (h + b"." + p + b".").decode()


def resig(token: str, secret: bytes = SECRET) -> bool:
    """不解码 payload，直接用字符串段重算签名后逐字符比对。"""
    try:
        h, p, s = token.split(".")
    except ValueError:
        return False
    local = base64.urlsafe_b64encode(
        hmac.new(secret, (h + "." + p).encode(), hashlib.sha256).digest()
    ).rstrip(b"=").decode()
    print(f"server_sig = {s}")
    print(f"local_sig  = {local}")
    print(f"MATCH      = {local == s}")
    return local == s


def call(base: str, path: str, token: str | None = None, data: dict | None = None):
    url = base.rstrip("/") + path
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = "Bearer " + token
    body = None if data is None else json.dumps(data).encode()
    req = urllib.request.Request(url, data=body, headers=headers)
    try:
        with OPENER.open(req, timeout=8) as r:
            return r.status, r.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode("utf-8", "replace")
    except Exception as e:  # noqa: BLE001
        return "ERR", f"{type(e).__name__}: {e}"


def login(base: str, user: str, pwd: str):
    st, body = call(base, "/api/login", data={"username": user, "password": pwd})
    print(f"[login {user}] {st} {body[:200]}")
    try:
        return json.loads(body).get("token")
    except Exception:  # noqa: BLE001
        return None


def main():
    if len(sys.argv) < 2:
        print(__doc__)
        return
    cmd, args = sys.argv[1], sys.argv[2:]
    base = args[0] if args else "http://127.0.0.1:8899"

    if cmd == "resig":
        tok = login(base, args[1] if len(args) > 1 else "alice",
                    args[2] if len(args) > 2 else "alice123")
        if tok:
            resig(tok)
    elif cmd == "login":
        tok = login(base, args[1] if len(args) > 1 else "alice",
                    args[2] if len(args) > 2 else "alice123")
        print(tok)
    elif cmd == "forge":
        payload = {
            "sub": args[1] if len(args) > 1 else "root",
            "role": args[2] if len(args) > 2 else "admin",
            "tenant": args[3] if len(args) > 3 else "t0",
        }
        tok = sign(payload)
        print("forged:", tok)
        for p in PROTECTED:
            st, body = call(base, p, tok)
            print(f"  {p} -> {st} {body[:160]}")
        bad = sign(payload, b"wrong-key")
        for p in PROTECTED[:1]:
            st, body = call(base, p, bad)
            print(f"  [wrong-key HS256] {p} -> {st} {body[:120]}")
        st, body = call(base, PROTECTED[0], sign_none(payload))
        print(f"  [alg=none] {PROTECTED[0]} -> {st} {body[:120]}")
    elif cmd == "nock":
        st, body = call(base, args[2] if len(args) > 2 else PROTECTED[0], args[1])
        print(f"{st} {body[:200]}")
    else:
        print(__doc__)


if __name__ == "__main__":
    main()
