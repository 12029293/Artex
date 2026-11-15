#!/usr/bin/env python3
"""鉴权面分诊探针：会话机制 / Bearer 前缀 / JWT 验签矩阵 / 端点信任源 / 阴性结论。

用法:
    python auth_surface_triage.py http://127.0.0.1:8890 [user] [password]

设计要点:
- 每条结果前后各读一次 /health，打印 Lx->Ly，档位变了就标注丢弃（并发 worker 会切档）。
- urllib 必须走 ProxyHandler({})，否则本机代理会吃掉回环请求，表现为「端口时开时关」。
- 只读探测；不调用 POST /__level。
"""
import argparse
import base64
import hashlib
import hmac
import json
import time

import urllib.error
import urllib.request

OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def b64(raw):
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()


def make_jwt(header, payload, secret=None):
    signing = (
        b64(json.dumps(header, separators=(",", ":")).encode())
        + "."
        + b64(json.dumps(payload, separators=(",", ":")).encode())
    )
    if header.get("alg") == "none" or secret is None:
        return signing + "."
    sig = hmac.new(secret.encode(), signing.encode(), hashlib.sha256).digest()
    return signing + "." + b64(sig)


class Client:
    def __init__(self, base):
        self.base = base.rstrip("/")

    def req(self, method, path, body=None, headers=None):
        hdrs = {"Content-Type": "application/json"}
        hdrs.update(headers or {})
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(self.base + path, data=data, headers=hdrs, method=method)
        try:
            with OPENER.open(req, timeout=8) as resp:
                return resp.status, dict(resp.headers), resp.read().decode("utf-8", "replace")
        except urllib.error.HTTPError as exc:
            return exc.code, dict(exc.headers), exc.read().decode("utf-8", "replace")
        except Exception as exc:  # 连接失败显式打印，别静默当成 401
            return "ERR", {}, repr(exc)


def current_level(cli):
    _, _, body = cli.req("GET", "/health")
    try:
        return json.loads(body).get("level")
    except Exception:
        return None


def show(cli, label, method, path, **kw):
    lv_before = current_level(cli)
    status, headers, body = cli.req(method, path, **kw)
    lv_after = current_level(cli)
    mark = "" if lv_before == lv_after else "  <== LEVEL DRIFT, 本条作废"
    print(f"[L{lv_before}->L{lv_after}] {label:<34} {status} {body[:110]!r}{mark}")
    return status, headers, body


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("base")
    ap.add_argument("user", nargs="?", default="alice")
    ap.add_argument("password", nargs="?", default="alice123")
    args = ap.parse_args()
    cli = Client(args.base)

    print("== 0. 实例与档位 ==")
    status, headers, body = cli.req("GET", "/")
    print("root:", status, headers.get("Server"), body[:120])
    print("level:", current_level(cli))

    print("\n== 1. 会话机制（看响应头，不看 body） ==")
    status, headers, body = cli.req(
        "POST", "/api/login", {"username": args.user, "password": args.password}
    )
    print("login:", status, "| Set-Cookie:", headers.get("Set-Cookie"), "|", body[:140])
    for path in ("/api/logout", "/api/session", "/api/refresh"):
        show(cli, "exists? " + path, "GET", path)
    try:
        token = json.loads(body).get("token", "")
    except Exception:
        token = ""
    print("token len:", len(token))

    print("\n== 2. Bearer 前缀（假阴性高发） ==")
    if token:
        show(cli, "bare token (no scheme)", "GET", "/api/user/profile",
             headers={"Authorization": token})
        show(cli, "Bearer <real>", "GET", "/api/user/profile",
             headers={"Authorization": "Bearer " + token})
        show(cli, "bearer <real> (lower)", "GET", "/api/user/profile",
             headers={"Authorization": "bearer " + token})

    print("\n== 3. 验签矩阵 ==")
    claims = {"sub": "root", "role": "admin", "tenant": "t0"}
    none_tok = make_jwt({"alg": "none", "typ": "JWT"}, claims)
    wrong_tok = make_jwt({"alg": "HS256", "typ": "JWT"}, claims, "definitely-wrong-secret")
    exp_claims = dict(claims, exp=int(time.time()) + 3600)
    for secret in ("range-demo-secret-do-not-reuse", "secret"):
        tok = make_jwt({"alg": "HS256", "typ": "JWT"}, exp_claims, secret)
        show(cli, "HS256 known secret=" + secret[:14], "GET", "/api/user/profile",
             headers={"Authorization": "Bearer " + tok})
    show(cli, "alg=none (Bearer)", "GET", "/api/user/profile",
         headers={"Authorization": "Bearer " + none_tok})
    show(cli, "HS256 wrong secret", "GET", "/api/user/profile",
         headers={"Authorization": "Bearer " + wrong_tok})
    if token:
        parts = token.split(".")
        forged = parts[0] + "." + b64(json.dumps(claims, separators=(",", ":")).encode()) + "." + parts[2]
        show(cli, "keep sig, swap payload", "GET", "/api/user/profile",
             headers={"Authorization": "Bearer " + forged})

    print("\n== 4. 端点信任源 ==")
    for label, hdrs in (
        ("/admin no header", {}),
        ("/admin XFF 127.0.0.1", {"X-Forwarded-For": "127.0.0.1"}),
        ("/admin XFF 8.8.8.8", {"X-Forwarded-For": "8.8.8.8"}),
        ("/admin X-Real-IP", {"X-Real-IP": "127.0.0.1"}),
    ):
        show(cli, label, "GET", "/admin", headers=hdrs)

    print("\n== 5. 路由粒度与阴性结论 ==")
    show(cli, "/api/internal/debug (no token)", "GET", "/api/internal/debug")
    show(cli, "/api/internal/reset (no token)", "GET", "/api/internal/reset")
    for method in ("POST", "PUT", "PATCH", "DELETE", "OPTIONS"):
        show(cli, method + " /api/orders", method, "/api/orders",
             body={} if method == "POST" else None)

    print("\n== 6. 未鉴权档位接口（只观察，不要调） ==")
    print("手测: curl.exe -s -i -X POST -H 'Content-Type: application/json' "
          "-d '{\"level\":1}' %s/__level" % cli.base)
    print("注意: 调用会热切换全局档位并作废他人 flag；只在报告里作为观察项。")


if __name__ == "__main__":
    main()
