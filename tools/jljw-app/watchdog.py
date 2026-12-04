# -*- coding: utf-8 -*-
"""
无界面值守 · 剧位变动检测版（不消耗钉钉自动化次数）
==================================================
每 60 秒轮询钉钉表格，对比 剧1/剧2/剧3 列的上次快照：
  · 有新增或修改的剧位 → 按剧位顺序自动生成二维码并回传到对应的「码N」列
    （剧位已有旧码时直接替换；修改触发的重做优先复用本地缓存，不重复调接口）
  · 没有变动的行/剧位 → 什么都不做
  · 首 次 启 动（无历史快照）= 补齐模式：给「有剧名但没码」的剧位生成，
    已有码的剧位一律不动；之后恢复只监听变动。
    快照存 data/drama_snapshot.json，重启不丢状态

用法：
    python watchdog.py          # 默认每 60 秒扫一轮
    python watchdog.py 90       # 自定义间隔（秒，最低 60）

日志：logs/watchdog.log；只允许一个实例运行（锁文件 watchdog.lock）。
"""
from __future__ import annotations

import datetime
import json
import os
import sys
import time

import core
import table_store as ft
from jljw_api import JljwClient

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
LOG_DIR = os.path.join(BASE_DIR, "logs")
LOCK_FILE = os.path.join(BASE_DIR, "watchdog.lock")
SNAPSHOT_FILE = os.path.join(BASE_DIR, "data", "drama_snapshot.json")

# 监听哪些剧位列的变动（当前表只用 剧1~剧3；以后加剧4/剧5 改这里即可）
WATCH_SLOTS = {1, 2, 3}

# 同一剧位生成失败时最多连续重试几次（每轮扫描算一次），超过则暂停，
# 等 下 次 改 动 该 剧 名 才 会 再 触 发，避免每分钟空转重试
MAX_RETRY = 3

# 失败重试计数（内存，重启归零）
_fail_counts: dict[tuple[str, int], int] = {}


def _log(msg: str) -> None:
    line = f"[{datetime.datetime.now():%Y-%m-%d %H:%M:%S}] {msg}"
    print(line, flush=True)
    try:
        os.makedirs(LOG_DIR, exist_ok=True)
        with open(os.path.join(LOG_DIR, "watchdog.log"), "a",
                  encoding="utf-8") as fh:
            fh.write(line + "\n")
    except OSError:
        pass


def _acquire_lock() -> bool:
    """锁文件里记 PID；已有存活实例则退出，残留死锁自动清理。"""
    if os.path.exists(LOCK_FILE):
        try:
            with open(LOCK_FILE, "r", encoding="utf-8") as fh:
                pid = int(fh.read().strip() or 0)
            if pid > 0:
                probe = os.popen(f"tasklist /FI \"PID eq {pid}\" /NH").read()
                if str(pid) in probe:
                    return False
        except (ValueError, OSError):
            pass
        try:
            os.remove(LOCK_FILE)
        except OSError:
            pass
    with open(LOCK_FILE, "w", encoding="utf-8") as fh:
        fh.write(str(os.getpid()))
    return True


def _load_session():
    """与 app.load_session 等价：读 session.json，缺省用内置值。
    不 import app，避免引入 tkinter 依赖（无界面环境没有 GUI 库）。"""
    from jljw_api import Session
    path = os.path.join(BASE_DIR, "session.json")
    if os.path.exists(path):
        try:
            with open(path, "r", encoding="utf-8") as fh:
                return Session.from_dict(json.load(fh))
        except Exception:
            pass
    return Session(
        uid=6483483,
        sign="Bt6NVcxOe_1Mc7xASXGJ6cUBSzfW-drKba4=",
        at="49e762f41cc0934a86d5f2e1bafd2839",
        risk_token="720f873a7a78eea0d59c9cca0be692b3",
    )


# ---------------- 快照 ----------------
def load_snapshot() -> dict[str, dict[int, str]]:
    """{record_id: {剧位序号: 上次看到的剧名}}；文件不存在返回空表。"""
    if os.path.exists(SNAPSHOT_FILE):
        try:
            with open(SNAPSHOT_FILE, "r", encoding="utf-8") as fh:
                raw = json.load(fh)
            return {rid: {int(no): t for no, t in slots.items()}
                    for rid, slots in raw.items()}
        except Exception as exc:
            _log(f"快照读取失败，按首次启动处理: {exc}")
    return {}


def save_snapshot(snap: dict[str, dict[int, str]]) -> None:
    os.makedirs(os.path.dirname(SNAPSHOT_FILE), exist_ok=True)
    tmp = SNAPSHOT_FILE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump({rid: {str(no): t for no, t in slots.items()}
                   for rid, slots in snap.items()},
                  fh, ensure_ascii=False, indent=1)
    os.replace(tmp, SNAPSHOT_FILE)


# ---------------- 主逻辑 ----------------
def diff_slots(rows: list, snap: dict[str, dict[int, str]]) -> dict[str, set[int]]:
    """对比快照，返回 {record_id: 发生新增/修改的剧位序号集合}。

    只关心 WATCH_SLOTS 里的剧位；剧名被清空视为「撤掉」，不触发生成。
    同时把本次看到的最新值写回 snap（调用方在生成成功前不应落盘失败剧位）。
    """
    changed: dict[str, set[int]] = {}
    for row in rows:
        old = snap.get(row.record_id, {})
        cur: dict[int, str] = {}
        for no, title, _has in ft.row_pairs(row):
            cur[no] = title
            if no not in WATCH_SLOTS:
                continue
            if title and old.get(no) != title:
                changed.setdefault(row.record_id, set()).add(no)
        snap[row.record_id] = cur
    return changed


def main() -> int:
    if not _acquire_lock():
        _log("已有值守实例在运行，本次退出")
        return 0

    interval = 60
    for arg in sys.argv[1:]:
        if arg.isdigit():
            interval = max(60, int(arg))

    try:
        client = JljwClient(_load_session())
        matcher = core.make_title_matcher(allow_auto=True)
        snap = load_snapshot()
        first_run = not snap
        if first_run:
            _log("首次启动（无历史快照）：补齐模式——给有剧名但没码的剧位生成，"
                 "已有码的一律不动")

        _log(f"值守启动，每 {interval} 秒轮询一次；"
             f"监听剧位 {sorted(WATCH_SLOTS)} 的新增/修改。"
             f"此脚本不消耗钉钉自动化次数。")

        while True:
            try:
                rows = ft.rows()
                changed = diff_slots(rows, snap)

                if first_run:
                    # 补齐：有剧名但没码的剧位（新部署的表格存量一次到位）
                    pending = []
                    for row in rows:
                        slots_todo = {no for no, title, has
                                      in ft.row_pairs(row)
                                      if no in WATCH_SLOTS and title and not has}
                        if slots_todo:
                            pending.append((row, slots_todo))
                    _log(f"首启补齐：{len(pending)} 行有待生成剧位")
                    for row, slots in pending:
                        _log(f"{row.account or row.record_id}："
                             f"补齐剧位 {sorted(slots)}")
                        core.generate_for_table(
                            client,
                            force=False,            # 只补没码的
                            only_record=row.record_id,
                            matcher=matcher,
                            on_progress=_log,
                            remark_fallback_account=True,
                            slot_filter=lambda no, _t: no in slots,
                        )
                    save_snapshot(snap)
                    first_run = False
                    _log(f"首启补齐完成（快照 {len(snap)} 行），"
                         f"之后开始监听变动")
                elif not changed:
                    _log(f"轮询：无剧位变动")
                else:
                    save_snapshot(snap)      # 先落盘，失败的剧位下面回滚
                    for rid, slots in changed.items():
                        row = next((r for r in rows
                                    if r.record_id == rid), None)
                        if row is None:
                            continue
                        _log(f"{row.account or rid}：剧位 {sorted(slots)} "
                             f"有新增/修改，开始生成")
                        res = core.generate_for_table(
                            client,
                            force=True,                 # 修改过的剧位替换旧码
                            only_record=rid,
                            matcher=matcher,
                            on_progress=_log,
                            remark_fallback_account=True,
                            slot_filter=lambda no, _t: no in slots,
                        )
                        # 失败的剧位回滚快照，下一轮自动重试（最多 MAX_RETRY 次）
                        rolled_back = []
                        for r in res.results:
                            if r.status == "failed" and r.pair_no:
                                key = (rid, r.pair_no)
                                _fail_counts[key] = _fail_counts.get(key, 0) + 1
                                if _fail_counts[key] < MAX_RETRY:
                                    old_title = snap.get(rid, {}).get(r.pair_no)
                                    # 把快照回滚成「旧值不存在」的样子，
                                    # 让下一轮仍然判定为变动
                                    if rid in snap:
                                        snap[rid].pop(r.pair_no, None)
                                    rolled_back.append(r.pair_no)
                                else:
                                    _log(f"剧{r.pair_no} 连续失败 "
                                         f"{_fail_counts[key]} 次，暂停重试"
                                         f"（重新编辑该 剧名 可再触发）")
                        if rolled_back:
                            save_snapshot(snap)
                            _log(f"失败剧位 {rolled_back} 已回滚快照，下轮重试")
            except Exception as exc:
                _log(f"本轮扫描异常: {exc}")

            time.sleep(interval)
    except KeyboardInterrupt:
        _log("收到停止信号")
        return 0
    except Exception as exc:
        _log(f"值守异常退出: {exc}")
        return 1
    finally:
        try:
            os.remove(LOCK_FILE)
        except OSError:
            pass


if __name__ == "__main__":
    sys.exit(main())
