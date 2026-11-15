#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""在 bytenode .jsc 的字符串常量池里按锚点 dump 可打印窗口（Part D 步骤 D2）。

bytenode 只是 V8 字节码，字符串常量仍是明文 ASCII；API_CONFIG / URL_CONFIG / WEB_PAGE
三张表成段出现，路径串后紧跟 key 名。

用法:
  python dump_jsc_consts.py <bundle.jsc> API_CONFIG URL_CONFIG WEB_PAGE --window 2048 > jsc_windows.txt
  python dump_jsc_consts.py <bundle.jsc> --grep "/platform/v1" "/passport/" "/creator_api/" > jsc_grep.txt

注意:
  - 输出重定向到文件再用 Read 看（Windows 控制台 GBK 会乱码）。
  - 不要试图从窗口还原完整 JS：`.` 是分隔符/长度前缀，只抽路径与邻近 key/字段名。
"""
import argparse
import re


def printable(b: bytes) -> str:
    return "".join(chr(c) if 32 <= c < 127 else "." for c in b)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("jsc", help="bundle.jsc / server.jsc 路径")
    ap.add_argument("anchors", nargs="*", help="锚点字符串，如 API_CONFIG URL_CONFIG WEB_PAGE")
    ap.add_argument("--window", type=int, default=2048, help="锚点前后各 dump 多少字节")
    ap.add_argument("--max-hits", type=int, default=3, help="每个锚点 dump 几个窗口")
    ap.add_argument("--grep", nargs="*", default=[], help="额外按前缀统计出现位置")
    a = ap.parse_args()

    with open(a.jsc, "rb") as f:
        d = f.read()
    print(f"# file={a.jsc} size={len(d)}")

    for anc in a.anchors:
        needle = anc.encode()
        offs = [m.start() for m in re.finditer(re.escape(needle), d)]
        print(f"\n== {anc}: {len(offs)} hits {offs[:20]}")
        for o in offs[: a.max_hits]:
            lo, hi = max(0, o - a.window), min(len(d), o + a.window)
            print(f"--- offset {o} ---")
            print(printable(d[lo:hi]))

    for g in a.grep:
        needle = g.encode()
        offs = [m.start() for m in re.finditer(re.escape(needle), d)]
        print(f"\n== grep {g}: {len(offs)} hits")
        for o in offs[:10]:
            lo, hi = max(0, o - 120), min(len(d), o + 200)
            print(o, printable(d[lo:hi]))


if __name__ == "__main__":
    main()
