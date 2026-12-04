# -*- coding: utf-8 -*-
"""表格后端门面
==============
按 config.json 的 `platform` 分发到具体实现：
  · "feishu"（默认）→ feishu_table.py（lark-cli）
  · "dingtalk"      → dingtalk_table.py（dws CLI，需 dws auth login）

上层代码（app/core/scheduler）只 import 本模块，接口与原 feishu_table 完全一致。
"""
from __future__ import annotations

import json
import os

_DIR = os.path.dirname(os.path.abspath(__file__))


def _platform() -> str:
    try:
        with open(os.path.join(_DIR, "config.json"), encoding="utf-8") as fh:
            return (json.load(fh).get("platform") or "feishu").strip().lower()
    except Exception:
        return "feishu"


PLATFORM = _platform()

if PLATFORM == "dingtalk":
    import dingtalk_table as _impl
else:
    import feishu_table as _impl

# ---- 透出公共接口（两个后端签名一致） ----
Row = _impl.Row
rows = _impl.rows
cell_value = _impl.cell_value
upload_qr = _impl.upload_qr
update_revenue = _impl.update_revenue
append_note = _impl.append_note
table_url = _impl.table_url
pairs = _impl.pairs                 # [(剧位序号, 剧名字段, 二维码字段)]
row_pairs = _impl.row_pairs         # [(剧位序号, 剧名, 是否已有码)]

BASE_TOKEN = _impl.BASE_TOKEN
TABLE_ID = _impl.TABLE_ID
F_ACCOUNT = _impl.F_ACCOUNT
F_REMARK = _impl.F_REMARK
F_QRCODE = _impl.F_QRCODE
F_DOUYIN = getattr(_impl, "F_DOUYIN", "")
F_REVENUE = _impl.F_REVENUE
F_EPISODE = getattr(_impl, "F_EPISODE", "剧名")

# 错误类型：feishu 用 LarkError，钉钉用 TableError；上层一般只捕获 Exception
LarkError = getattr(_impl, "LarkError", None) or getattr(
    _impl, "TableError", Exception)
TableError = getattr(_impl, "TableError", LarkError)

# core.py 用 os.path.dirname(ft.__file__) 定位上传副本目录
__file__ = _impl.__file__
