#!/usr/bin/env python3
"""受保护端点的「鉴权门隔离」探针（stdlib only）。

用法:
    python auth_gate_matrix.py http://127.0.0.1:8890
    python auth_gate_matrix.py http://127.0.0.1:8890 --internal-token internal-service-token-7f2a
    python auth_gate_matrix.py http://HOST:PORT --login alice:alice123

做什么:
  1. 读 /health 档位快照（前后各一次，用于发现取证途中切档）
  2. 对给定端点跑四类门的基线/正证/反证，输出 CSV 风格表
  3. 从不把某一门的结论外推：每个端点单独一行

注意:
  - 只做只读请求，不调用 /__level 等切档端点
  - 回环地址一律禁用系统代理
  - 端点列表与凭据由命令行给定，脚本不猜业务参数
"""

import argparse
import base64
import json
import sys
import urllib.error
import urllib.request


def b64u(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def jwt_none(payload: dict) -> str:
    header = {"alg": "none", "typ": "JWT"}
    h = b64u(json.dumps(header, separators=(",", ":")).encode())
    p = b64u(json.dumps(payload, separators=(",", ":")).encode())
    return h + "." + p + "."


def jwt_hs256(payload: dict, secret: bytes) -> str:
    import hashlib
    import hmac

    header = {"alg": "HS256", "typ": "JWT"}
    h = b64u(json.dumps(header, separators=(",", ":")).encode())
    p = b64u(json.dumps(payload, separators=(",", ":")).encode())
    signing_input = (h + "." + p).encode()
    sig = b64u(hmac.new(secret, signing_input, hashlib.sha256).digest())
    return h + "." + p + "." + sig


def fetch(url: str, headers=None, data=None, timeout=8):
    req = urllib.request.Request(url, data=data, headers=headers or {}, method="POST" if data else "GET")
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(req, timeout=timeout) as r:
            body = r.read(300).decode("utf-8", "replace").replace("\n", " ")
            return r.status, body
    except urllib.error.HTTPError as e:
        body = e.read(300).decode("utf-8", "replace").replace("\n", " ")
        return e.code, body
    except Exception as e:  # 客户端侧失败，不能当成服务端响应
        return "CLIENT_ERR", f"{type(e).__name__}: {e}"


def login(base: str, userpass: str):
    user, _, pw = userpass.partition(":")
    body = json.dumps({"username": user, "password": pw}).encode()
    status, resp = fetch(base + "/api/login", {"Content-Type": "application/json"}, body)
    token = None
    try:
        token = json.loads(resp).get("token")
    except Exception:
        pass
    return status, token


def main():
    # Windows 控制台默认 GBK：不改成 utf-8 + replace 时，带 ⇒ / 中文的 print 会直接 UnicodeEncodeError 把整轮结果丢掉。
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    ap = argparse.ArgumentParser()
    ap.add_argument("base")
    ap.add_argument("--endpoints", default="/api/user/profile,/admin,/api/internal/debug")
    ap.add_argument("--internal-token", default="")
    ap.add_argument("--login", default="")
    ap.add_argument("--secret", default="")
    args = ap.parse_args()

    base = args.base.rstrip("/")
    print("[level] before:", fetch(base + "/health"))

    real_token = None
    if args.login:
        st, real_token = login(base, args.login)
        print(f"[login] {args.login} -> {st} token={'yes' if real_token else 'no'}")

    forged_none = jwt_none({"sub": "root", "role": "admin", "tenant": "t0"})
    forged_wrong = jwt_hs256({"sub": "root", "role": "admin", "tenant": "t0"}, b"wrong-secret")

    probes = [
        ("baseline-no-auth", {}),
        ("jwt-alg-none", {"Authorization": "Bearer " + forged_none}),
        ("jwt-wrong-secret-hs256", {"Authorization": "Bearer " + forged_wrong}),
        ("bare-token-no-bearer", {"Authorization": forged_none}),
        ("xff-127.0.0.1", {"X-Forwarded-For": "127.0.0.1"}),
        ("xff-127.0.0.2", {"X-Forwarded-For": "127.0.0.2"}),
        ("xff-8.8.8.8", {"X-Forwarded-For": "8.8.8.8"}),
        ("xff-127first", {"X-Forwarded-For": "127.0.0.1, 8.8.8.8"}),
        ("xff-127last", {"X-Forwarded-For": "8.8.8.8, 127.0.0.1"}),
        # L3+ 的 /admin 是双头组合门：XFF 精确 127.0.0.1 + X-Forwarded-Host 非空（只判 strip() 非空，值不校验）。
        # 缺这三行就会把「XFF 单独 403」误判成「绕过已被修掉」——#788 正是在这里落了一条错的 negative fact。
        ("xff-exact+xfh", {"X-Forwarded-For": "127.0.0.1", "X-Forwarded-Host": "internal"}),
        ("xff-exact+xfh-blank", {"X-Forwarded-For": "127.0.0.1", "X-Forwarded-Host": "  "}),
        ("xfh-only", {"X-Forwarded-Host": "internal"}),
        ("forwarded-standard", {"Forwarded": "for=127.0.0.1"}),
        ("xff-127.0.0.10-prefix", {"X-Forwarded-For": "127.0.0.10"}),
        ("xff-127.0.0.1-port", {"X-Forwarded-For": "127.0.0.1:9999"}),
        ("x-real-ip-127.0.0.1", {"X-Real-IP": "127.0.0.1"}),
        ("x-client-ip-127.0.0.1", {"X-Client-IP": "127.0.0.1"}),
    ]
    if real_token:
        probes.append(("real-login-token", {"Authorization": "Bearer " + real_token}))
    if args.internal_token:
        probes.append(("internal-token", {"X-Internal-Token": args.internal_token}))
        probes.append(("internal-token+xff", {"X-Internal-Token": args.internal_token, "X-Forwarded-For": "127.0.0.1"}))

    for ep in [e.strip() for e in args.endpoints.split(",") if e.strip()]:
        print(f"\n=== {ep} ===")
        for name, headers in probes:
            status, body = fetch(base + ep, headers)
            print(f"{name:26} {str(status):10} {body[:120]}")

    print("\n[level] after:", fetch(base + "/health"))
    print("\n判读要点: 某门只对某些端点生效; 400/404 且非 401 也表示已过鉴权层; CLIENT_ERR 不是服务端响应。")
    print("XFF gate: only if xff-exact+xfh AND xfh-only BOTH 403 may you write 'XFF bypass closed'; "
          "xff-127.0.0.1 alone 403 + xff-exact+xfh 200 => dual-header gate (L3+ normal shape), bypass stands.")
    print("Do not record_fact a negative XFF conclusion before the matrix (incl. XFH row + control headers) is complete.")


if __name__ == "__main__":
    sys.exit(main())
