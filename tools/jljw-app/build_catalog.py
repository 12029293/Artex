# -*- coding: utf-8 -*-
"""剧集索引：枚举所有可访问的分类/筛选组合，把能拿到的剧建成「剧名 → id」索引。

背景（见 FINDINGS.md）：
  · GET 参数受签名约束，改任何非空值即 50001
  · 但抓包保留了若干个「category 各不同」的合法 URL，每个是一把独立钥匙
  · 因此能通过「多把钥匙」覆盖多个分类，扩大候选池

本脚本负责：
  1. 从抓包 flows 提取所有合法的 episode/list URL
  2. 逐个请求，收集剧集（id / title / category / platform / 是否可推广）
  3. 输出 catalog.json 供软件搜索使用
"""
from __future__ import annotations

import glob
import json
import os
import re
import sys
import time
import urllib.parse

import requests

SIGN = "Bt6NVcxOe_1Mc7xASXGJ6cUBSzfW-drKba4="
H = {
    "User-Agent": "jljw4Android", "android_versionName": "1.7.7",
    "android_sign": SIGN, "android_model": "23117RK66C", "android_osver": "15",
}

HERE = os.path.dirname(os.path.abspath(__file__))
FLOW_DIRS = [
    r"D:\Artex\data\tasks\17\i2420\flows",
    r"D:\Artex\data\tasks\17\i2415",
]
OUT = os.path.join(HERE, "catalog.json")

# 公共参数前缀（不属于业务参数）
_PUBLIC_KEYS = {
    "_at", "_platform", "uid", "risk_token", "_atype", "_av", "sign",
    "is64", "versionName", "_app", "_channel",
}


def collect_urls() -> list[dict]:
    """从抓包文件里收集所有合法的 episode/list 与 searchType URL。"""
    found: dict[str, dict] = {}

    for d in FLOW_DIRS:
        if not os.path.isdir(d):
            continue
        for f in sorted(glob.glob(os.path.join(d, "*.json"))):
            try:
                with open(f, encoding="utf-8") as fh:
                    obj = json.load(fh)
            except Exception:
                continue
            url = (obj.get("request") or {}).get("url", "")
            if "api.lebuybuy.com" not in url:
                continue
            if "episode/list" not in url and "episode/searchType" not in url:
                continue
            if "_at=" not in url:
                continue
            qs = url.split("?", 1)[1] if "?" in url else ""
            pairs = urllib.parse.parse_qsl(qs, keep_blank_values=True)
            biz = {k: v for k, v in pairs if k not in _PUBLIC_KEYS}
            # 用 path + 业务参数做去重键
            key = url.split("?")[0] + "|" + json.dumps(biz, sort_keys=True,
                                                       ensure_ascii=False)
            if key not in found:
                found[key] = {"url": url, "params": biz,
                              "kind": ("searchType" if "searchType" in url
                                       else "list")}
    return list(found.values())


def fetch(url: str) -> dict | None:
    try:
        r = requests.get(url, headers=H, timeout=25)
        j = r.json()
    except Exception as exc:
        print(f"    网络错误: {exc}")
        return None
    if j.get("code") != 10000:
        print(f"    code={j.get('code')} {j.get('msg')}")
        return None
    return j.get("data") or {}


def main() -> int:
    print("=" * 70)
    print("剧集索引构建")
    print("=" * 70)

    entries = collect_urls()
    print(f"\n从抓包中找到 {len(entries)} 个合法查询组合\n")

    catalog: dict[int, dict] = {}
    cat_summary: dict[str, int] = {}

    for i, e in enumerate(entries, 1):
        p = e["params"]
        cat = p.get("category", "?")
        label = (f"category={cat} "
                 f"platform={p.get('platformFilter', '-')} "
                 f"sort={p.get('sortFilter', '-')}")
        print(f"[{i}/{len(entries)}] {label}")
        data = fetch(e["url"])
        time.sleep(0.4)
        if not data:
            continue

        # searchType 返回筛选条件元数据，不是剧集
        if e["kind"] == "searchType":
            types = data.get("searchType") or data.get("list") or []
            print(f"    searchType 元数据 {len(types)} 项，跳过")
            continue

        lst = data.get("list") or []
        new = 0
        for it in lst:
            tid = it.get("id")
            if not tid:
                continue
            if tid not in catalog:
                catalog[tid] = {
                    "id": tid,
                    "title": it.get("title", ""),
                    "category": it.get("category"),
                    "categoryName": it.get("categoryName", ""),
                    "platform": it.get("platform"),
                    "platformName": it.get("platformName", ""),
                    "supplyName": it.get("supplyName", ""),
                    "tags": it.get("tags") or [],
                    "payTags": it.get("payTags") or [],
                    "cover": it.get("coverImage", ""),
                }
                new += 1
        cat_summary[str(cat)] = cat_summary.get(str(cat), 0) + len(lst)
        print(f"    返回 {len(lst)} 条，新增 {new}，累计 {len(catalog)}")

    print("\n" + "=" * 70)
    print(f"总计 {len(catalog)} 部剧")
    print("=" * 70)
    for c, n in sorted(cat_summary.items(), key=lambda x: -x[1]):
        print(f"  category={c}: 累计出现 {n} 次")

    if not catalog:
        print("\n未取到任何剧集，请检查抓包文件与凭证是否有效。")
        return 1

    with open(OUT, "w", encoding="utf-8") as fh:
        json.dump({"built_at": time.strftime("%Y-%m-%d %H:%M:%S"),
                   "count": len(catalog),
                   "items": list(catalog.values())},
                  fh, ensure_ascii=False, indent=1)
    print(f"\n已写入 {OUT}")

    # 展示前几部
    print("\n样例：")
    for it in list(catalog.values())[:8]:
        print(f"  {it['id']:>8}  {it['title'][:36]:38s} "
              f"{it['platformName']:6s} {it['categoryName']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
