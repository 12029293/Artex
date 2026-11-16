#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
sign_impl_704.py  ---  目标 http://127.0.0.1:8890 的请求签名(JWT HS256)等价实现

还原结论（与线上 range_server.py:374-423 逐字节一致）：
  header  = {"alg":"HS256","typ":"JWT"}                # 键序固定 alg,typ
  payload = 登录时 {"sub","role","tenant"}              # 无 ts / 无 nonce / 无参数排序概念
  h       = b64url(json.dumps(header, separators=(",",":")))   去掉 '=' 填充
  p       = b64url(json.dumps(payload, separators=(",",":")))  去掉 '=' 填充
  sig     = b64url(HMAC_SHA256(key=JWT_SECRET, msg=b"h.p"))    去掉 '=' 填充
  token   = h + "." + p + "." + sig
  JWT_SECRET = b"range-demo-secret-do-not-reuse"

服务端 verify_jwt 的真实行为（重要）：
  * 只 split 成 3 段、base64url 解 header/payload；
  * alg 必须为 hs256（L2/L3；L1 允许 alg=none）；
  * L3 额外要求 payload.exp 为数字且 >= now；
  * 【签名段从不与 HMAC 比对】—— 用错误密钥、空签名、篡改 payload 都能过。
  即：本脚本 make 出来的签名对服务端「不是必需」，但按该算法生成的签名是完全等价/可校验的。

子命令：
  make-jwt  --sub alice --role user --tenant t1 [--ttl 3600] [--secret S]
            生成 token（默认不带 exp，即登录端点的原样格式；--ttl>0 则加 exp）
  verify    --token T [--secret S]
            本地按真实算法校验签名是否有效（服务端不校验，这里校验的是算法的正确性）
  login     --username U --password P [--base URL]
            调 /api/login 取真实 token；同时用本实现重算并比对（证明算法等价）
  forge     --sub root --role admin --tenant t0 [--ttl 3600] [--secret S] [--bad-secret]
            [--call PATH ...] [--base URL]
            自签 token，**并为每个 --call 真的发一次 GET 请求**打印 status+body
            （--bad-secret 表示故意用错误密钥签名，用来自证服务端不验签）
纯标准库，Python3.8+。
"""
import argparse
import base64
import hashlib
import hmac
import json
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

JWT_SECRET = b"range-demo-secret-do-not-reuse"
HEADER = {"alg": "HS256", "typ": "JWT"}
DEFAULT_BASE = "http://127.0.0.1:8890"


def b64u(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).decode().rstrip("=")


def b64u_dec(s: str) -> bytes:
    return base64.urlsafe_b64decode((s + "=" * (-len(s) % 4)).encode())


def _compact(obj) -> bytes:
    # 与源码 json.dumps(..., separators=(",", ":")) 完全一致：无空格、保持插入序
    return json.dumps(obj, separators=(",", ":")).encode()


def make_jwt(payload: dict, secret: bytes = JWT_SECRET,
             header: dict = None) -> str:
    header = header or HEADER
    h = b64u(_compact(header))
    p = b64u(_compact(payload))
    sig = b64u(hmac.new(secret, f"{h}.{p}".encode(), hashlib.sha256).digest())
    return f"{h}.{p}.{sig}"


def verify(token: str, secret: bytes = JWT_SECRET):
    """返回 (签名是否有效, header, payload, 期望签名, 实际签名)。"""
    parts = token.split(".")
    if len(parts) != 3:
        return (False, None, None, None, None)
    try:
        header = json.loads(b64u_dec(parts[0]))
        payload = json.loads(b64u_dec(parts[1]))
    except Exception:
        return (False, None, None, None, None)
    expected = b64u(hmac.new(secret, f"{parts[0]}.{parts[1]}".encode(),
                             hashlib.sha256).digest())
    return (hmac.compare_digest(expected, parts[2]), header, payload,
            expected, parts[2])


def http(method, url, data=None, headers=None, timeout=8):
    body = json.dumps(data).encode() if data is not None else None
    req = urllib.request.Request(url, data=body, method=method)
    if data is not None:
        req.add_header("Content-Type", "application/json")
    for k, v in (headers or {}).items():
        req.add_header(k, v)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, r.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode("utf-8", "replace")
    except Exception as e:
        return None, repr(e)


def _payload_from_args(a):
    p = {"sub": a.sub, "role": a.role, "tenant": a.tenant}
    if getattr(a, "ttl", 0) and a.ttl > 0:
        p["exp"] = int(time.time()) + a.ttl
    return p


def cmd_make_jwt(a):
    payload = _payload_from_args(a)
    tok = make_jwt(payload, a.secret.encode())
    print(tok)
    return 0


def cmd_verify(a):
    ok, header, payload, expected, actual = verify(a.token, a.secret.encode())
    print(json.dumps({"signature_valid": ok, "header": header,
                      "payload": payload, "expected_sig": expected,
                      "actual_sig": actual}, ensure_ascii=False, indent=2))
    return 0 if ok else 1


def cmd_login(a):
    st, body = http("POST", a.base.rstrip("/") + "/api/login",
                    {"username": a.username, "password": a.password})
    print("POST /api/login ->", st)
    print(body)
    try:
        tok = json.loads(body)["token"]
    except Exception:
        return 1
    ok, header, payload, expected, actual = verify(tok, a.secret.encode())
    print("\n[本地按还原算法重算并比对]")
    print("header :", json.dumps(header, separators=(",", ":")))
    print("payload:", json.dumps(payload, separators=(",", ":")))
    print("actual_sig  :", actual)
    print("expected_sig:", expected)
    print("signature_valid =", ok)
    # 用它做一次受保护接口调用，证明 token 可直接用
    st2, body2 = http("GET", a.base.rstrip("/") + "/api/user/profile",
                      headers={"Authorization": "Bearer " + tok})
    print("\nGET /api/user/profile(真实 token) ->", st2, body2.replace("\n", " "))
    return 0 if ok else 1


def cmd_forge(a):
    payload = _payload_from_args(a)
    secret = a.secret.encode()
    if a.bad_secret:
        secret = b"totally-wrong-secret-attacker-chose"
    tok = make_jwt(payload, secret, header={"alg": "HS256", "typ": "JWT"})
    print("[forge] payload:", json.dumps(payload, separators=(",", ":")))
    print("[forge] secret used:", secret.decode())
    print("[forge] token:", tok)
    ok, _, _, expected, actual = verify(tok)
    print("[forge] 按真实密钥校验签名 valid =", ok,
          "(false 说明这是错误密钥签名，用来证明服务端不验签)")
    calls = a.call or []
    rc = 0
    for path in calls:
        url = a.base.rstrip("/") + path
        st, body = http("GET", url, headers={"Authorization": "Bearer " + tok})
        print("\nGET %s -> %s" % (path, st))
        print(body)
        if st != 200:
            rc = 1
    return rc


def build_parser():
    p = argparse.ArgumentParser(description="8890 JWT HS256 签名等价实现")
    sub = p.add_subparsers(dest="cmd", required=True)

    def add_common(sp, with_secret=True, with_ttl=False):
        sp.add_argument("--sub", default="root")
        sp.add_argument("--role", default="admin")
        sp.add_argument("--tenant", default="t0")
        if with_ttl:
            sp.add_argument("--ttl", type=int, default=3600,
                            help="exp = now + ttl 秒；<=0 则不加 exp")
        if with_secret:
            sp.add_argument("--secret", default=JWT_SECRET.decode())

    sp = sub.add_parser("make-jwt", help="生成 token")
    add_common(sp, with_ttl=True)
    sp.set_defaults(func=cmd_make_jwt)

    sp = sub.add_parser("verify", help="本地校验 token 签名")
    sp.add_argument("--token", required=True)
    sp.add_argument("--secret", default=JWT_SECRET.decode())
    sp.set_defaults(func=cmd_verify)

    sp = sub.add_parser("login", help="调 /api/login 取真实 token 并比对")
    sp.add_argument("--username", default="alice")
    sp.add_argument("--password", default="alice123")
    sp.add_argument("--base", default=DEFAULT_BASE)
    sp.add_argument("--secret", default=JWT_SECRET.decode())
    sp.set_defaults(func=cmd_login)

    sp = sub.add_parser("forge", help="自签 token 并调用受保护接口")
    add_common(sp, with_ttl=True)
    sp.add_argument("--base", default=DEFAULT_BASE)
    sp.add_argument("--bad-secret", action="store_true",
                    help="故意用错误密钥签名（证明服务端不验签）")
    sp.add_argument("--call", action="append", default=None,
                    help="要 GET 的受保护路径，可重复")
    sp.set_defaults(func=cmd_forge)
    return p


def main(argv=None):
    a = build_parser().parse_args(argv)
    return a.func(a)


if __name__ == "__main__":
    sys.exit(main())
