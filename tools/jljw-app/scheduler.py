# -*- coding: utf-8 -*-
"""
定时扫描引擎
============
后台周期性检查飞书表格，为新增的（备注非空且无二维码）行自动生成二维码。

关键设计：
  · 只做「补齐」，不碰已有二维码的行（幂等，不会重复生成转链）
  · 单次扫描失败不影响下一轮；连续失败会退避，避免狂刷接口被风控
  · 全部状态通过回调上报，GUI 只负责展示
"""
from __future__ import annotations

import threading
import time
from dataclasses import dataclass, field
from typing import Callable

import core
import table_store as ft
from jljw_api import JljwClient


@dataclass
class ScanState:
    running: bool = False
    interval: int = 300                # 秒
    last_scan_at: float = 0.0
    next_scan_at: float = 0.0
    total_scans: int = 0
    total_done: int = 0                # 累计成功生成数
    consecutive_fail: int = 0
    last_message: str = "未启动"
    last_results: list[core.RowResult] = field(default_factory=list)

    @property
    def countdown(self) -> int:
        """距下次扫描的剩余秒数。"""
        if not self.running:
            return 0
        return max(0, int(self.next_scan_at - time.time()))


class Scheduler:
    """定时扫描器。

    on_log(msg)          日志
    on_state(ScanState)  状态变化（每次扫描结束/启停）
    on_new_qr(RowResult) 生成了新二维码（可用来刷新界面）
    on_rows(rows)        每轮扫描读到的最新表格数据（用于界面自动刷新）
    """

    def __init__(self, client: JljwClient,
                 on_log: Callable[[str], None] | None = None,
                 on_state: Callable[[ScanState], None] | None = None,
                 on_new_qr: Callable[[core.RowResult], None] | None = None,
                 on_rows: Callable[[list], None] | None = None):
        self.client = client
        self.state = ScanState()
        # 备注为空时用微信名兜底（与界面开关联动）
        self.remark_fallback = True
        self._log = on_log or (lambda _m: None)
        self._on_state = on_state or (lambda _s: None)
        self._on_new_qr = on_new_qr or (lambda _r: None)
        self._on_rows = on_rows or (lambda _rows: None)
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    # ---------- 生命周期 ----------
    def start(self, interval: int) -> None:
        if self.state.running:
            self.stop()
        self.state.interval = max(30, int(interval))
        self.state.running = True
        self.state.consecutive_fail = 0
        self.state.next_scan_at = time.time()      # 立刻扫一次
        self.state.last_message = "已启动"
        self._stop.clear()
        self._thread = threading.Thread(target=self._loop, daemon=True)
        self._thread.start()
        self._log(f"定时扫描已启动，间隔 {self.state.interval} 秒")
        self._on_state(self.state)

    def stop(self) -> None:
        if not self.state.running:
            return
        self.state.running = False
        self.state.last_message = "已停止"
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=3)
            self._thread = None
        self._log("定时扫描已停止")
        self._on_state(self.state)

    def scan_now(self) -> None:
        """手动触发一次（不等待定时器）。"""
        self.state.next_scan_at = time.time()
        self._stop.set()          # 唤醒等待
        time.sleep(0.05)
        self._stop.clear()

    @property
    def is_running(self) -> bool:
        return self.state.running

    # ---------- 主循环 ----------
    def _loop(self) -> None:
        while not self._stop.is_set():
            try:
                self._do_scan()
            except Exception as exc:
                self.state.consecutive_fail += 1
                self.state.last_message = f"扫描异常: {exc}"
                self._log(f"扫描异常: {exc}")

            # 失败退避：连续失败时拉长间隔，最多 4 倍
            backoff = min(4, 1 + self.state.consecutive_fail)
            wait = self.state.interval * backoff
            self.state.next_scan_at = time.time() + wait
            self._on_state(self.state)

            # 可被 stop()/scan_now() 唤醒
            self._stop.wait(timeout=wait)
            if self._stop.is_set() and not self.state.running:
                break

    def _do_scan(self) -> None:
        self.state.total_scans += 1
        self.state.last_scan_at = time.time()

        rows = ft.rows()
        # 无论有没有待处理行，都把最新表格数据回传给界面，
        # 否则用户在飞书网页上改了内容，软件这边永远看不到
        try:
            self._on_rows(rows)
        except Exception as exc:
            self._log(f"回传表格数据失败: {exc}")

        # 待处理 = 有剧位还没二维码（一行两个剧时，剧1有码剧2没码也算待处理）
        pending = [r for r in rows
                   if any(not has for _no, _t, has in ft.row_pairs(r))
                   and core.effective_remark(r, self.remark_fallback)]

        if not pending:
            self.state.consecutive_fail = 0
            self.state.last_message = f"第 {self.state.total_scans} 轮：无待处理行"
            self._log(self.state.last_message)
            return

        self._log(f"第 {self.state.total_scans} 轮：发现 {len(pending)} 行待生成")
        results: list[core.RowResult] = []
        ok = fail = 0

        for row in pending:
            if not self.state.running:
                break
            try:
                res = core.generate_for_table(
                    self.client, force=False, only_record=row.record_id,
                    on_progress=self._log)
                results.extend(res.results)
                for r in res.results:
                    if r.status == "done":
                        ok += 1
                        self.state.total_done += 1
                        self._on_new_qr(r)
                    elif r.status == "failed":
                        fail += 1
            except Exception as exc:
                fail += 1
                self._log(f"  {row.account or row.record_id} 失败: {exc}")
            time.sleep(2.5)      # 限速，避免触发服务端 50000 操作频繁

        self.state.last_results = results
        self.state.consecutive_fail = 0 if fail == 0 else self.state.consecutive_fail + 1
        self.state.last_message = (f"第 {self.state.total_scans} 轮完成："
                                   f"成功 {ok}，失败 {fail}")
        self._log(self.state.last_message)
