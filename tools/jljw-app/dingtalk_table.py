# -*- coding: utf-8 -*-
"""钉钉 AI 表格读写（通过 dws CLI，用户 OAuth 登录态）
======================================================
与 feishu_table.py 同构的后端实现，屏蔽 dws CLI 的调用细节：

  1. dws 是 npm 的 .cmd 包装脚本，subprocess 直接调 'dws' 会报
     FileNotFoundError → 必须解析到 dws.cmd 绝对路径
  2. cells 的 key 是 fieldId（不是字段名）→ 启动时用 field list
     把字段名解析成 fieldId 并缓存
  3. 附件上传用 +attachment-put（confirmation=user_required）→ 必须带 --yes
  4. 全量读记录用 +record-query --all（CLI 自己翻页）

前置条件：本机已执行 `dws auth login` 登录钉钉（token 过期 CLI 会自动刷新）。
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
from dataclasses import dataclass, field
from typing import Any

# 默认绑定（组织「无人直播」的剧里剧外·账号登记）
BASE_TOKEN_DEFAULT = "1OQX0akWmxB6AwaBfNqNkKYZ8GlDd3mE"
TABLE_ID_DEFAULT = "LJnXNz4"

FIELD_DEFAULTS = {
    "field_account": "微信名",
    "field_remark": "查收益备注",      # 备注字段（旧名「备注」，读取时自动回退）
    "field_qrcode": "二维码",
    "field_douyin": "抖音账号ID",
    "field_revenue": "收益（元）",
    "field_episode": "剧名",
}

CONFIG_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                           "config.json")


def _load_config() -> dict:
    if not os.path.exists(CONFIG_FILE):
        return {}
    try:
        with open(CONFIG_FILE, "r", encoding="utf-8") as fh:
            d = json.load(fh)
        return d if isinstance(d, dict) else {}
    except Exception:
        return {}


_CFG = _load_config()
BASE_TOKEN = _CFG.get("base_token") or BASE_TOKEN_DEFAULT
TABLE_ID = _CFG.get("table_id") or TABLE_ID_DEFAULT

F_ACCOUNT = _CFG.get("field_account") or FIELD_DEFAULTS["field_account"]
F_REMARK = _CFG.get("field_remark") or FIELD_DEFAULTS["field_remark"]
F_REMARK_CANDIDATES = [F_REMARK, "查收益备注", "备注"]
F_QRCODE = _CFG.get("field_qrcode") or FIELD_DEFAULTS["field_qrcode"]
F_DOUYIN = _CFG.get("field_douyin") or FIELD_DEFAULTS["field_douyin"]
F_REVENUE = _CFG.get("field_revenue") or FIELD_DEFAULTS["field_revenue"]
F_EPISODE = _CFG.get("field_episode") or FIELD_DEFAULTS["field_episode"]

_DWS_CANDIDATES = [
    r"C:\Users\Administrator\.workbuddy\binaries\node\cli-connector-packages\dws.cmd",
    r"C:\Users\Administrator\.workbuddy\binaries\node\cli-connector-packages\dws",
]


class TableError(Exception):
    pass


def _dws_exe() -> str:
    for cand in _DWS_CANDIDATES:
        if os.path.exists(cand):
            return cand
    return "dws.cmd" if os.name == "nt" else "dws"


DWS = _dws_exe()


def _run(*args: str, timeout: int = 180) -> dict:
    cmd = [DWS, *args, "--format", "json"]
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True,
                              encoding="utf-8", errors="replace",
                              timeout=timeout)
    except FileNotFoundError as exc:
        raise TableError(f"找不到 dws CLI（{DWS}）：请确认已安装并已 dws auth login") from exc
    except subprocess.TimeoutExpired as exc:
        raise TableError(f"dws 超时（{timeout}s）") from exc

    out = (proc.stdout or "").strip()
    if not out:
        raise TableError(f"dws 无输出: {(proc.stderr or '')[:300]}")
    try:
        data = json.loads(out)
    except json.JSONDecodeError as exc:
        raise TableError(f"dws 输出非 JSON: {out[:300]}") from exc

    if proc.returncode != 0 or data.get("success") is False:
        err = data.get("error") or data.get("message") or (proc.stderr or "")[:300]
        raise TableError(str(err)[:400])
    return data


# ---------------- 字段解析（名称 -> fieldId，进程内缓存） ----------------
_FIELD_MAP: dict[str, str] | None = None


def _field_map() -> dict[str, str]:
    global _FIELD_MAP
    if _FIELD_MAP is not None:
        return _FIELD_MAP
    d = _run("aitable", "field", "list",
             "--base-id", BASE_TOKEN, "--table-id", TABLE_ID)
    fields = (d.get("data") or {}).get("fields") or d.get("fields") or []
    m: dict[str, str] = {}
    for f in fields:
        if isinstance(f, dict) and f.get("fieldName") and f.get("fieldId"):
            m[f["fieldName"]] = f["fieldId"]
    if not m:
        raise TableError("field list 未返回字段，检查 base/table 绑定")
    _FIELD_MAP = m
    return m


def field_id(name: str) -> str:
    """字段名 -> fieldId；不存在返回空串。"""
    return _field_map().get(name, "")


def _remark_field() -> str:
    """当前表里实际存在的备注字段（候选：查收益备注 / 备注 / 配置值）。"""
    fm = _field_map()
    for name in F_REMARK_CANDIDATES:
        if name in fm:
            return name
    return F_REMARK


def _cells(row_cells: dict, name: str) -> Any:
    return row_cells.get(field_id(name))


# ---------------- 数据结构 ----------------
@dataclass
class Row:
    """表格里的一行。

    dramas     : {剧位序号: 剧名}，如 {1: "失控的大车", 2: "两世红妆一梦休"}
    qr_by_pair : {剧位序号: 附件列表}，与 dramas 同序号一一对应
    """
    record_id: str
    account: str
    remark: str
    douyin: str
    revenue: float
    qr_tokens: list[dict]
    raw: dict = field(default_factory=dict)      # 原始 cells（fieldId 键）
    dramas: dict[int, str] = field(default_factory=dict)
    qr_by_pair: dict[int, list] = field(default_factory=dict)

    @property
    def has_qr(self) -> bool:
        """是否所有已填剧名的剧位都已有二维码（行级判断）。"""
        filled = [no for no, t in self.dramas.items() if t]
        return bool(filled) and all(self.qr_by_pair.get(no) for no in filled)


def _text(v: Any) -> str:
    if v is None:
        return ""
    if isinstance(v, str):
        return v.strip()
    if isinstance(v, (int, float)):
        return str(v)
    if isinstance(v, list):
        parts = []
        for it in v:
            if isinstance(it, dict):
                parts.append(str(it.get("text") or it.get("name")
                                 or it.get("fileName") or ""))
            else:
                parts.append(str(it))
        return "".join(parts).strip()
    return str(v).strip()


def _num(v: Any) -> float:
    try:
        return float(v or 0)
    except (TypeError, ValueError):
        return 0.0


def cell_value(row: Row, field_name: str) -> str:
    """按字段名取该行的文本值（字段不存在返回空串）。"""
    return _text(row.raw.get(field_id(field_name)) if field_id(field_name)
                 else None)


# ---------------- 剧位配对 ----------------
# 支持两代表述：剧名1/二维码1 和 剧1/码1（当前表用的是后者）
_PAT_EP = re.compile(r"^(?:剧名|剧)(\d*)$")
_PAT_QR = re.compile(r"^(?:二维码|码)(\d*)$")


def pairs() -> list[tuple[int, str, str]]:
    """探测表里的「剧名N ↔ 二维码N」配对。

    返回 [(序号, 剧名字段名, 二维码字段名), ...]，按序号升序。
    规则：后缀数字相同即配对；都无后缀也配对（旧单剧结构）。
    下载后只认成对存在的字段，孤儿字段忽略。
    """
    fm = _field_map()
    eps: dict[str, str] = {}     # 后缀 -> 字段名
    qrs: dict[str, str] = {}
    for name in fm:
        m = _PAT_EP.match(name)
        if m:
            eps.setdefault(m.group(1), name)
            continue
        m = _PAT_QR.match(name)
        if m:
            qrs.setdefault(m.group(1), name)
    out = []
    for suf in sorted(eps, key=lambda s: (s == "", int(s or 0))):
        if suf in qrs:
            out.append((int(suf) if suf else 1, eps[suf], qrs[suf]))
    return out


def row_pairs(row: Row) -> list[tuple[int, str, bool]]:
    """该行的剧位列表：[(序号, 剧名, 是否已有二维码), ...]（只含已填剧名）。"""
    return [(no, title, bool(row.qr_by_pair.get(no)))
            for no, title in sorted(row.dramas.items()) if title]


# ---------------- 读写 ----------------
def rows() -> list[Row]:
    """读全表（--all 由 CLI 自动翻页）。"""
    d = _run("aitable", "+record-query",
             "--base-id", BASE_TOKEN, "--table-id", TABLE_ID,
             "--all", "--limit", "100", "--max-records", "5000")
    records = (d.get("data") or {}).get("records") or []
    pl = pairs()                                    # [(no, 剧名, 二维码)]
    out: list[Row] = []
    for rec in records:
        cells = rec.get("cells") or {}
        qr_main = _cells(cells, F_QRCODE)
        dramas: dict[int, str] = {}
        qr_by_pair: dict[int, list] = {}
        for no, ep_field, qr_field in pl:
            dramas[no] = _text(_cells(cells, ep_field))
            q = _cells(cells, qr_field)
            qr_by_pair[no] = q if isinstance(q, list) else []
        out.append(Row(
            record_id=rec.get("recordId", ""),
            account=_text(_cells(cells, F_ACCOUNT)),
            remark=_text(_cells(cells, _remark_field())),
            douyin=_text(_cells(cells, F_DOUYIN)),
            revenue=_num(_cells(cells, F_REVENUE)),
            qr_tokens=qr_main if isinstance(qr_main, list) else [],
            raw=dict(cells),
            dramas=dramas,
            qr_by_pair=qr_by_pair,
        ))
    return out


APP_DIR = os.path.dirname(os.path.abspath(__file__))


def upload_qr(record_id: str, file_path: str, pair: int = 1,
              workdir: str | None = None) -> dict:
    """上传二维码附件到指定记录的剧位对应附件字段。

    pair : 剧位序号——「剧名1」生成的码传到「二维码1」，以此类推，
           保证码和剧名在同一列上成对。找不到对应附件字段时退回
           默认「二维码」字段（旧结构兼容）。
    mode=replace 整体替换，保证一个剧位一张码。
    """
    target = ""
    for no, _ep, qr_field in pairs():
        if no == pair:
            target = qr_field
            break
    if not target:
        target = F_QRCODE
    fid = field_id(target)
    if not fid:
        raise TableError(f"表里没有「{target}」附件字段")

    safe_name = f"qr_{record_id}_p{pair}.png"
    local = os.path.join(APP_DIR, safe_name)
    src = os.path.abspath(file_path)
    dst = os.path.abspath(local)
    if src != dst:
        shutil.copy2(src, dst)
    if not os.path.exists(dst):
        raise TableError(f"二维码文件不存在: {dst}")

    return _run("aitable", "+attachment-put",
                "--base-id", BASE_TOKEN, "--table-id", TABLE_ID,
                "--record-id", record_id, "--field-id", fid,
                "--file", dst, "--mode", "replace", "--yes",
                timeout=300)


def update_revenue(record_id: str, amount: float) -> dict:
    """更新收益金额。"""
    payload = json.dumps(
        [{"recordId": record_id,
          "cells": {field_id(F_REVENUE): round(float(amount), 2)}}],
        ensure_ascii=False)
    return _run("aitable", "+record-update",
                "--base-id", BASE_TOKEN, "--table-id", TABLE_ID,
                "--records", payload, "--yes")


def append_note(record_id: str, note: str) -> dict:
    """在备注后追加一行说明（不覆盖原内容）。"""
    cur = ""
    for r in rows():
        if r.record_id == record_id:
            cur = r.remark
            break
    new = (cur + "\n" + note).strip() if cur else note
    payload = json.dumps(
        [{"recordId": record_id,
          "cells": {field_id(_remark_field()): new}}],
        ensure_ascii=False)
    return _run("aitable", "+record-update",
                "--base-id", BASE_TOKEN, "--table-id", TABLE_ID,
                "--records", payload, "--yes")


def table_url() -> str:
    # URL 参数按创建回执原样保留（百分号编码不改写）
    return (f"https://alidocs.dingtalk.com/i/nodes/{BASE_TOKEN}"
            f"?iframeQuery=entrance%3Ddata%26sheetId%3D{TABLE_ID}")
