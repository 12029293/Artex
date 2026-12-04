# -*- coding: utf-8 -*-
"""
二维码本地缓存
==============
剧里剧外的 `episode/trans` 有严格频率限制（返回 `[50000] 操作频繁`），
而同一组（剧 + 备注）生成的二维码其实是等价的——海报 URL 虽带时间戳不同，
但扫码目标、水印备注都一样。

所以把首次生成的结果落盘缓存，命中就直接复用，不再调接口。
这样：
  · 重跑同一批数据不再消耗配额
  · 报错重试时不会重复请求
  · 定时扫描对已处理过的行零开销

缓存键 = md5(剧id | 剧title | 备注)，存 qrcodes/cache/ 下。
"""
from __future__ import annotations

import hashlib
import json
import os
import time

HERE = os.path.dirname(os.path.abspath(__file__))
CACHE_DIR = os.path.join(HERE, "qrcodes", "cache")
INDEX_FILE = os.path.join(CACHE_DIR, "index.json")


def _key(episode_id: int, title: str, remark: str) -> str:
    raw = f"{episode_id}|{title}|{remark}".encode("utf-8")
    return hashlib.md5(raw).hexdigest()


class QRCache:
    def __init__(self, cache_dir: str = CACHE_DIR):
        self.dir = cache_dir
        self.index_path = os.path.join(cache_dir, "index.json")
        os.makedirs(self.dir, exist_ok=True)
        self._index: dict[str, dict] = {}
        self._load()

    def _load(self) -> None:
        if not os.path.exists(self.index_path):
            return
        try:
            with open(self.index_path, "r", encoding="utf-8") as fh:
                self._index = json.load(fh)
        except Exception:
            self._index = {}

    def _save(self) -> None:
        tmp = self.index_path + ".tmp"
        try:
            with open(tmp, "w", encoding="utf-8") as fh:
                json.dump(self._index, fh, ensure_ascii=False, indent=1)
            os.replace(tmp, self.index_path)
        except OSError:
            pass

    def get(self, episode_id: int, title: str, remark: str) -> dict | None:
        """命中则返回 {path, demand_id, qr_content}，否则 None。"""
        k = _key(episode_id, title, remark)
        rec = self._index.get(k)
        if not rec:
            return None
        path = os.path.join(self.dir, rec.get("file", ""))
        if not os.path.exists(path) or os.path.getsize(path) < 1024:
            # 文件丢了就作废这条
            self._index.pop(k, None)
            return None
        rec = dict(rec)
        rec["path"] = path
        return rec

    def put(self, episode_id: int, title: str, remark: str,
            file_path: str, demand_id: int | None,
            qr_content: str = "") -> None:
        """把已生成的二维码存入缓存（复制文件，调用方可以随意删原件）。"""
        import shutil
        k = _key(episode_id, title, remark)
        name = f"{k}.png"
        dst = os.path.join(self.dir, name)
        try:
            shutil.copy2(file_path, dst)
        except OSError:
            return
        self._index[k] = {
            "file": name,
            "demand_id": demand_id,
            "qr_content": qr_content,
            "episode_id": episode_id,
            "title": title,
            "remark": remark,
            "created_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        }
        self._save()

    def stats(self) -> dict:
        return {"count": len(self._index), "dir": self.dir}

    def clear(self) -> int:
        n = len(self._index)
        for rec in self._index.values():
            p = os.path.join(self.dir, rec.get("file", ""))
            try:
                if os.path.exists(p):
                    os.remove(p)
            except OSError:
                pass
        self._index = {}
        self._save()
        return n


_cache: QRCache | None = None


def get_cache() -> QRCache:
    global _cache
    if _cache is None:
        _cache = QRCache()
    return _cache
