#!/usr/bin/env python3
"""从 RPC 网关型前端 bundle 中提取「方法名 -> RPC 路径」映射表。

用法（PowerShell 后端一律用绝对路径）：
    python D:\\Artex\\skills\\wasm-encrypted-api-crawl\\scripts\\rpc_table_extract.py <js_dir_or_file> [--json out.json]

适用样本（Hogi / 同类自研 SDK 编译产物）：
    i.CreateWorkspace=t("/workspace/create_workspace",{timeout:3e4,rateLimit:{...}})
    const B=at("/backend_promotion_rpc/xxx",{...})

输出：
    METHOD_PATH 行（可直接粘贴），以及 --json 指定的映射文件。
    同时列出命中的身份/分享相关标识（x-share-token / untrusted-uid / ShareToken ...）。
"""
import argparse
import json
import os
import re
import sys

# 方法名 = 任意标识符(路径字符串, ...)
RE_RPC = re.compile(
    r'[A-Za-z_$][\w$]*\.([A-Za-z_][\w$]*)\s*=\s*[A-Za-z_$][\w$]*\s*\(\s*"(\/[A-Za-z0-9_\-/]+)"'
)
RE_IDENT = re.compile(
    r'x-share-token|x-hogi-[a-z0-9\-]+|untrusted-uid|shareToken|ShareToken|'
    r'ShareVisibilit|CreateShortToken|shortToken|read_file|hogi://'
)


def read_text(path):
    with open(path, "rb") as f:
        raw = f.read()
    if raw[:2] == b"\xff\xfe" or raw[:2] == b"\xfe\xff":
        return raw.decode("utf-16", "ignore")
    return raw.decode("utf-8", "ignore")


def iter_js(target):
    if os.path.isfile(target):
        yield target
        return
    for root, _dirs, files in os.walk(target):
        for name in files:
            if name.endswith((".js", ".mjs")):
                yield os.path.join(root, name)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("target", help="js 文件或目录")
    ap.add_argument("--json", default="", help="映射表落盘路径")
    args = ap.parse_args()

    table = {}
    idents = {}
    for path in iter_js(args.target):
        try:
            s = read_text(path)
        except Exception as e:  # noqa: BLE001
            print(f"[skip] {path}: {e}", file=sys.stderr)
            continue
        for m in RE_RPC.finditer(s):
            method, route = m.group(1), m.group(2)
            table.setdefault(route, method)
        for m in RE_IDENT.finditer(s):
            idents.setdefault(m.group(0), set()).add(os.path.basename(path))

    print(f"# routes={len(table)}  files={sum(1 for _ in iter_js(args.target))}")
    for route in sorted(table):
        print(f"{table[route]}\t{route}")

    if idents:
        print("\n# 身份/分享相关标识命中")
        for k in sorted(idents):
            print(f"{k}\t{','.join(sorted(idents[k]))[:120]}")

    if args.json:
        with open(args.json, "w", encoding="utf-8") as f:
            json.dump({"routes": table,
                       "idents": {k: sorted(v) for k, v in idents.items()}},
                      f, ensure_ascii=False, indent=2)
        print(f"\n[ok] written {args.json}")


if __name__ == "__main__":
    main()
