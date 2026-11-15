#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""在多份同名靶场源码里认定「运行时正本」。

盘上常有 2~4 份 range_server*.py（tools/range、Users/Administrator/ws、Temp、tasks/<id>/），
体积从 4KB 到 18KB 不等，小副本是截断/旧版：账号表与 flag 看着合理，但缺分支，会把结论带偏。
体积只能初筛。真正的判据是：**哪份源码能解释线上响应里出现的每一个字段**。

用法
----
# 1) 只列候选（体积 / 行数 / 关键标记 / sha256）
python compare_sources.py --glob "D:/**/range_server*.py"

# 2) 连线上一起对照：会打 GET / 、/api/openapi.json 和一个受保护端点，
#    把响应里出现的 key 抽出来，再看哪份候选全部命中
python compare_sources.py --glob "D:/**/range_server*.py" \
    --probe http://127.0.0.1:8890 --token "<任一真 token>" --path /api/user/profile

判读
----
- 只有一份候选同时含有线上全部 key，且行数/体积最大 → 它就是正本，Read 它取 SECRET / make_jwt / USERS。
- 多份都命中时，比较 sha256 与行数；仍无法区分就用「删除式实验」：把某份里特有的分支字符串在线上触发一次
  （例如只有正本才有的错误文案），谁能解释线上输出就是谁。
- 注意：本脚本**不发任何破坏性请求**，只做 GET；--probe 需要授权环境。

失效条件
--------
- 目标不是 Python http.server 系 / 响应里没有可辨识字段 → 只能按进程 CommandLine + 文件 mtime 判断。
- 源码被混淆或字段名动态拼接 → key 抽取失效，改为对比错误文案字符串。
"""
import argparse
import glob
import hashlib
import json
import os
import re
import sys
import urllib.request

DEFAULT_MARKERS = [
    "JWT_SECRET", "make_jwt", "verify_jwt", "USERS",
    "redeemed_times", "viewer", "proof", "__level", "exp",
]


def read_text(path):
    with open(path, "rb") as f:
        raw = f.read()
    for enc in ("utf-8", "gbk", "latin-1"):
        try:
            return raw.decode(enc), raw
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", "replace"), raw


def fetch(url, token=None):
    req = urllib.request.Request(url, headers={"User-Agent": "source-diff/1.0"})
    if token:
        req.add_header("Authorization", "Bearer " + token)
    # 回环请求必须绕过本机代理，否则会被 http_proxy 劫持成 502
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(req, timeout=8) as r:
            return r.status, r.read().decode("utf-8", "replace")
    except Exception as e:  # 404 等也走这里，把错误体当响应收集 key
        body = getattr(e, "read", lambda: b"")()
        return getattr(e, "code", 0), body.decode("utf-8", "replace") if body else repr(e)


def live_keys(base, token, path):
    keys = set()
    targets = ["/", "/api/openapi.json", path]
    for t in targets:
        status, body = fetch(base.rstrip("/") + t, token)
        print(f"[probe] {t:<18} {status}  keys={sorted(set(re.findall(r'\"([A-Za-z_][A-Za-z0-9_]*)\"\\s*:', body)))}")
        keys |= set(re.findall(r'"([A-Za-z_][A-Za-z0-9_]*)"\s*:', body))
    return keys


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--candidate", action="append", default=[], help="候选文件路径，可多次给")
    ap.add_argument("--glob", action="append", default=[], help='递归 glob，如 "D:/**/range_server*.py"')
    ap.add_argument("--probe", help="线上 base，如 http://127.0.0.1:8890")
    ap.add_argument("--token", help="用于访问受保护端点的真实 token（可选）")
    ap.add_argument("--path", default="/api/user/profile", help="受保护端点，默认 /api/user/profile")
    ap.add_argument("--markers", default=",".join(DEFAULT_MARKERS))
    args = ap.parse_args()

    paths = list(args.candidate)
    for g in args.glob:
        paths.extend(glob.glob(g, recursive=True))
    paths = sorted({os.path.abspath(p) for p in paths if os.path.isfile(p)})
    if not paths:
        print("no candidate found; 检查 --glob 写法（Windows 用正斜杠）", file=sys.stderr)
        return 2

    markers = [m.strip() for m in args.markers.split(",") if m.strip()]
    lkeys = live_keys(args.probe, args.token, args.path) if args.probe else set()

    rows = []
    for p in paths:
        text, raw = read_text(p)
        hit = [m for m in markers if m in text]
        live_hit = [k for k in lkeys if k in text]
        rows.append({
            "path": p,
            "size": len(raw),
            "lines": text.count("\n") + 1,
            "sha256": hashlib.sha256(raw).hexdigest()[:16],
            "markers": hit,
            "live_hit": live_hit,
        })

    rows.sort(key=lambda r: (-len(r["live_hit"]), -r["size"]))
    print("\n{:<8} {:<6} {:<16} {:<28} {}".format("SIZE", "LINES", "SHA256", "MARKERS", "LIVE_KEYS_HIT"))
    for r in rows:
        name = os.path.basename(r["path"])
        print("{:<8} {:<6} {:<16} {:<28} {}".format(
            r["size"], r["lines"], r["sha256"], ",".join(r["markers"])[:27], len(r["live_hit"])))
        print("   " + r["path"])
        if lkeys:
            missing = sorted(lkeys - set(r["live_hit"]))
            print("   live missing: " + (",".join(missing) if missing else "(none) -> 该份可解释全部线上字段"))
    if lkeys:
        best = rows[0]
        print(f"\n[verdict] 首选正本: {best['path']}  (命中 {len(best['live_hit'])}/{len(lkeys)} 个线上字段)")
        print("提醒：仍需 Read 它确认 SECRET / make_jwt / verify_jwt / USERS；把「差分确认」写进结论。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
