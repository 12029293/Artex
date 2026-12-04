# -*- coding: utf-8 -*-
"""收益数据：本地累积 + 筛选
=================================
服务端硬限制（见 jljw_api.py）：列表接口只能拿第一页 10 条，
任何非空查询参数都会破坏签名 —— 无法远程按时间/备注/账户搜索。

对策：每次刷新把最新一页订单合并进本地 JSON（按订单 id 去重），
随使用时间增长，本地数据越攒越多，筛选才有意义。
"""
from __future__ import annotations

import datetime as dt
import json
import os
import re

DATA_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data")
STORE_FILE = os.path.join(DATA_DIR, "earnings_orders.json")

_TIME_RE = re.compile(r"(\d{4})-(\d{1,2})-(\d{1,2})")

PRESETS = ["全部", "今日", "近7天", "近30天", "本月", "上月", "自定义"]


def parse_time(s: str) -> dt.date | None:
    """从「付款时间：2026-11-30 00:00:00」里抠出日期。"""
    if not s:
        return None
    m = _TIME_RE.search(str(s))
    if not m:
        return None
    try:
        return dt.date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
    except ValueError:
        return None


def parse_date(s: str) -> dt.date | None:
    """解析用户输入的 YYYY-MM-DD，解析失败返回 None。"""
    m = _TIME_RE.search((s or "").strip())
    if not m:
        return None
    try:
        return dt.date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
    except ValueError:
        return None


def load() -> list[dict]:
    if not os.path.exists(STORE_FILE):
        return []
    try:
        with open(STORE_FILE, "r", encoding="utf-8") as fh:
            data = json.load(fh)
        return data if isinstance(data, list) else []
    except Exception:
        return []


def save(orders: list[dict]) -> None:
    os.makedirs(DATA_DIR, exist_ok=True)
    tmp = STORE_FILE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(orders, fh, ensure_ascii=False, indent=1)
    os.replace(tmp, STORE_FILE)


def _sort_key(o: dict):
    d = parse_time(o.get("time", ""))
    return (d or dt.date.min, str(o.get("id") or ""))


def merge(new_orders: list[dict]) -> tuple[list[dict], int]:
    """合并新订单（按 id/orderNo 去重），返回 (全量列表, 新增条数)。"""
    cur = load()
    seen = {o.get("id") or o.get("orderNo") for o in cur}
    added = 0
    for o in new_orders or []:
        key = o.get("id") or o.get("orderNo")
        if key in seen:
            continue
        seen.add(key)
        cur.append(dict(o))
        added += 1
    if added:
        cur.sort(key=_sort_key, reverse=True)
        save(cur)
    return cur, added


def quick_range(preset: str, today: dt.date | None = None):
    """预设时间范围 -> (start, end)；None 表示不限。"""
    t = today or dt.date.today()
    if preset == "今日":
        return t, t
    if preset == "近7天":
        return t - dt.timedelta(days=6), t
    if preset == "近30天":
        return t - dt.timedelta(days=29), t
    if preset == "本月":
        return t.replace(day=1), t
    if preset == "上月":
        first_this = t.replace(day=1)
        last_prev = first_this - dt.timedelta(days=1)
        return last_prev.replace(day=1), last_prev
    return None, None          # 全部（自定义由界面自行解析）


def apply_filters(orders: list[dict],
                  start: dt.date | None,
                  end: dt.date | None,
                  remark: str = "",
                  account: str = "",
                  account_remarks: dict | None = None) -> list[dict]:
    """按 时间区间 / 备注 / 账户 过滤订单。

    account_remarks: {微信名: 备注} —— 订单上没有「账户」字段，
    只有推广备注；账户筛选通过「该账户在表格里的备注」映射到订单，
    同时兜底匹配订单推广名/备注里的账户名子串。
    """
    rem = (remark or "").strip()
    acc = (account or "").strip()
    mapping = account_remarks or {}

    acc_remarks: set[str] = set()
    if acc:
        for name, rk in mapping.items():
            if rk and (acc in name or name in acc):
                acc_remarks.add(rk)

    out: list[dict] = []
    for o in orders:
        d = parse_time(o.get("time", ""))
        if (start or end) and not d:
            continue                      # 限定了时间却无日期，无法确认，排除
        if start and d < start:
            continue
        if end and d > end:
            continue

        r = (o.get("remark") or "").strip()
        title = (o.get("title") or "").strip()
        if rem and rem not in r:
            continue
        if acc:
            if r and any(rk and (rk == r or rk in r or r in rk)
                         for rk in acc_remarks):
                pass
            elif acc in title or acc in r:
                pass
            else:
                continue
        out.append(o)
    return out


def account_for_order(o: dict, account_remarks: dict) -> str:
    """反查订单属于哪个微信账户（按备注映射），查不到返回空。"""
    r = (o.get("remark") or "").strip()
    if not r:
        return ""
    for name, rk in account_remarks.items():
        if rk and (rk == r or rk in r or r in rk):
            return name
    return ""
