# -*- coding: utf-8 -*-
"""
飞书多维表格读写（通过 lark-cli，用户身份，无需自建应用）
==========================================================
封装「账号登记」表的读取与附件回填，屏蔽 lark-cli 的若干 Windows 坑：

  1. lark-cli 是 npm 的 .cmd 包装脚本，subprocess 直接调 'lark-cli' 会报
     FileNotFoundError → 必须解析到 lark-cli.cmd 绝对路径
  2. 附件上传的 --file 只接受 cwd / temp / ~/files 下的路径，
     否则报 unsafe file path → 自动复制到工作目录再传
  3. --format ndjson --output 时返回的是 manifest（无 ok 字段），
     且字段平铺在记录根层，不在 fields 对象里
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
from dataclasses import dataclass, field
from typing import Any

BASE_TOKEN_DEFAULT = "Kxaeb5IkJaz4FKsivspcgVAAnv6"
TABLE_ID_DEFAULT = "tblYfkfj9iB8BosL"

# 字段名默认值（换表后字段名不同可在 config.json 覆盖）
FIELD_DEFAULTS = {
    "field_account": "微信名",
    "field_remark": "备注",
    "field_qrcode": "二维码",
    "field_douyin": "抖音账号ID",
    "field_revenue": "收益（元）",
    "field_episode": "剧名",
}

# ---- config.json 覆盖机制（换表格/换字段名不用改代码） ----
# 在本目录建 config.json（参考 config.example.json）：
#   {
#     "base_token": "新表格的 base token",
#     "table_id": "新表的数据表 id",
#     "field_account": "微信名", ...
#   }
# 修改后重启软件生效。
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
F_QRCODE = _CFG.get("field_qrcode") or FIELD_DEFAULTS["field_qrcode"]
F_DOUYIN = _CFG.get("field_douyin") or FIELD_DEFAULTS["field_douyin"]
F_REVENUE = _CFG.get("field_revenue") or FIELD_DEFAULTS["field_revenue"]
F_EPISODE = _CFG.get("field_episode") or FIELD_DEFAULTS["field_episode"]

_LARK_CANDIDATES = [
    r"C:\Users\Administrator\.workbuddy\binaries\node\cli-connector-packages\lark-cli.cmd",
    r"C:\Users\Administrator\.workbuddy\binaries\node\cli-connector-packages\lark-cli",
]


class LarkError(Exception):
    pass


def _lark_exe() -> str:
    for cand in _LARK_CANDIDATES:
        if os.path.exists(cand):
            return cand
    return "lark-cli.cmd" if os.name == "nt" else "lark-cli"


LARK = _lark_exe()


def _run(*args: str, timeout: int = 120, cwd: str | None = None) -> dict:
    cmd = [LARK, *args, "--as", "user"]
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True,
                              encoding="utf-8", errors="replace",
                              timeout=timeout, cwd=cwd)
    except FileNotFoundError as exc:
        raise LarkError(f"找不到 lark-cli（{LARK}）：请确认飞书连接器已安装") from exc
    except subprocess.TimeoutExpired as exc:
        raise LarkError(f"lark-cli 超时（{timeout}s）") from exc

    out = (proc.stdout or "").strip()
    if not out:
        raise LarkError(f"lark-cli 无输出: {(proc.stderr or '')[:300]}")
    try:
        data = json.loads(out)
    except json.JSONDecodeError as exc:
        raise LarkError(f"lark-cli 输出非 JSON: {out[:300]}") from exc

    if "ok" in data:
        if not data["ok"]:
            err = data.get("error") or {}
            raise LarkError(err.get("message") or str(err))
        return data
    if data.get("record_file") or data.get("manifest_file"):
        return data
    if data.get("error"):
        raise LarkError(str(data["error"]))
    return data


@dataclass
class Row:
    """表格里的一行。

    飞书结构是单剧位（剧名/二维码各一个字段）， dramas/qr_by_pair
    固定只有序号 1，与钉钉多剧位接口保持同构。
    """
    record_id: str
    account: str
    remark: str
    douyin: str
    revenue: float
    qr_tokens: list[dict]
    raw: dict = field(default_factory=dict)      # 原始字段（平铺）
    dramas: dict[int, str] = field(default_factory=dict)
    qr_by_pair: dict[int, list] = field(default_factory=dict)

    @property
    def has_qr(self) -> bool:
        filled = [no for no, t in self.dramas.items() if t]
        if not filled:
            return any(x.get("file_token") for x in self.qr_tokens)
        return all(self.qr_by_pair.get(no) for no in filled)


def pairs() -> list[tuple[int, str, str]]:
    """飞书是单剧位结构：[(1, 剧名, 二维码)]。"""
    return [(1, F_EPISODE, F_QRCODE)]


def row_pairs(row: Row) -> list[tuple[int, str, bool]]:
    """该行的剧位列表：[(序号, 剧名, 是否已有二维码), ...]（只含已填剧名）。"""
    return [(no, title, bool(row.qr_by_pair.get(no)))
            for no, title in sorted(row.dramas.items()) if title]


def cell_value(row: Row, field_name: str) -> str:
    """按字段名取该行的文本值（字段不存在返回空串）。"""
    return _text(row.raw.get(field_name))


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
                parts.append(str(it.get("text") or it.get("name") or ""))
            else:
                parts.append(str(it))
        return "".join(parts).strip()
    return str(v).strip()


def _num(v: Any) -> float:
    try:
        return float(v or 0)
    except (TypeError, ValueError):
        return 0.0


def fields() -> list[dict]:
    d = _run("base", "+field-list", "--base-token", BASE_TOKEN,
             "--table-id", TABLE_ID)
    return d["data"]["fields"]


def qr_field_id() -> str:
    for f in fields():
        if f["name"] == F_QRCODE:
            if f["type"] != "attachment":
                raise LarkError(
                    f"字段「{F_QRCODE}」类型是 {f['type']}，不是 attachment，无法上传")
            return f["id"]
    raise LarkError(f"表里没有「{F_QRCODE}」字段")


def rows() -> list[Row]:
    """读全表。"""
    out: list[Row] = []
    with tempfile.TemporaryDirectory() as tmp:
        nd = os.path.join(tmp, "rows.ndjson")
        manifest = _run("base", "+record-list", "--base-token", BASE_TOKEN,
                        "--table-id", TABLE_ID, "--limit", "500",
                        "--format", "ndjson", "--output", nd)
        real = manifest.get("record_file") or nd
        if not os.path.exists(real):
            raise LarkError(f"记录文件不存在: {real}")
        with open(real, "r", encoding="utf-8") as fh:
            for line in fh:
                if not line.strip():
                    continue
                r = json.loads(line)
                # 字段平铺在根层
                f = r.get("fields") if isinstance(r.get("fields"), dict) else r
                qr = f.get(F_QRCODE)
                out.append(Row(
                    record_id=r.get("record_id", ""),
                    account=_text(f.get(F_ACCOUNT)),
                    remark=_text(f.get(F_REMARK)),
                    douyin=_text(f.get(F_DOUYIN)),
                    revenue=_num(f.get(F_REVENUE)),
                    qr_tokens=qr if isinstance(qr, list) else [],
                    raw=dict(f),
                    dramas={1: _text(f.get(F_EPISODE))},
                    qr_by_pair={1: qr if isinstance(qr, list) else []},
                ))
    return out


APP_DIR = os.path.dirname(os.path.abspath(__file__))


def upload_qr(record_id: str, file_path: str, pair: int = 1,
              workdir: str | None = None) -> dict:
    """上传二维码附件到指定记录的「二维码」字段（pair 参数仅为接口同构）。

    lark-cli 有两道限制，必须同时满足：
      1. --file 的路径必须落在「进程 cwd / temp / ~/files」之内，
         否则报 `unsafe file path`
      2. 路径必须真实存在——之前把文件复制到 qrcodes/ 子目录，
         却用 `./qr_x.png` 引用（相对 cwd = app 目录），所以找不到文件

    因此这里：复制到 APP_DIR（也是 cwd），用 ASCII 安全文件名，
    再以 `./name` 相对路径传参。
    """
    fid = qr_field_id()

    # 用 record_id+剧位 命名，彻底避开中文文件名在 subprocess/CLI 间的编码问题
    safe_name = f"qr_{record_id}_p{pair}.png"
    local = os.path.join(APP_DIR, safe_name)

    src = os.path.abspath(file_path)
    dst = os.path.abspath(local)
    if src != dst:
        shutil.copy2(src, dst)
    if not os.path.exists(dst):
        raise LarkError(f"二维码文件不存在: {dst}")

    return _run("base", "+record-upload-attachment",
                "--base-token", BASE_TOKEN, "--table-id", TABLE_ID,
                "--record-id", record_id, "--field-id", fid,
                "--file", f"./{safe_name}",
                cwd=APP_DIR)


def update_revenue(record_id: str, amount: float) -> dict:
    """更新收益金额（数字字段）。"""
    payload = json.dumps(
        {"update_records": {record_id: {F_REVENUE: round(float(amount), 2)}}},
        ensure_ascii=False)
    return _run("base", "+record-batch-update",
                "--base-token", BASE_TOKEN, "--table-id", TABLE_ID,
                "--json", payload)


def append_note(record_id: str, note: str) -> dict:
    """在备注后追加一行说明（不覆盖原内容）。"""
    cur = ""
    for r in rows():
        if r.record_id == record_id:
            cur = r.remark
            break
    new = (cur + "\n" + note).strip() if cur else note
    payload = json.dumps(
        {"update_records": {record_id: {F_REMARK: new}}}, ensure_ascii=False)
    return _run("base", "+record-batch-update",
                "--base-token", BASE_TOKEN, "--table-id", TABLE_ID,
                "--json", payload)


def table_url() -> str:
    return (f"https://kvupxybobn8.feishu.cn/base/{BASE_TOKEN}"
            f"?table={TABLE_ID}")
