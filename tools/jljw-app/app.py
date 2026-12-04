# -*- coding: utf-8 -*-
"""
剧里剧外 · 账号管理工具 — 桌面版
================================
左侧：飞书表格账号列表，一键批量生成二维码
右侧：收益数据（按时间/备注/账户筛选）+ 数据总览 + 单条二维码试跑
底部：定时扫描（自动为新行补齐二维码）

设计原则：
  · 所有耗时操作放后台线程，界面不卡
  · 接口的已知限制（分页只能取第一页）如实展示，不假装能查全量；
    收益订单逐次累积到本地库，时间/备注/账户筛选在本地完成
  · 二维码生成后就地预览，确认可扫再上传
"""
from __future__ import annotations

import datetime as dt
import os
import queue
import subprocess
import sys
import threading
import time
import traceback
import webbrowser

# ---- 修复 tkinter 高 DPI 模糊（必须在 import tkinter 前） ----
if sys.platform == "win32":
    try:
        import ctypes
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except Exception:
        pass

import tkinter as tk
from tkinter import filedialog, messagebox, ttk

import core
import earnings_store
import episodes
import table_store as ft
import qr_cache
from jljw_api import JljwClient, Session
from scheduler import Scheduler, ScanState

APP_TITLE = "剧里剧外 · 账号管理"
SESSION_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                            "session.json")

# ---- 配色（跟随系统深色习惯，用稳妥的中性色） ----
C_BG = "#1e1f22"
C_PANEL = "#2b2d31"
C_CARD = "#313338"
C_TEXT = "#e6e6e6"
C_DIM = "#9aa0a6"
C_ACCENT = "#5865f2"
C_OK = "#3ba55d"
C_WARN = "#faa61a"
C_ERR = "#ed4245"


def load_session() -> Session | None:
    """从 session.json 读会话；不存在则用内置默认值。"""
    import json
    if os.path.exists(SESSION_FILE):
        try:
            with open(SESSION_FILE, "r", encoding="utf-8") as fh:
                return Session.from_dict(json.load(fh))
        except Exception:
            pass
    return Session(
        uid=6483483,
        sign="Bt6NVcxOe_1Mc7xASXGJ6cUBSzfW-drKba4=",
        at="49e762f41cc0934a86d5f2e1bafd2839",
        risk_token="720f873a7a78eea0d59c9cca0be692b3",
    )


def save_session(s: Session) -> None:
    import json
    with open(SESSION_FILE, "w", encoding="utf-8") as fh:
        json.dump(s.to_dict(), fh, ensure_ascii=False, indent=2)


class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title(APP_TITLE)
        self.geometry("1300x800")
        self.minsize(1080, 660)
        self.configure(bg=C_BG)

        self.session = load_session()
        self.client = JljwClient(self.session)
        self.rows: list[ft.Row] = []
        self.dashboard: core.Dashboard | None = None
        self.logq: queue.Queue[str] = queue.Queue()
        self.uiqueue: queue.Queue = queue.Queue()   # 跨线程 UI 任务
        self.busy = False
        self.scheduler: Scheduler | None = None
        self._batch_done = False
        self._last_batch = None

        self._style()
        self._build()

        self.scheduler = Scheduler(
            self.client,
            on_log=self.log,
            on_state=lambda s: self.ui(self._render_scan_state, s),
            on_new_qr=lambda r: self.ui(self._on_new_qr, r),
            on_rows=lambda rows: self.ui(self._apply_rows, rows),
        )

        self.after(80, self._pump_ui)
        self.after(120, self._drain_log)
        self.after(250, self.refresh_all)
        self.after(1000, self._tick_countdown)

    # ---------------- 跨线程 UI 调度 ----------------
    def ui(self, fn, *a, **kw):
        """线程安全地把 fn 排到主线程执行。

        tkinter 不是线程安全的：后台线程直接调 after() 会抛
        'main thread is not in main loop'。统一走队列，由主线程消费。
        """
        self.uiqueue.put((fn, a, kw))

    def _pump_ui(self):
        try:
            while True:
                fn, a, kw = self.uiqueue.get_nowait()
                try:
                    fn(*a, **kw)
                except Exception as exc:
                    print(f"[ui] 回调异常: {exc}", file=sys.stderr)
        except queue.Empty:
            pass
        self.after(50, self._pump_ui)

    # ---------------- 样式 ----------------
    def _style(self):
        st = ttk.Style(self)
        try:
            st.theme_use("clam")
        except tk.TclError:
            pass
        st.configure(".", background=C_BG, foreground=C_TEXT,
                     fieldbackground=C_PANEL, borderwidth=0)
        st.configure("TFrame", background=C_BG)
        st.configure("Panel.TFrame", background=C_PANEL)
        st.configure("TLabel", background=C_BG, foreground=C_TEXT,
                     font=("Microsoft YaHei UI", 10))
        st.configure("Dim.TLabel", background=C_BG, foreground=C_DIM,
                     font=("Microsoft YaHei UI", 9))
        st.configure("H1.TLabel", background=C_BG, foreground=C_TEXT,
                     font=("Microsoft YaHei UI", 15, "bold"))
        st.configure("Card.TLabel", background=C_CARD, foreground=C_TEXT,
                     font=("Microsoft YaHei UI", 10))
        st.configure("CardDim.TLabel", background=C_CARD, foreground=C_DIM,
                     font=("Microsoft YaHei UI", 9))
        st.configure("Big.TLabel", background=C_CARD, foreground=C_TEXT,
                     font=("Microsoft YaHei UI", 19, "bold"))
        st.configure("TButton", background=C_PANEL, foreground=C_TEXT,
                     font=("Microsoft YaHei UI", 10), padding=(12, 6))
        st.map("TButton", background=[("active", "#3a3d43")])
        st.configure("Accent.TButton", background=C_ACCENT,
                     foreground="#ffffff", font=("Microsoft YaHei UI", 10, "bold"),
                     padding=(14, 7))
        st.map("Accent.TButton", background=[("active", "#4752c4")])
        st.configure("Treeview", background=C_PANEL, fieldbackground=C_PANEL,
                     foreground=C_TEXT, rowheight=27, borderwidth=0,
                     font=("Microsoft YaHei UI", 9))
        st.configure("Treeview.Heading", background=C_CARD, foreground=C_DIM,
                     font=("Microsoft YaHei UI", 9, "bold"), relief="flat")
        st.map("Treeview", background=[("selected", C_ACCENT)],
               foreground=[("selected", "#ffffff")])
        st.configure("TNotebook", background=C_BG, borderwidth=0)
        st.configure("TNotebook.Tab", background=C_PANEL, foreground=C_DIM,
                     padding=(16, 7), font=("Microsoft YaHei UI", 10))
        st.map("TNotebook.Tab",
               background=[("selected", C_CARD)],
               foreground=[("selected", C_TEXT)])
        st.configure("TProgressbar", background=C_ACCENT,
                     troughcolor=C_PANEL, borderwidth=0)
        # Combobox：clam 主题下默认是浅底深字，深色界面里必须显式覆盖，
        # 否则只改 foreground 会出现"空白框"
        st.configure("TCombobox",
                     fieldbackground=C_PANEL, background=C_PANEL,
                     foreground=C_TEXT, arrowcolor=C_TEXT,
                     selectbackground=C_PANEL, selectforeground=C_TEXT,
                     bordercolor=C_PANEL, lightcolor=C_PANEL,
                     darkcolor=C_PANEL, padding=3)
        st.map("TCombobox",
               fieldbackground=[("readonly", C_PANEL), ("disabled", C_PANEL)],
               foreground=[("readonly", C_TEXT), ("disabled", C_DIM)],
               selectbackground=[("readonly", C_PANEL)],
               selectforeground=[("readonly", C_TEXT)],
               background=[("readonly", C_PANEL)],
               arrowcolor=[("readonly", C_TEXT)])
        # 下拉列表（Tk 原生 Listbox，不走 ttk 样式，用 option 设置）
        self.option_add("*TCombobox*Listbox.background", C_PANEL)
        self.option_add("*TCombobox*Listbox.foreground", C_TEXT)
        self.option_add("*TCombobox*Listbox.selectBackground", C_ACCENT)
        self.option_add("*TCombobox*Listbox.selectForeground", "#ffffff")

    # ---------------- 布局 ----------------
    def _build(self):
        # 顶栏
        top = ttk.Frame(self)
        top.pack(fill="x", padx=18, pady=(14, 6))
        ttk.Label(top, text="剧里剧外 · 账号管理", style="H1.TLabel").pack(side="left")
        self.status_lbl = ttk.Label(top, text="初始化…", style="Dim.TLabel")
        self.status_lbl.pack(side="left", padx=16)
        ttk.Button(top, text="打开飞书表格",
                   command=self.open_table).pack(side="right", padx=4)
        ttk.Button(top, text="刷新", command=self.refresh_all).pack(side="right", padx=4)

        # 主体：左账号表 / 右收益与数据
        body = ttk.Frame(self)
        body.pack(fill="both", expand=True, padx=18, pady=(0, 6))
        body.columnconfigure(0, weight=11)
        body.columnconfigure(1, weight=9)
        body.rowconfigure(0, weight=1)

        self._build_left(body)
        self._build_right(body)

        # 定时扫描条
        self._build_scanner()

        # 日志条
        logf = ttk.Frame(self)
        logf.pack(fill="x", padx=18, pady=(0, 12))
        self.logtxt = tk.Text(logf, height=4, bg=C_PANEL, fg=C_DIM,
                              insertbackground=C_TEXT, relief="flat",
                              font=("Consolas", 9), wrap="word")
        self.logtxt.pack(fill="x", side="left", expand=True)
        sb = ttk.Scrollbar(logf, command=self.logtxt.yview)
        sb.pack(side="right", fill="y")
        self.logtxt.configure(yscrollcommand=sb.set, state="disabled")

        self.progress = ttk.Progressbar(self, mode="indeterminate")
        self.progress.pack(fill="x", padx=18, pady=(0, 10))

    def _build_left(self, parent):
        f = ttk.Frame(parent)
        f.grid(row=0, column=0, sticky="nsew", padx=(0, 9))
        f.rowconfigure(1, weight=1)
        f.columnconfigure(0, weight=1)

        head = ttk.Frame(f)
        head.grid(row=0, column=0, columnspan=2, sticky="ew", pady=(0, 8))
        ttk.Label(head, text="表格账号", style="H1.TLabel").pack(side="left")
        self.count_lbl = ttk.Label(head, text="—", style="Dim.TLabel")
        self.count_lbl.pack(side="left", padx=10)
        self.btn_run = ttk.Button(head, text="批量生成二维码",
                                  style="Accent.TButton", command=self.run_batch)
        self.btn_run.pack(side="right")

        cols = ("序号", "账号", "剧名1", "剧名2", "备注", "二维码", "收益")
        self.tree = ttk.Treeview(f, columns=cols, show="headings",
                                 selectmode="browse")
        self._col_widths = {"序号": 40, "账号": 72, "剧名1": 148, "剧名2": 148,
                            "备注": 92, "二维码": 62, "收益": 56}
        for c in cols:
            self.tree.heading(c, text=c)
            self.tree.column(c, width=self._col_widths[c],
                             minwidth=self._col_widths[c],
                             stretch=False,
                             anchor="center" if c in ("序号", "二维码", "收益")
                             else "w")
        self.tree.grid(row=1, column=0, sticky="nsew")
        vs = ttk.Scrollbar(f, orient="vertical", command=self.tree.yview)
        vs.grid(row=1, column=1, sticky="ns")
        self.tree.configure(yscrollcommand=vs.set)
        self.tree.bind("<Double-1>", self._on_row_double)

        # 剧名分发开关 + 备注兜底开关
        opt = ttk.Frame(f)
        opt.grid(row=2, column=0, columnspan=2, sticky="w", pady=(7, 0))
        self.by_episode = tk.BooleanVar(value=True)
        tk.Checkbutton(
            opt, text="按「剧名」列自动匹配剧集", variable=self.by_episode,
            bg=C_BG, fg=C_TEXT, selectcolor=C_PANEL,
            activebackground=C_BG, activeforeground=C_TEXT,
            font=("Microsoft YaHei UI", 9), bd=0,
            highlightthickness=0,
            command=self._sync_fallback).pack(side="left")
        self.remark_fallback = tk.BooleanVar(value=True)
        tk.Checkbutton(
            opt, text="备注为空时用微信名代替", variable=self.remark_fallback,
            bg=C_BG, fg=C_TEXT, selectcolor=C_PANEL,
            activebackground=C_BG, activeforeground=C_TEXT,
            font=("Microsoft YaHei UI", 9), bd=0,
            highlightthickness=0,
            command=self._sync_fallback).pack(side="left", padx=(14, 0))

        self.catalog_lbl = ttk.Label(opt, text="", style="Dim.TLabel")
        self.catalog_lbl.pack(side="left", padx=10)

        hint = ttk.Label(
            f, style="Dim.TLabel",
            text="双击一行单独生成 · 二维码列 ✓ 表示已上传")
        hint.grid(row=3, column=0, columnspan=2, sticky="w", pady=(4, 0))

    def _fit_columns(self, event):
        """按可用宽度分配列宽，保证所有列都铺满、不留空白。"""
        avail = event.width - 4
        if avail < 200:
            return
        flex = ("剧名", "备注")
        fixed = {k: v for k, v in self._col_widths.items() if k not in flex}
        used = sum(fixed.values())
        rest = max(120, avail - used)
        w_ep = int(rest * 0.56)
        w_rm = rest - w_ep
        for c in self.tree["columns"]:
            if c == "剧名":
                self.tree.column(c, width=w_ep)
            elif c == "备注":
                self.tree.column(c, width=w_rm)
            else:
                self.tree.column(c, width=self._col_widths[c])

    def _build_right(self, parent):
        f = ttk.Frame(parent)
        f.grid(row=0, column=1, sticky="nsew", padx=(9, 0))
        f.rowconfigure(0, weight=1)
        f.columnconfigure(0, weight=1)

        nb = ttk.Notebook(f)
        nb.grid(row=0, column=0, sticky="nsew")
        self.nb = nb

        # --- 收益数据（默认页：时间/备注/账户筛选） ---
        tab0 = ttk.Frame(nb)
        nb.add(tab0, text="  收益数据  ")
        self._build_earnings(tab0)
        self.render_earnings()

        # --- 仪表盘 ---
        tab1 = ttk.Frame(nb)
        nb.add(tab1, text="  数据总览  ")
        self._build_dashboard(tab1)

        # --- 单条试跑 ---
        tab2 = ttk.Frame(nb)
        nb.add(tab2, text="  单条试跑  ")
        self._build_single(tab2)

    def _build_dashboard(self, parent):
        parent.columnconfigure(0, weight=1)
        parent.rowconfigure(3, weight=1)

        # 收益卡片
        cards = ttk.Frame(parent)
        cards.grid(row=0, column=0, sticky="ew", pady=(14, 8), padx=12)
        for i in range(2):
            cards.columnconfigure(i, weight=1)
        self.profit_labels = {}
        keys = ["今日预估(元)", "本月预估(元)", "上月预估(元)", "累计到账(元)"]
        for i, k in enumerate(keys):
            card = tk.Frame(cards, bg=C_CARD, padx=14, pady=10)
            card.grid(row=i // 2, column=i % 2, sticky="ew",
                      padx=4, pady=4)
            tk.Label(card, text=k, bg=C_CARD, fg=C_DIM,
                     font=("Microsoft YaHei UI", 9)).pack(anchor="w")
            v = tk.Label(card, text="—", bg=C_CARD, fg=C_TEXT,
                         font=("Microsoft YaHei UI", 18, "bold"))
            v.pack(anchor="w")
            self.profit_labels[k] = v

        # 账户信息
        self.user_lbl = ttk.Label(parent, text="账号：—", style="Dim.TLabel")
        self.user_lbl.grid(row=1, column=0, sticky="w", padx=16, pady=(4, 8))

        # 分成汇总
        self.share_lbl = ttk.Label(parent, text="分成：—", style="Dim.TLabel")
        self.share_lbl.grid(row=2, column=0, sticky="w", padx=16, pady=(0, 6))

        # 订单 / 分成 两个表
        nb2 = ttk.Notebook(parent)
        nb2.grid(row=3, column=0, sticky="nsew", padx=12, pady=(0, 12))

        self.order_tree = self._mini_table(
            nb2, "订单", ("订单号", "剧名", "金额", "状态"),
            (90, 150, 70, 90))
        nb2.add(self.order_tree.master, text="订单")

        self.share_tree = self._mini_table(
            nb2, "分成", ("剧名", "平台", "订单数", "充值分成", "广告分成", "合计"),
            (140, 70, 60, 80, 80, 70))
        nb2.add(self.share_tree.master, text="分成")

        self.trunc_lbl = ttk.Label(parent, style="Dim.TLabel", text="")
        self.trunc_lbl.grid(row=4, column=0, sticky="w", padx=16, pady=(0, 10))

    def _mini_table(self, parent, name, cols, widths,
                    wide: tuple = ("剧名", "状态")):
        f = ttk.Frame(parent)
        t = ttk.Treeview(f, columns=cols, show="headings", height=8)
        for c, w in zip(cols, widths):
            t.heading(c, text=c)
            t.column(c, width=w, anchor="w" if c in wide else "center")
        t.pack(fill="both", expand=True, side="left")
        sb = ttk.Scrollbar(f, orient="vertical", command=t.yview)
        sb.pack(side="right", fill="y")
        t.configure(yscrollcommand=sb.set)
        return t

    # ---------------- 收益数据（筛选） ----------------
    def _build_earnings(self, parent):
        parent.columnconfigure(0, weight=1)
        parent.rowconfigure(2, weight=1)

        # --- 筛选栏 ---
        bar = ttk.Frame(parent)
        bar.grid(row=0, column=0, sticky="ew", padx=12, pady=(12, 2))

        r0 = ttk.Frame(bar)
        r0.pack(fill="x")
        ttk.Label(r0, text="时间", style="Dim.TLabel").pack(side="left")
        self.range_var = tk.StringVar(value="全部")
        rng = ttk.Combobox(r0, textvariable=self.range_var, width=7,
                           state="readonly", values=earnings_store.PRESETS)
        rng.pack(side="left", padx=(4, 10))
        rng.bind("<<ComboboxSelected>>", lambda _e: self.render_earnings())
        ttk.Label(r0, text="从", style="Dim.TLabel").pack(side="left")
        self.date_from = tk.StringVar()
        e1 = tk.Entry(r0, textvariable=self.date_from, width=10,
                      bg=C_PANEL, fg=C_TEXT, insertbackground=C_TEXT,
                      relief="flat", font=("Microsoft YaHei UI", 9))
        e1.pack(side="left", padx=(2, 4))
        e1.bind("<Return>", lambda _e: self.render_earnings())
        ttk.Label(r0, text="到", style="Dim.TLabel").pack(side="left")
        self.date_to = tk.StringVar()
        e2 = tk.Entry(r0, textvariable=self.date_to, width=10,
                      bg=C_PANEL, fg=C_TEXT, insertbackground=C_TEXT,
                      relief="flat", font=("Microsoft YaHei UI", 9))
        e2.pack(side="left", padx=(2, 8))
        e2.bind("<Return>", lambda _e: self.render_earnings())
        ttk.Label(r0, style="Dim.TLabel",
                  text="（YYYY-MM-DD，时间选「自定义」时生效）").pack(side="left")
        ttk.Button(r0, text="查询", style="Accent.TButton",
                   command=self.render_earnings).pack(side="right", padx=(6, 0))
        ttk.Button(r0, text="重置",
                   command=self.reset_earnings_filters).pack(side="right")

        r1 = ttk.Frame(bar)
        r1.pack(fill="x", pady=(7, 0))
        ttk.Label(r1, text="备注", style="Dim.TLabel").pack(side="left")
        self.remark_filter = tk.StringVar()
        self.remark_box = ttk.Combobox(r1, textvariable=self.remark_filter,
                                       width=16)
        self.remark_box.pack(side="left", padx=(4, 16))
        self.remark_box.bind("<Return>", lambda _e: self.render_earnings())
        self.remark_box.bind("<<ComboboxSelected>>",
                             lambda _e: self.render_earnings())
        ttk.Label(r1, text="账户", style="Dim.TLabel").pack(side="left")
        self.account_filter = tk.StringVar()
        self.account_box = ttk.Combobox(r1, textvariable=self.account_filter,
                                        width=14)
        self.account_box.pack(side="left", padx=(4, 0))
        self.account_box.bind("<Return>", lambda _e: self.render_earnings())
        self.account_box.bind("<<ComboboxSelected>>",
                              lambda _e: self.render_earnings())
        ttk.Label(r1, style="Dim.TLabel",
                  text="（关键字包含匹配，可下拉选择）").pack(side="left", padx=(10, 0))

        # --- 汇总行 ---
        self.earn_summary = ttk.Label(parent, text="—", style="Dim.TLabel")
        self.earn_summary.grid(row=1, column=0, sticky="w", padx=16,
                               pady=(8, 4))

        # --- 明细表 ---
        nb2 = ttk.Notebook(parent)
        nb2.grid(row=2, column=0, sticky="nsew", padx=12, pady=(0, 4))

        # 注意：_mini_table 内部会创建承载 frame，parent 必须直接传
        # notebook（与数据总览页一致），用 nb.add(frame) 挂载才能正常显示
        self.earn_order_tree = self._mini_table(
            nb2, "",
            ("付款时间", "备注", "账户", "推广名", "充值", "收益", "状态"),
            (95, 110, 92, 150, 56, 56, 78),
            wide=("备注", "推广名"))
        nb2.add(self.earn_order_tree.master, text=" 订单明细 ")

        self.earn_acct_tree = self._mini_table(
            nb2, "",
            ("账户", "备注", "剧名", "收益(元)", "二维码"),
            (95, 145, 195, 66, 60),
            wide=("备注", "剧名"))
        self.earn_acct_tree.tag_configure("subtotal", foreground=C_WARN)
        nb2.add(self.earn_acct_tree.master, text=" 账户汇总 ")

        self.earn_hint = ttk.Label(
            parent, style="Dim.TLabel",
            text="服务端每次仅返回最近 10 笔订单且不支持远程筛选；"
                 "软件会把每次刷新的订单累积到本地（data/earnings_orders.json），"
                 "越用越全。")
        self.earn_hint.grid(row=3, column=0, sticky="w", padx=16, pady=(0, 10))

    def reset_earnings_filters(self):
        self.range_var.set("全部")
        self.date_from.set("")
        self.date_to.set("")
        self.remark_filter.set("")
        self.account_filter.set("")
        self.render_earnings()

    def _earnings_date_range(self):
        """当前筛选条件下的时间区间。"""
        if self.range_var.get() == "自定义":
            start = earnings_store.parse_date(self.date_from.get())
            end = earnings_store.parse_date(self.date_to.get())
            if start and end and start > end:
                start, end = end, start
            return start, end
        return earnings_store.quick_range(self.range_var.get())

    def render_earnings(self):
        """按当前筛选条件渲染收益数据（纯本地，不调接口）。"""
        start, end = self._earnings_date_range()
        rem = self.remark_filter.get().strip()
        acc = self.account_filter.get().strip()
        mapping = {r.account: r.remark for r in self.rows if r.account}

        # 下拉候选随表格数据更新（不改变当前输入）
        self.remark_box.configure(
            values=sorted({r.remark for r in self.rows if r.remark}))
        self.account_box.configure(
            values=sorted({r.account for r in self.rows if r.account}))

        # --- 订单明细 ---
        orders = earnings_store.load()
        filtered = earnings_store.apply_filters(
            orders, start, end, rem, acc, mapping)
        self.earn_order_tree.delete(*self.earn_order_tree.get_children())
        total_pay = total_fee = 0.0
        for o in filtered:
            d = earnings_store.parse_time(o.get("time", ""))
            total_pay += float(o.get("amount") or 0)
            total_fee += float(o.get("fee") or 0)
            acc_name = earnings_store.account_for_order(o, mapping) or "—"
            self.earn_order_tree.insert("", "end", values=(
                d.isoformat() if d else "—",
                (o.get("remark") or "").strip() or "—",
                acc_name,
                (o.get("title") or "—")[:16],
                f"{o.get('amount') or 0:.2f}",
                f"{o.get('fee') or 0:.2f}" if o.get("fee") else "—",
                o.get("status") or "—"))

        # --- 账户汇总（表格行按账户分组 + 小计，按剧位逐行展示） ---
        # 一行可填多个剧（剧名1/剧名2），每个剧位单独一行，
        # 二维码状态对应自己的附件列
        self.earn_acct_tree.delete(*self.earn_acct_tree.get_children())
        groups: dict[str, list] = {}
        for row in self.rows:
            rp = ft.row_pairs(row)
            if not rp:                       # 没填剧名的行不进汇总
                continue
            if acc and acc not in (row.account or ""):
                continue
            if rem and rem not in (row.remark or ""):
                continue
            groups.setdefault(row.account or "(未填账户)", []).append((row, rp))

        rev_total = 0.0
        n_drama = 0
        for name in sorted(groups):
            items = groups[name]
            sub = 0.0
            for row, rp in items:
                sub += row.revenue
                rev_total += row.revenue
                for i, (no, title, has) in enumerate(rp):
                    n_drama += 1
                    self.earn_acct_tree.insert("", "end", values=(
                        row.account or "—" if i == 0 else "",
                        (row.remark or "—") if i == 0 else "",
                        f"[{no}] {(title or '—')[:16]}",
                        f"{row.revenue:.2f}" if i == 0 and row.revenue else "-",
                        "✓" if has else "—"))
            self.earn_acct_tree.insert("", "end", values=(
                "", f"└ 小计 {sum(len(rp) for _r, rp in items)} 个剧",
                "", f"{sub:.2f}", ""),
                tags=("subtotal",))

        # --- 汇总 ---
        bits = [f"订单 {len(filtered)} 笔 · 充值 ¥{total_pay:.2f}"
                f" · 收益 ¥{total_fee:.2f}"]
        if start or end:
            bits.append(f"时间 {start or '…'} ~ {end or '…'}")
        if rem:
            bits.append(f"备注含「{rem}」")
        if acc:
            bits.append(f"账户含「{acc}」")
        bits.append(f"账户汇总 {len(groups)} 个账户 · {n_drama} 个剧"
                    f" · 表内收益 ¥{rev_total:.2f}")
        self.earn_summary.configure(text="    |    ".join(bits))

    def _build_single(self, parent):
        parent.columnconfigure(0, weight=1)

        # --- 剧名搜索 ---
        ttk.Label(parent, text="① 搜索剧名", style="Dim.TLabel").grid(
            row=0, column=0, sticky="w", padx=16, pady=(14, 4))
        srow = ttk.Frame(parent)
        srow.grid(row=1, column=0, sticky="ew", padx=16)
        srow.columnconfigure(0, weight=1)
        self.search_var = tk.StringVar()
        sent = tk.Entry(srow, textvariable=self.search_var, bg=C_PANEL,
                        fg=C_TEXT, insertbackground=C_TEXT, relief="flat",
                        font=("Microsoft YaHei UI", 10))
        sent.grid(row=0, column=0, sticky="ew", ipady=5)
        sent.bind("<Return>", lambda _e: self.do_search())
        sent.bind("<KeyRelease>", self._on_search_key)
        ttk.Button(srow, text="搜索", command=self.do_search).grid(
            row=0, column=1, padx=(6, 0))

        # 候选列表
        self.hit_list = tk.Listbox(
            parent, height=4, bg=C_PANEL, fg=C_TEXT,
            selectbackground=C_ACCENT, selectforeground="#ffffff",
            relief="flat", font=("Microsoft YaHei UI", 9),
            highlightthickness=0, activestyle="none")
        self.hit_list.grid(row=2, column=0, sticky="ew", padx=16, pady=(4, 0))
        self.hit_list.bind("<<ListboxSelect>>", self._on_hit_select)
        self._hits: list = []

        # --- 备注 ---
        ttk.Label(parent, text="② 推广备注（印在二维码水印上）",
                  style="Dim.TLabel").grid(row=3, column=0, sticky="w",
                                           padx=16, pady=(10, 4))
        row = ttk.Frame(parent)
        row.grid(row=4, column=0, sticky="ew", padx=16)
        row.columnconfigure(0, weight=1)
        self.remark_var = tk.StringVar()
        ent = tk.Entry(row, textvariable=self.remark_var, bg=C_PANEL, fg=C_TEXT,
                       insertbackground=C_TEXT, relief="flat",
                       font=("Microsoft YaHei UI", 10))
        ent.grid(row=0, column=0, sticky="ew", ipady=5)
        ent.bind("<Return>", lambda _e: self.run_single())
        ttk.Button(row, text="生成", style="Accent.TButton",
                   command=self.run_single).grid(row=0, column=1, padx=(6, 0))

        self.picked_lbl = ttk.Label(parent, text="未选择剧集",
                                    style="Dim.TLabel")
        self.picked_lbl.grid(row=5, column=0, sticky="w", padx=16, pady=(6, 0))
        self._picked_ep = None

        self.qr_canvas = tk.Canvas(parent, bg=C_CARD, height=240,
                                   highlightthickness=0)
        self.qr_canvas.grid(row=6, column=0, sticky="nsew", padx=16, pady=10)
        parent.rowconfigure(6, weight=1)

        self.single_info = ttk.Label(parent, text="", style="Dim.TLabel")
        self.single_info.grid(row=7, column=0, sticky="w", padx=16, pady=(0, 4))

        btns = ttk.Frame(parent)
        btns.grid(row=8, column=0, sticky="w", padx=16, pady=(0, 12))
        self.btn_save = ttk.Button(btns, text="保存图片", state="disabled",
                                   command=self.save_qr)
        self.btn_save.pack(side="left")
        self._last_qr: str = ""

    # ---------- 剧名搜索 ----------
    def _on_search_key(self, event):
        """输入停顿 300ms 后自动搜索。"""
        if event.keysym in ("Return", "Up", "Down", "Escape"):
            return
        if getattr(self, "_search_job", None):
            try:
                self.after_cancel(self._search_job)
            except Exception:
                pass
        self._search_job = self.after(300, self.do_search)

    def do_search(self):
        kw = self.search_var.get().strip()
        self.hit_list.delete(0, "end")
        self._hits = []
        if not kw:
            return
        try:
            self._hits = episodes.get_catalog().search(kw, limit=12)
        except Exception as exc:
            self.log(f"搜索出错: {exc}")
            return

        if not self._hits:
            self.hit_list.insert("end", f"  未找到「{kw}」——试试更短的关键词")
            self.picked_lbl.configure(text="未选择剧集", foreground=C_WARN)
            self._picked_ep = None
            return

        for ep in self._hits:
            self.hit_list.insert("end", f"  {ep.title}   [{ep.platform_name}]")
        # 默认选中第一个：用户通常就是要最匹配的那部，
        # 让他必须点一下才能生成是多余的摩擦
        if self._hits:
            self.hit_list.selection_set(0)
            self.hit_list.activate(0)
            self._on_hit_select()

    def _on_hit_select(self, _e=None):
        sel = self.hit_list.curselection()
        if not sel or not self._hits:
            return
        idx = sel[0]
        if idx >= len(self._hits):
            return
        ep = self._hits[idx]
        self._picked_ep = ep
        self.picked_lbl.configure(
            text=f"已选：{ep.title}  ·  {ep.platform_name}  ·  id={ep.id}",
            foreground=C_OK)

    def _build_scanner(self):
        """底部定时扫描控制条。"""
        f = tk.Frame(self, bg=C_CARD, padx=14, pady=10)
        f.pack(fill="x", padx=18, pady=(0, 8))

        left = tk.Frame(f, bg=C_CARD)
        left.pack(side="left")

        tk.Label(left, text="定时扫描", bg=C_CARD, fg=C_TEXT,
                 font=("Microsoft YaHei UI", 10, "bold")).pack(side="left")

        self.scan_dot = tk.Label(left, text="●", bg=C_CARD, fg=C_DIM,
                                 font=("Microsoft YaHei UI", 12))
        self.scan_dot.pack(side="left", padx=(10, 4))

        self.scan_status = tk.Label(
            left, text="未启动", bg=C_CARD, fg=C_DIM,
            font=("Microsoft YaHei UI", 9))
        self.scan_status.pack(side="left")

        # 间隔选择
        mid = tk.Frame(f, bg=C_CARD)
        mid.pack(side="left", padx=(20, 0))
        tk.Label(mid, text="间隔", bg=C_CARD, fg=C_DIM,
                 font=("Microsoft YaHei UI", 9)).pack(side="left")
        self.interval_var = tk.StringVar(value="5 分钟")
        self.interval_box = ttk.Combobox(
            mid, textvariable=self.interval_var, width=8, state="readonly",
            values=["1 分钟", "5 分钟", "10 分钟", "30 分钟", "1 小时"],
            font=("Microsoft YaHei UI", 9))
        # clam 主题下 Combobox 默认前景色偏暗，需显式覆盖
        self.interval_box.configure(foreground=C_TEXT)
        self.interval_box.pack(side="left", padx=6)

        right = tk.Frame(f, bg=C_CARD)
        right.pack(side="right")

        self.btn_scan_toggle = tk.Button(
            right, text="启动定时扫描", command=self.toggle_scheduler,
            bg=C_ACCENT, fg="#ffffff", relief="flat", bd=0,
            font=("Microsoft YaHei UI", 9, "bold"),
            padx=14, pady=5, cursor="hand2",
            activebackground="#4752c4", activeforeground="#ffffff")
        self.btn_scan_toggle.pack(side="right", padx=(8, 0))

        self.btn_scan_now = tk.Button(
            right, text="立即扫描", command=self.scan_now,
            bg=C_PANEL, fg=C_TEXT, relief="flat", bd=0,
            font=("Microsoft YaHei UI", 9),
            padx=12, pady=5, cursor="hand2",
            activebackground="#3a3d43", activeforeground=C_TEXT)
        self.btn_scan_now.pack(side="right")

    def _interval_seconds(self) -> int:
        m = {"1 分钟": 60, "5 分钟": 300, "10 分钟": 600,
             "30 分钟": 1800, "1 小时": 3600}
        return m.get(self.interval_var.get(), 300)

    def toggle_scheduler(self):
        if not self.scheduler:
            return
        if self.scheduler.is_running:
            self.scheduler.stop()
        else:
            self.scheduler.start(self._interval_seconds())
        self._sync_scan_button()

    def scan_now(self):
        if not self.scheduler:
            return
        if not self.scheduler.is_running:
            # 未启动时：启动并以当前间隔运行，同时立刻扫一轮
            self.scheduler.start(self._interval_seconds())
            self._sync_scan_button()
        else:
            self.scheduler.scan_now()
        self.log("已触发手动扫描")

    def _sync_scan_button(self):
        running = bool(self.scheduler and self.scheduler.is_running)
        if running:
            self.btn_scan_toggle.configure(text="停止定时扫描",
                                           bg="#4e5058")
        else:
            self.btn_scan_toggle.configure(text="启动定时扫描",
                                           bg=C_ACCENT)

    def _render_scan_state(self, st: ScanState):
        self._sync_scan_button()
        if st.running:
            self.scan_dot.configure(fg=C_OK)
            cnt = st.countdown
            self.scan_status.configure(
                text=f"{st.last_message} · 下次 {cnt//60}:{cnt%60:02d} "
                     f"· 累计生成 {st.total_done}",
                fg=C_DIM)
        else:
            self.scan_dot.configure(fg=C_DIM)
            self.scan_status.configure(
                text=f"{st.last_message} · 累计生成 {st.total_done}",
                fg=C_DIM)

    def _tick_countdown(self):
        """每秒更新倒计时。"""
        if self.scheduler and self.scheduler.is_running:
            self._render_scan_state(self.scheduler.state)
        self.after(1000, self._tick_countdown)

    def _on_new_qr(self, res: core.RowResult):
        """定时扫描生成了新二维码 → 刷新表格。"""
        self.log(f"[定时] {res.account or res.record_id} 已生成二维码")
        self.refresh_all()

    def _apply_rows(self, rows: list):
        """定时扫描每轮读到的最新表格数据 → 直接刷新界面。

        这样用户在飞书网页上增删改记录后，软件这边一个扫描周期内
        就能看到，不用手动点「刷新」。
        """
        self.rows = rows
        self._render_rows()
        self.render_earnings()

    # ---------------- 日志 ----------------
    def log(self, msg: str):
        self.logq.put(msg)

    def _drain_log(self):
        try:
            while True:
                msg = self.logq.get_nowait()
                self.logtxt.configure(state="normal")
                self.logtxt.insert("end", msg + "\n")
                self.logtxt.see("end")
                self.logtxt.configure(state="disabled")
        except queue.Empty:
            pass
        self.after(120, self._drain_log)

    # ---------------- 数据加载 ----------------
    def refresh_all(self):
        if self.busy:
            return
        self._bg(self._do_refresh, on_done=None)

    def _do_refresh(self):
        self.ui(self._set_status, "正在读取…")
        try:
            self.rows = ft.rows()
            self.ui(self._render_rows)
            self.log(f"表格读取完成：{len(self.rows)} 行"
                     f"（表 {ft.TABLE_ID}）")
        except Exception as exc:
            self.log(f"读表失败: {exc}")
            self.ui(self._set_status, "读表失败")

        d = core.sync_dashboard(self.client)
        self.dashboard = d
        self.ui(self._render_dashboard)

        # 订单合并进本地收益库（去重累积），再渲染筛选页
        try:
            _, added = earnings_store.merge(d.orders)
            if added:
                self.log(f"收益：本地新增 {added} 笔订单"
                         f"（本地共 {len(earnings_store.load())} 笔）")
        except Exception as exc:
            self.log(f"收益库合并失败: {exc}")
        self.ui(self.render_earnings)
        self.ui(self._set_status, "就绪")

    def _render_rows(self):
        self.tree.delete(*self.tree.get_children())
        shown = 0
        for r in self.rows:
            # 跳过全空的行
            if not (r.account or r.remark or r.dramas):
                continue
            shown += 1
            p = {no: (title, bool(r.qr_by_pair.get(no)))
                 for no, title in r.dramas.items()}
            t1, q1 = p.get(1, ("", False))
            t2, q2 = p.get(2, ("", False))
            if 2 in r.dramas:
                qr = f"{'✓' if q1 else '—'}{'✓' if q2 else '—'}"
            else:
                qr = "✓" if q1 else "—"
            self.tree.insert(
                "", "end",
                iid=r.record_id,
                values=(shown, r.account or "(未填)", t1 or "—", t2 or "—",
                        (r.remark[:16] + "…") if len(r.remark) > 16 else r.remark,
                        qr,
                        f"{r.revenue:.2f}" if r.revenue else "-"))
        self.count_lbl.configure(text=f"{shown} 条记录")

        # 索引状态
        try:
            st = episodes.get_catalog().stats()
            cs = qr_cache.get_cache().stats()
            bits = []
            if st["count"]:
                bits.append(f"剧库 {st['count']} 部")
            else:
                bits.append("剧库未建立")
            if cs["count"]:
                bits.append(f"缓存 {cs['count']} 张")
            self.catalog_lbl.configure(text=" · ".join(bits))
        except Exception:
            pass

    def _render_dashboard(self):
        d = self.dashboard
        if not d:
            return
        for k, lbl in self.profit_labels.items():
            v = d.profit.get(k)
            lbl.configure(text=f"¥{v}" if v not in (None, "") else "—",
                          fg=C_OK if v and float(v or 0) > 0 else C_TEXT)

        if d.user:
            self.user_lbl.configure(
                text=f"账号：{d.user.get('name','')} "
                     f"({d.user.get('phone','')})  UID {d.user.get('uid','')}")
        else:
            self.user_lbl.configure(text="账号：会话无效", foreground=C_ERR)

        self.share_lbl.configure(
            text=f"分成：合计 ¥{d.total_share:.2f} · 订单 {d.total_orders} 笔 "
                 f"· 平台 {len(d.platforms)} 个")

        self.order_tree.delete(*self.order_tree.get_children())
        for o in d.orders:
            self.order_tree.insert("", "end", values=(
                o["orderNo"], o["title"][:22],
                f"{o['amount']:.2f}", o["status"]))

        self.share_tree.delete(*self.share_tree.get_children())
        for s in d.shares:
            self.share_tree.insert("", "end", values=(
                s["title"][:20], s["category"], s["orders"],
                f"{s['rechargeShare']:.2f}", f"{s['adShare']:.2f}",
                f"{s['total']:.2f}"))

        parts = []
        if d.orders_truncated:
            parts.append("订单仅显示服务端第一页")
        if d.shares_truncated:
            parts.append("分成仅显示服务端第一页")
        if d.errors:
            parts.append("部分接口异常：" + "；".join(d.errors[:2]))
        self.trunc_lbl.configure(
            text=("⚠ " + " · ".join(parts)) if parts else "")

    # ---------------- 操作 ----------------
    def run_batch(self):
        if self.busy:
            return
        n_new = sum(1 for r in self.rows for _no, _t, has in ft.row_pairs(r)
                    if not has)
        if n_new == 0:
            if not messagebox.askyesno(
                    "没有待处理剧位",
                    "所有剧位都已有二维码。\n要强制重新生成全部吗？"):
                return
            force = True
        else:
            force = False
            if not messagebox.askyesno(
                    "确认生成",
                    f"将为 {n_new} 个剧位生成二维码并上传到表格。\n\n继续吗？"):
                return
        self._bg(lambda: self._do_batch(force))

    def _make_matcher(self):
        """按「剧名」开关决定是否启用剧名匹配。"""
        if not self.by_episode.get():
            return None
        return core.make_title_matcher(
            allow_auto=False,
            on_unmatched=lambda r, title, msg: self.log(
                f"  {r.account or r.record_id}「{title}」{msg}，跳过"))

    def _sync_fallback(self):
        """把「备注兜底」开关同步给定时扫描器。"""
        if self.scheduler:
            self.scheduler.remark_fallback = self.remark_fallback.get()

    def _do_batch(self, force: bool):
        self.ui(self._lock_ui)
        try:
            res = core.generate_for_table(
                self.client, force=force, matcher=self._make_matcher(),
                remark_fallback_account=self.remark_fallback.get(),
                on_progress=self.log)
            self.ui(self._after_batch, res)
        except Exception as exc:
            self.log(f"批量任务异常: {exc}\n{traceback.format_exc()[:600]}")
            self.ui(self._unlock_ui)

    def _run_batch_no_dialog(self, force: bool = False):
        """批量生成但不弹模态框（供定时/自动化调用）。"""
        self._batch_done = False
        self.ui(self._lock_ui)
        try:
            res = core.generate_for_table(
                self.client, force=force, matcher=self._make_matcher(),
                remark_fallback_account=self.remark_fallback.get(),
                on_progress=self.log)
            self._last_batch = res
            self.ui(self._render_rows_safe)
        except Exception as exc:
            self.log(f"批量异常: {exc}")
        finally:
            self._batch_done = True
            self.ui(self._unlock_ui)

    def _render_rows_safe(self):
        """重新读表并渲染，不触发状态栏覆盖。"""
        try:
            self.rows = ft.rows()
            self._render_rows()
            self.render_earnings()
        except Exception as exc:
            self.log(f"刷新失败: {exc}")

    def _after_batch(self, res):
        self._unlock_ui()
        msg = (f"成功 {res.done} · 跳过 {res.skipped} · 失败 {res.failed}")
        self._set_status(msg)

        # 剧名分发时，把匹配结果也列出来，方便核对
        detail = []
        for r in res.results:
            if r.status == "done" and r.episode_title:
                detail.append(f"✓ {r.account or r.record_id} → {r.episode_title}")
            elif r.status == "skipped" and "剧名" in r.message:
                detail.append(f"· {r.account or r.record_id} → {r.message}")

        if res.failed:
            errs = "\n".join(f"· {r.account or r.record_id}: {r.message}"
                             for r in res.results if r.status == "failed")
            messagebox.showwarning("部分失败", f"{msg}\n\n{errs[:900]}")
        elif detail:
            messagebox.showinfo("完成", msg + "\n\n" + "\n".join(detail[:15]))
        else:
            messagebox.showinfo("完成", msg)
        self.refresh_all()

    def _on_row_double(self, _e):
        sel = self.tree.selection()
        if not sel:
            return
        rid = sel[0]
        row = next((r for r in self.rows if r.record_id == rid), None)
        if not row:
            return
        if not row.remark and not (
                self.remark_fallback.get() and row.account.strip()):
            messagebox.showwarning(
                "无法生成", "该行备注为空且没有微信名，请先填写。")
            return
        if row.has_qr and not messagebox.askyesno(
                "已有二维码", f"{row.account} 已有二维码，要重新生成吗？"):
            return
        self._bg(lambda: self._do_batch_row(rid))

    def _do_batch_row(self, rid):
        self.ui(self._lock_ui)
        try:
            res = core.generate_for_table(
                self.client, force=True, only_record=rid,
                matcher=self._make_matcher(),
                remark_fallback_account=self.remark_fallback.get(),
                on_progress=self.log)
            self.ui(self._after_batch, res)
        except Exception as exc:
            self.log(f"失败: {exc}")
            self.ui(self._unlock_ui)

    def run_single(self):
        remark = self.remark_var.get().strip()
        if not remark:
            messagebox.showwarning("提示", "请先输入备注")
            return
        if not self._picked_ep:
            messagebox.showwarning(
                "提示", "请先搜索并在下方列表中选择一部剧集")
            return
        if self.busy:
            return
        ep = self._picked_ep
        self._bg(lambda: self._do_single(remark, ep.id, ep.trans_title))

    def _do_single(self, remark: str, episode_id: int, episode_title: str):
        self.ui(self._lock_ui)
        try:
            self.log(f"生成预览：{remark} / 《{episode_title[:20]}》")
            r = core.preview_qrcode(self.client, remark,
                                   episode_id=episode_id,
                                   episode_title=episode_title)
            if r.status != "done":
                self.log(f"失败: {r.message}")
                self.ui(self._show_error, "生成失败", r.message)
                self.ui(self._unlock_ui)
                return
            self._last_qr = r.qr_path
            self.ui(self._show_qr, r)
            self.ui(self._unlock_ui)
        except Exception as exc:
            self.log(f"异常: {exc}")
            self.ui(self._unlock_ui)

    def _show_qr(self, r: core.RowResult):
        """把二维码画到画布上。

        tk.PhotoImage 的 file= 参数在 Windows 下同样不支持非 ASCII 路径
        （和 cv2.imread 一个毛病），所以先把图读成字节再用 data= 构造。
        """
        try:
            with open(r.qr_path, "rb") as fh:
                raw = fh.read()
            img = tk.PhotoImage(data=raw)

            # 画布尺寸可能还没完成布局，取到 0 时用默认值兜底
            w = self.qr_canvas.winfo_width()
            h = self.qr_canvas.winfo_height()
            if w <= 1 or h <= 1:
                w, h = 400, 260
            size = max(60, min(w, h) - 24)

            # 逐级缩小直到放得下
            factor = 1
            while img.width() // factor > size or img.height() // factor > size:
                factor += 1
            if factor > 1:
                img = img.subsample(factor, factor)

            self.qr_canvas.delete("all")
            self.qr_canvas.create_image(w // 2, h // 2, image=img)
            self.qr_canvas.image = img          # 必须持引用，否则被回收

            self.single_info.configure(
                text=f"已生成 · demandId={r.demand_id} · {r.episode_title[:26]}")
            self.btn_save.configure(state="normal")
        except Exception as exc:
            self.log(f"预览失败: {exc}")

    def save_qr(self):
        if not self._last_qr or not os.path.exists(self._last_qr):
            return
        dst = filedialog.asksaveasfilename(
            defaultextension=".png", filetypes=[("PNG 图片", "*.png")],
            initialfile=os.path.basename(self._last_qr))
        if dst:
            import shutil
            shutil.copy2(self._last_qr, dst)
            self.log(f"已保存到 {dst}")

    def open_table(self):
        webbrowser.open(ft.table_url())

    # ---------------- 状态 ----------------
    def _set_status(self, text: str):
        self.status_lbl.configure(text=text)

    def _lock_ui(self):
        self.busy = True
        self.btn_run.configure(state="disabled")
        self.progress.start(12)
        self._set_status("处理中…")

    def _unlock_ui(self):
        self.busy = False
        self.btn_run.configure(state="normal")
        self.progress.stop()

    def _show_error(self, title: str, msg: str):
        messagebox.showerror(title, msg)

    def _bg(self, fn, on_done=None):
        def wrap():
            try:
                fn()
            except Exception as exc:
                self.log(f"后台任务异常: {exc}")
                self.ui(self._unlock_ui)
            finally:
                if on_done:
                    self.ui(on_done)
        threading.Thread(target=wrap, daemon=True).start()


def main():
    app = App()
    app.mainloop()


if __name__ == "__main__":
    main()
