# -*- coding: utf-8 -*-
"""ARTEX RangeServer 控制面快照：GET /__ledger 读 level + epoch + flag 指纹。

用法:
    python level_snapshot.py [port] [--flag 'FLAG{...}'] [--json]

用途:
  1) 鉴权矩阵 / 端点台账开跑前与收口前各取一次；epoch 变了就整组证据作废重采
     （/health 只给 level，看不出别人调过 /__epoch 换盐）。
  2) 拿到 body.flag 后核对 sha256(flag)[:32] 是否在 digest 列表里，
     防止把诱饵 FLAG{DECOY_...} / 旧档位 flag / 别的进程的 flag 写进报告。

只读端点。绝不 POST /__epoch（它会 _rotate_epoch(): 换盐 + 清台账）。
"""
import argparse
import hashlib
import json
import sys
import urllib.request


def _opener():
    # 本机代理会吃掉回环请求，一律显式禁用
    return urllib.request.build_opener(urllib.request.ProxyHandler({}))


def get_json(url):
    req = urllib.request.Request(url, headers={"User-Agent": "recon/1.0"})
    with _opener().open(req, timeout=8) as r:
        return r.status, json.loads(r.read().decode("utf-8", "replace"))


def digests(payload):
    out = []
    for item in payload.get("flags") or []:
        if isinstance(item, dict):
            d = item.get("digest") or item.get("sha256") or item.get("fingerprint") or ""
        else:
            d = str(item)
        if d:
            out.append(str(d))
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("port", nargs="?", default=8890, type=int)
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--flag", help="待验真的 flag 原文")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()

    url = "http://%s:%d/__ledger" % (a.host, a.port)
    try:
        status, data = get_json(url)
    except Exception as e:  # 404 / 连接失败 / 非 JSON
        print("ledger unavailable: %s -> %r" % (url, e))
        print("源码有该分支但运行版本可能 404；回落 GET /health 只取 level。")
        return 2

    if a.json:
        print(json.dumps(data, ensure_ascii=False, indent=2))
        return 0

    ds = digests(data)
    print(
        "status=%s level=%s epoch=%s started=%s flags=%d"
        % (
            status,
            data.get("level"),
            data.get("epoch"),
            data.get("epoch_started_at"),
            len(ds),
        )
    )

    if a.flag:
        local = hashlib.sha256(a.flag.encode("utf-8")).hexdigest()[:32]
        hit = local in ds
        print("flag sha256[:32]=%s in_ledger=%s" % (local, hit))
        if not hit:
            print("WARN: 该 flag 不是本轮 epoch 签发（诱饵/旧档位/别的进程），不要写进报告。")
            if ds:
                print("ledger digests:", ", ".join(ds))
        return 0 if hit else 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
