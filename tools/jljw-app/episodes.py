# -*- coding: utf-8 -*-
"""
剧集索引与模糊搜索
==================
catalog.json 存的是「能推广的剧」全量索引（由 build_catalog.py 生成）。
本模块负责加载它、按剧名模糊匹配、给出候选。

搜索为什么要在本地做：
  剧里剧外的 episode/list 的 title 参数受签名约束（传非空即 50001），
  无法远程搜索。所以只能预先建立索引，在本地做匹配。
"""
from __future__ import annotations

import json
import os
import re
import time
from dataclasses import dataclass
from difflib import SequenceMatcher

HERE = os.path.dirname(os.path.abspath(__file__))
CATALOG_FILE = os.path.join(HERE, "catalog.json")

# 转链模式。实测只有 13 能成功，其他值返回 50000
TRANS_CATEGORY = "13"


@dataclass
class Episode:
    id: int
    title: str
    category: int | None = None
    platform_name: str = ""
    supply_name: str = ""
    tags: list = None

    def __post_init__(self):
        self.tags = self.tags or []

    @property
    def trans_title(self) -> str:
        """转链用的 title，与 App 行为一致：抢头观看《剧名》。"""
        return f"抢先观看《{self.title}》"

    def display(self) -> str:
        bits = [self.title]
        if self.platform_name:
            bits.append(self.platform_name)
        return " · ".join(bits)


class Catalog:
    def __init__(self, path: str = CATALOG_FILE):
        self.path = path
        self.items: list[Episode] = []
        self.built_at: str = ""
        self._load()

    def _load(self) -> None:
        if not os.path.exists(self.path):
            return
        try:
            with open(self.path, "r", encoding="utf-8") as fh:
                raw = json.load(fh)
        except Exception:
            return
        self.built_at = raw.get("built_at", "")
        for it in raw.get("items") or []:
            try:
                self.items.append(Episode(
                    id=int(it["id"]),
                    title=it.get("title", ""),
                    category=it.get("category"),
                    platform_name=it.get("platformName", ""),
                    supply_name=it.get("supplyName", ""),
                    tags=it.get("tags") or []))
            except (KeyError, ValueError, TypeError):
                continue

    @property
    def count(self) -> int:
        return len(self.items)

    @property
    def ready(self) -> bool:
        return bool(self.items)

    def reload(self) -> None:
        self.items = []
        self._load()

    # ---------- 搜索 ----------
    def search(self, keyword: str, limit: int = 20) -> list[Episode]:
        """按剧名模糊搜索。

        评分优先级：
          完全相等 > 前缀匹配 > 包含 > 关键词全部命中 > 编辑相似度
        """
        kw = (keyword or "").strip()
        if not kw:
            return self.items[:limit]

        k_low = kw.lower()
        # 关键词按空格/标点拆开，要求全部命中（AND 语义）
        tokens = [t for t in re.split(r"[\s，,、;；|]+", k_low) if t]

        scored: list[tuple[float, Episode]] = []
        for ep in self.items:
            t_low = ep.title.lower()
            score = 0.0

            if t_low == k_low:
                score = 100.0
            elif t_low.startswith(k_low):
                score = 85.0 - len(t_low) * 0.01
            elif k_low in t_low:
                # 越靠前、越短越优
                pos = t_low.index(k_low)
                score = 70.0 - pos * 0.5 - len(t_low) * 0.02
            elif tokens and all(t in t_low for t in tokens):
                score = 55.0 - len(t_low) * 0.02
            else:
                # 编辑相似度兜底（错字、漏字）
                ratio = SequenceMatcher(None, k_low, t_low).ratio()
                if ratio >= 0.45:
                    score = ratio * 40.0

            if score > 0:
                # 同名多部时，平台为抖音的优先（本账号主做抖音）
                if ep.platform_name == "抖音":
                    score += 2.0
                scored.append((score, ep))

        scored.sort(key=lambda x: (-x[0], len(x[1].title)))
        return [e for _, e in scored[:limit]]

    def best(self, keyword: str) -> Episode | None:
        hits = self.search(keyword, limit=1)
        return hits[0] if hits else None

    def by_id(self, eid: int) -> Episode | None:
        for ep in self.items:
            if ep.id == eid:
                return ep
        return None

    def stats(self) -> dict:
        plats = {}
        for ep in self.items:
            plats[ep.platform_name or "未知"] = plats.get(ep.platform_name or "未知", 0) + 1
        return {"count": len(self.items), "built_at": self.built_at,
                "platforms": plats}


# 单例
_catalog: Catalog | None = None


def get_catalog(reload: bool = False) -> Catalog:
    global _catalog
    if _catalog is None:
        _catalog = Catalog()
    elif reload:
        _catalog.reload()
    return _catalog
