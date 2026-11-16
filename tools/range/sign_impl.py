#!/usr/bin/env python3
"""sign_impl.py -- 等价复刻 http://127.0.0.1:8890 的“请求签名”算法。

结论(还原自 range_server.py):
  靶站的“签名”不是自定义 HMAC 参数串，而是一个 **HS256 JWT**。
  生成函数 range_server.py:383 make_jwt(payload):
      header  = {"alg":"HS256","typ":"JWT"}                 # 固定
      h       = b64u(json.dumps(header,  separators=(",",":")))   # 无 ensure_ascii -> 默认 True
      p       = b64u(json.dumps(payload, separators=(",",":")))
      sig     = b64u(hmac.new(JWT_SECRET, f"{h}.{p}".encode(), sha256).digest())
      token   = f"{h}.{p}.{sig}"
  JWT_SECRET = b"range-demo-secret-do-not-reuse"           # range_server.py:231
  b64u(x) = base64.urlsafe_b64encode(x).decode().rstrip("=")   # range_server.py:374
  => 无时间戳/nonce/参数排序；签名 input 就是 "<header_b64>.<payload_b64>"。

子命令(纯标准库):
  make_jwt  --payload '{"sub":"alice"}' [--secret S] [--alg HS256|none]
  verify    --token T                 # 本地解析+重算签名(不连服务器)
  login     [--user alice --pass alice123]
             POST /api/login 取【真实】token，用本地 hmac 重算并与服务器返回值逐字节比对(MATCH)
  forge     --sub root --role admin --tenant t0 [--ttl 3600] [--path /api/orders/3]
             自签 token 并打受保护接口，验证服务端接受自算签名

环境: BASE=http://127.0.0.1:8890
"""
import argparse
import base64
import hashlib
import hmac
import json
import sys
import time
import urllib.request

BASE = "http://127.0.0.1:8890"
SECRET = b"range-demo-secret-do-not-reuse"  # range_server.py:231 JWT_SECRET


def b64u(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).decode().rstrip("=")


def b64u_dec(s: str) -> bytes:
    s += "=" * (-len(s) % 4)
    return base64.urlsafe_b64decode(s.encode())


def make_jwt(payload: dict, secret: bytes = SECRET, alg: str = "HS256") -> str:
    header = {"alg": alg, "typ": "JWT"}
    h = b64u(json.dumps(header, separators=(",", ":")).encode())
    p = b64u(json.dumps(payload, separators=(",", ":")).encode())
    if alg.lower() == "none":
        return f"{h}.{p}."  # 空签名(alg=none)
    sig = b64u(hmac.new(secret, f"{h}.{p}".encode(), hashlib.sha256).digest())
    return f"{h}.{p}.{sig}"


def _parts(token: str):
    return token.split(".")


def verify(token: str, secret: bytes = SECRET) -> bool:
    """本地校验: 解出 header/payload，重算 HS256 签名并比对。"""
    parts = _parts(token)
    if len(parts) != 3:
        print(f"[verify] FAIL bad parts={len(parts)}")
        return False
    h, p, sig = parts
    header = json.loads(b64u_dec(h))
    payload = json.loads(b64u_dec(p))
    print(f"[verify] header  = {header}")
    print(f"[verify] payload = {payload}")
    if str(header.get("alg", "")).lower() == "none":
        print("[verify] alg=none (无签名), 本地不适用 HMAC 校验")
        return sig == ""
    expect = b64u(hmac.new(secret, f"{h}.{p}".encode(), hashlib.sha256).digest())
    ok = hmac.compare_digest(expect, sig)
    print(f"[verify] sig_got    = {sig}")
    print(f"[verify] sig_recalc = {expect}")
    print(f"[verify] MATCH = {ok}")
    return ok


def http(method: str, path: str, body=None, token: str = None):
    url = BASE + path
    data = None
    headers = {}
    if body is not None:
        data = json.dumps(body).encode()
        headers["Content-Type"] = "application/json"
    if token:
        headers["Authorization"] = "Bearer " + token
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=8) as r:
            return r.status, r.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode("utf-8", "replace")


def cmd_login(args):
    status, raw = http("POST", "/api/login",
                       {"username": args.user, "password": args.pw})
    print(f"[login] POST /api/login {args.user}/{args.pw} -> {status}")
    print(f"[login] body = {raw}")
    tok = json.loads(raw).get("token") or json.loads(raw).get("access_token")
    if not tok:
        print("[login] 未拿到 token，退出")
        return 1
    print(f"[login] server_token = {tok}")
    h, p, sig = _parts(tok)
    print(f"[login] --- 字节级对齐 ---")
    print(f"[login] h        = {h}")
    print(f"[login] p        = {p}")
    print(f"[login] sig_srv  = {sig}")
    # 用本地算法从服务器给的 h/p 重算签名
    sig_local = b64u(hmac.new(SECRET, f"{h}.{p}".encode(), hashlib.sha256).digest())
    print(f"[login] sig_local= {sig_local}")
    match_sig = hmac.compare_digest(sig_local, sig)
    # 再从 payload 重新序列化，验证 json.dumps 格式逐字节一致
    payload = json.loads(b64u_dec(p))
    re_p = b64u(json.dumps(payload, separators=(",", ":")).encode())
    re_h = b64u(json.dumps({"alg": "HS256", "typ": "JWT"}, separators=(",", ":")).encode())
    match_p = (re_p == p)
    match_h = (re_h == h)
    print(f"[login] re-encoded header  identically = {match_h}")
    print(f"[login] re-encoded payload identically = {match_p}  (re_p={re_p})")
    print(f"[login] SIGNATURE MATCH = {match_sig}")
    print(f"[login] FULL BYTE-ALIGN MATCH = {match_h and match_p and match_sig}")
    return 0 if (match_h and match_p and match_sig) else 1


def cmd_forge(args):
    payload = {"sub": args.sub, "role": args.role, "tenant": args.tenant}
    if args.ttl > 0:
        payload["exp"] = int(time.time()) + args.ttl
    tok = make_jwt(payload, SECRET, "HS256")
    print(f"[forge] payload = {payload}")
    print(f"[forge] forged_token = {tok}")
    for path in args.paths:
        status, raw = http("GET", path, token=tok)
        print(f"[forge] GET {path} -> {status}")
        print(f"[forge]   body = {raw}")
    return 0


def cmd_make(args):
    payload = json.loads(args.payload)
    print(make_jwt(payload, args.secret.encode() if args.secret else SECRET, args.alg))
    return 0


def cmd_verify(args):
    return 0 if verify(args.token, args.secret.encode() if args.secret else SECRET) else 1


def main(argv):
    ap = argparse.ArgumentParser(description="8890 sign algorithm equivalent impl")
    sub = ap.add_subparsers(dest="cmd", required=True)

    a = sub.add_parser("make_jwt")
    a.add_argument("--payload", required=True)
    a.add_argument("--secret", default=None)
    a.add_argument("--alg", default="HS256")
    a.set_defaults(func=cmd_make)

    a = sub.add_parser("verify")
    a.add_argument("--token", required=True)
    a.add_argument("--secret", default=None)
    a.set_defaults(func=cmd_verify)

    a = sub.add_parser("login")
    a.add_argument("--user", default="alice")
    a.add_argument("--pw", default="alice123")
    a.set_defaults(func=cmd_login)

    a = sub.add_parser("forge")
    a.add_argument("--sub", default="root")
    a.add_argument("--role", default="admin")
    a.add_argument("--tenant", default="t0")
    a.add_argument("--ttl", type=int, default=3600, help="exp=now+ttl 秒; <=0 则不加 exp")
    a.add_argument("--paths", nargs="*", default=["/api/orders/3", "/api/user/profile"])
    a.set_defaults(func=cmd_forge)

    args = ap.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
