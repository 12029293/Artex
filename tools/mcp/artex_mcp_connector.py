# -*- coding: utf-8 -*-
"""
ARTEX MCP Connector
===================
把本地 ARTEX（http://127.0.0.1:8787）暴露为 MCP 服务器（Streamable HTTP），
让任意 MCP 客户端（Claude / Cursor / WorkBuddy / ARTEX 自身）直接操作 ARTEX 的任务、
目标、意图、发现、资产与工作区文件。

传输：MCP Streamable HTTP（2025-06-18），JSON-RPC over HTTP POST。
      - POST /mcp    JSON-RPC 请求
      - GET  /mcp    SSE 下行（本实现按需回退为单次响应）
      - GET  /health 健康检查

鉴权：自动读取 ARTEX 的 jwt.key 本地签发 HS256 令牌，无需人工登录。

启动：
    python artex_mcp_connector.py --port 8790

在 MCP 客户端里配置：
    {"mcpServers": {"artex": {"url": "http://127.0.0.1:8790/mcp"}}}

依赖：仅标准库（requests 可选，没有则用 urllib 回退）
"""
from __future__ import annotations

import argparse
import base64
import hashlib
import hmac
import json
import os
import sys
import threading
import time
import traceback
import urllib.error
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

PROTOCOL_VERSION = "2025-06-18"
SERVER_NAME = "artex-mcp"
SERVER_VERSION = "1.0.0"

ARTEX_BASE = os.environ.get("ARTEX_BASE", "http://127.0.0.1:8787")
ARTEX_HOME = os.environ.get("ARTEX_HOME", "D:/Artex")
JWT_KEY_PATH = os.path.join(ARTEX_HOME, "jwt.key")

_TOKEN_LOCK = threading.Lock()
_TOKEN: dict[str, Any] = {"value": None, "exp": 0}


# ============================ ARTEX 客户端 ============================

def _b64url(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).rstrip(b"=").decode()


def artex_token(force: bool = False) -> str:
    """本地签发 ARTEX JWT（HS256, sub=ARTEX），复用同一个直到快过期。"""
    with _TOKEN_LOCK:
        if not force and _TOKEN["value"] and _TOKEN["exp"] > time.time() + 60:
            return _TOKEN["value"]
        try:
            with open(JWT_KEY_PATH, "rb") as fh:
                key = fh.read().strip()
        except OSError as exc:
            raise RuntimeError(f"读不到 ARTEX 的 jwt.key（{JWT_KEY_PATH}）：{exc}") from exc
        now = int(time.time())
        header = _b64url(json.dumps({"alg": "HS256", "typ": "JWT"},
                                    separators=(",", ":")).encode())
        payload = _b64url(json.dumps({"sub": "ARTEX", "exp": now + 86400, "iat": now},
                                     separators=(",", ":")).encode())
        signing_input = f"{header}.{payload}".encode()
        sig = _b64url(hmac.new(key, signing_input, hashlib.sha256).digest())
        _TOKEN["value"] = f"{header}.{payload}.{sig}"
        _TOKEN["exp"] = now + 86400
        return _TOKEN["value"]


class ArtexError(Exception):
    """带 HTTP 状态码与 ARTEX 原始消息的调用错误。"""

    def __init__(self, status: int, message: str, body: Any = None):
        super().__init__(message)
        self.status = status
        self.body = body


def artex(method: str, path: str, *, query: dict | None = None,
          body: Any = None, timeout: float = 30.0, retry_auth: bool = True) -> Any:
    """调用 ARTEX REST API，返回解析后的 JSON。"""
    url = ARTEX_BASE.rstrip("/") + path
    if query:
        clean = {k: v for k, v in query.items() if v is not None and v != ""}
        if clean:
            url += "?" + urllib.parse.urlencode(clean, doseq=True)

    data = None
    headers = {"Authorization": "Bearer " + artex_token()}
    if body is not None:
        data = json.dumps(body, ensure_ascii=False).encode("utf-8")
        headers["Content-Type"] = "application/json; charset=utf-8"

    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8", "replace")
            return json.loads(raw) if raw.strip() else {}
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode("utf-8", "replace")
        if exc.code == 401 and retry_auth:
            artex_token(force=True)
            return artex(method, path, query=query, body=body, timeout=timeout,
                         retry_auth=False)
        try:
            parsed = json.loads(raw) if raw.strip() else {}
        except Exception:
            parsed = {"raw": raw[:400]}
        msg = parsed.get("error") or parsed.get("message") or raw[:200]
        raise ArtexError(exc.code, f"ARTEX {method} {path} -> HTTP {exc.code}: {msg}",
                         parsed) from exc
    except urllib.error.URLError as exc:
        raise ArtexError(0, f"连不上 ARTEX（{ARTEX_BASE}）：{exc.reason}。"
                            f"确认服务已启动、ARTEX_BASE 配置正确。") from exc


# ============================ 工具实现 ============================

def t_list_tasks(args: dict) -> Any:
    data = artex("GET", "/api/tasks")
    tasks = data.get("tasks", []) if isinstance(data, dict) else data
    status = args.get("status")
    if status:
        tasks = [t for t in tasks if t.get("status") == status]
    return {"active": data.get("active") if isinstance(data, dict) else None,
            "count": len(tasks), "tasks": tasks}


def t_get_task(args: dict) -> Any:
    tid = str(args["task_id"])
    task = artex("GET", f"/api/tasks/{tid}")
    out = {"task": task}
    # 附带目标与意图，单次调用就能看清任务全貌
    if args.get("include_goals", True):
        try:
            out["goals"] = artex("GET", f"/api/tasks/{tid}/goals").get("goals", [])
        except ArtexError as exc:
            out["goals_error"] = str(exc)
    if args.get("include_intents", True):
        try:
            out["intents"] = artex("GET", "/api/exploration/intents",
                                   query={"task_id": tid})
        except ArtexError as exc:
            out["intents_error"] = str(exc)
    return out


def t_create_task(args: dict) -> Any:
    body = {
        "name": args.get("name") or "未命名任务",
        "goal": args["goal"],
        "description": args.get("description") or args["goal"],
    }
    if args.get("category_id") is not None:
        body["category_id"] = args["category_id"]
    return artex("POST", "/api/tasks", body=body)


def t_control_task(args: dict) -> Any:
    """action: start | pause | resume | stop | cancel"""
    return artex("POST", f"/api/tasks/{args['task_id']}/control",
                 body={"action": args["action"]})


def t_list_intents(args: dict) -> Any:
    return artex("GET", "/api/exploration/intents",
                 query={"task_id": str(args["task_id"])})


def t_rerun_intent(args: dict) -> Any:
    return artex("POST",
                 f"/api/tasks/{args['task_id']}/intents/{args['intent_id']}/rerun",
                 body={})


def t_rerun_blocked(args: dict) -> Any:
    return artex("POST", f"/api/tasks/{args['task_id']}/intents/rerun-blocked",
                 body={})


def t_send_message(args: dict) -> Any:
    return artex("POST",
                 f"/api/tasks/{args['task_id']}/intents/{args['intent_id']}/messages",
                 body={"message": args["message"]})


def t_list_goals(args: dict) -> Any:
    return artex("GET", f"/api/tasks/{args['task_id']}/goals")


def t_add_goal(args: dict) -> Any:
    return artex("POST", f"/api/tasks/{args['task_id']}/goals",
                 body={"text": args["text"]})


def t_update_goal(args: dict) -> Any:
    body: dict[str, Any] = {}
    if args.get("text") is not None:
        body["text"] = args["text"]
    if args.get("state") is not None:
        body["state"] = args["state"]
    return artex("PATCH", f"/api/tasks/{args['task_id']}/goals/{args['goal_id']}",
                 body=body)


def t_delete_goal(args: dict) -> Any:
    return artex("DELETE", f"/api/tasks/{args['task_id']}/goals/{args['goal_id']}")


def t_list_findings(args: dict) -> Any:
    return artex("GET", "/api/exploration/findings",
                 query={"task_id": args.get("task_id"),
                        "severity": args.get("severity")})


def t_get_finding(args: dict) -> Any:
    return artex("GET", f"/api/exploration/findings/{args['finding_id']}")


def t_list_assets(args: dict) -> Any:
    return artex("GET", "/api/assets",
                 query={"task_id": args.get("task_id"),
                        "type": args.get("type")})


def t_ws_list(args: dict) -> Any:
    return artex("GET", "/api/workspace/list", query={"path": args.get("path", "")})


def t_ws_read(args: dict) -> Any:
    return artex("GET", "/api/workspace/read", query={"path": args["path"]})


def t_ws_write(args: dict) -> Any:
    return artex("POST", "/api/workspace/write",
                 body={"path": args["path"], "content": args["content"]})


def t_logs(args: dict) -> Any:
    return artex("GET", "/api/logs", query={"task_id": args.get("task_id"),
                                            "limit": args.get("limit", 100)})


def t_stats(args: dict) -> Any:
    return artex("GET", "/api/stats")


def t_health(args: dict) -> Any:
    try:
        h = artex("GET", "/api/health", timeout=5)
        return {"artex": h, "base": ARTEX_BASE, "ok": True}
    except ArtexError as exc:
        return {"ok": False, "base": ARTEX_BASE, "error": str(exc)}


# ============================ 工具注册表 ============================

def _p(**kw):
    """构造 JSON Schema properties。"""
    return kw


TOOLS: list[dict] = [
    {
        "name": "artex_health",
        "description": "检查 ARTEX 服务是否可达（含版本信息）。任何操作失败时先调这个。",
        "inputSchema": {"type": "object", "properties": {}},
        "fn": t_health,
    },
    {
        "name": "artex_list_tasks",
        "description": "列出 ARTEX 全部任务（含状态、目标、进度）。可按 status 过滤："
                       "created/running/blocked/done/failed/paused。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "status": {"type": "string",
                           "description": "按状态过滤，如 running、done"},
            },
        },
        "fn": t_list_tasks,
    },
    {
        "name": "artex_get_task",
        "description": "获取单个任务详情，默认一并返回该任务的目标清单与意图清单——"
                       "想了解任务进展、卡在哪一步时用这个。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "task_id": {"type": "string", "description": "任务 ID，如 17"},
                "include_goals": {"type": "boolean", "default": True},
                "include_intents": {"type": "boolean", "default": True},
            },
            "required": ["task_id"],
        },
        "fn": t_get_task,
    },
    {
        "name": "artex_create_task",
        "description": "新建一个 ARTEX 任务。goal 是任务的最终目标描述（越具体越好）。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "goal": {"type": "string", "description": "任务目标"},
                "name": {"type": "string", "description": "任务名（简短）"},
                "description": {"type": "string", "description": "补充描述，默认同 goal"},
                "category_id": {"type": "integer", "description": "任务分类 ID，可选"},
            },
            "required": ["goal"],
        },
        "fn": t_create_task,
    },
    {
        "name": "artex_control_task",
        "description": "控制任务执行流：start 开始、pause 暂停、resume 恢复、"
                       "stop 停止、cancel 取消。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "task_id": {"type": "string"},
                "action": {"type": "string",
                           "enum": ["start", "pause", "resume", "stop", "cancel"]},
            },
            "required": ["task_id", "action"],
        },
        "fn": t_control_task,
    },
    {
        "name": "artex_list_intents",
        "description": "列出某任务下的全部意图（intent）及其状态。意图是任务的执行单元，"
                       "查 blocked/exhausted 的意图就知道卡点在哪。",
        "inputSchema": {
            "type": "object",
            "properties": {"task_id": {"type": "string"}},
            "required": ["task_id"],
        },
        "fn": t_list_intents,
    },
    {
        "name": "artex_rerun_intent",
        "description": "重跑单条卡住的意图（blocked/exhausted/stopped 状态）。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "task_id": {"type": "string"},
                "intent_id": {"type": "string"},
            },
            "required": ["task_id", "intent_id"],
        },
        "fn": t_rerun_intent,
    },
    {
        "name": "artex_rerun_blocked",
        "description": "批量重跑某任务下所有 blocked 的意图。",
        "inputSchema": {
            "type": "object",
            "properties": {"task_id": {"type": "string"}},
            "required": ["task_id"],
        },
        "fn": t_rerun_blocked,
    },
    {
        "name": "artex_send_message",
        "description": "给正在执行的意图发一条人工指令（人在环路），用于纠偏或补充信息。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "task_id": {"type": "string"},
                "intent_id": {"type": "string"},
                "message": {"type": "string", "description": "要发送的指令内容"},
            },
            "required": ["task_id", "intent_id", "message"],
        },
        "fn": t_send_message,
    },
    {
        "name": "artex_list_goals",
        "description": "列出任务的目标（goal）及其达成状态。",
        "inputSchema": {
            "type": "object",
            "properties": {"task_id": {"type": "string"}},
            "required": ["task_id"],
        },
        "fn": t_list_goals,
    },
    {
        "name": "artex_add_goal",
        "description": "给任务新增一个目标（可用于复活已完成的任务）。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "task_id": {"type": "string"},
                "text": {"type": "string", "description": "目标描述"},
            },
            "required": ["task_id", "text"],
        },
        "fn": t_add_goal,
    },
    {
        "name": "artex_update_goal",
        "description": "修改目标的文本或状态（state: met / unmet 等）。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "task_id": {"type": "string"},
                "goal_id": {"type": "string"},
                "text": {"type": "string"},
                "state": {"type": "string"},
            },
            "required": ["task_id", "goal_id"],
        },
        "fn": t_update_goal,
    },
    {
        "name": "artex_delete_goal",
        "description": "硬删除一个目标（不复活任务）。危险操作。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "task_id": {"type": "string"},
                "goal_id": {"type": "string"},
            },
            "required": ["task_id", "goal_id"],
        },
        "fn": t_delete_goal,
    },
    {
        "name": "artex_list_findings",
        "description": "列出渗透发现（漏洞），可按任务和严重级别过滤。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "task_id": {"type": "string"},
                "severity": {"type": "string",
                             "description": "critical/high/medium/low/info"},
            },
        },
        "fn": t_list_findings,
    },
    {
        "name": "artex_get_finding",
        "description": "获取单个发现的完整详情（含请求响应、复现步骤）。",
        "inputSchema": {
            "type": "object",
            "properties": {"finding_id": {"type": "string"}},
            "required": ["finding_id"],
        },
        "fn": t_get_finding,
    },
    {
        "name": "artex_list_assets",
        "description": "列出资产（域名/IP/端口/站点/端点），可按任务或类型过滤。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "task_id": {"type": "string"},
                "type": {"type": "string",
                         "description": "domain/ip/port/site/endpoint"},
            },
        },
        "fn": t_list_assets,
    },
    {
        "name": "artex_ws_list",
        "description": "列出 ARTEX 工作区目录内容。path 省略则列根目录。",
        "inputSchema": {
            "type": "object",
            "properties": {"path": {"type": "string"}},
        },
        "fn": t_ws_list,
    },
    {
        "name": "artex_ws_read",
        "description": "读取 ARTEX 工作区里的文件内容。",
        "inputSchema": {
            "type": "object",
            "properties": {"path": {"type": "string", "description": "相对工作区根路径"}},
            "required": ["path"],
        },
        "fn": t_ws_read,
    },
    {
        "name": "artex_ws_write",
        "description": "写入（覆盖）ARTEX 工作区里的文件。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "path": {"type": "string"},
                "content": {"type": "string"},
            },
            "required": ["path", "content"],
        },
        "fn": t_ws_write,
    },
    {
        "name": "artex_logs",
        "description": "查看 ARTEX 服务端日志。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "task_id": {"type": "string"},
                "limit": {"type": "integer", "default": 100},
            },
        },
        "fn": t_logs,
    },
    {
        "name": "artex_stats",
        "description": "ARTEX 全局统计（任务数、发现数、Token 消耗等）。",
        "inputSchema": {"type": "object", "properties": {}},
        "fn": t_stats,
    },
]

TOOL_MAP = {t["name"]: t for t in TOOLS}


def tool_descriptors() -> list[dict]:
    return [{k: v for k, v in t.items() if k != "fn"} for t in TOOLS]


# ============================ MCP / JSON-RPC ============================

def rpc_result(rid: Any, result: Any) -> dict:
    return {"jsonrpc": "2.0", "id": rid, "result": result}


def rpc_error(rid: Any, code: int, message: str, data: Any = None) -> dict:
    err: dict[str, Any] = {"code": code, "message": message}
    if data is not None:
        err["data"] = data
    return {"jsonrpc": "2.0", "id": rid, "error": err}


def handle_rpc(req: dict) -> dict | None:
    """处理单条 JSON-RPC 请求。通知类返回 None（不回包）。"""
    method = req.get("method")
    rid = req.get("id")
    params = req.get("params") or {}

    # 通知（无 id）不需要响应
    is_notification = "id" not in req

    if method == "initialize":
        return rpc_result(rid, {
            "protocolVersion": PROTOCOL_VERSION,
            "capabilities": {"tools": {"listChanged": False}},
            "serverInfo": {"name": SERVER_NAME, "version": SERVER_VERSION},
            "instructions": (
                "ARTEX 渗透测试平台的 MCP 连接器。用 artex_list_tasks 看有哪些任务，"
                "artex_get_task 拿到某个任务的目标与意图全貌，"
                "artex_list_intents 定位卡点，artex_rerun_intent 重跑。"
                "所有操作直接作用于本地 ARTEX 实例。"
            ),
        })

    if method in ("notifications/initialized", "initialized"):
        return None

    if method == "ping":
        return rpc_result(rid, {})

    if method == "tools/list":
        return rpc_result(rid, {"tools": tool_descriptors()})

    if method == "tools/call":
        name = params.get("name")
        arguments = params.get("arguments") or {}
        tool = TOOL_MAP.get(name)
        if not tool:
            return rpc_error(rid, -32602, f"未知工具: {name}",
                             {"available": list(TOOL_MAP)})
        try:
            payload = tool["fn"](arguments)
            text = json.dumps(payload, ensure_ascii=False, indent=2)
            return rpc_result(rid, {
                "content": [{"type": "text", "text": text}],
                "isError": False,
            })
        except ArtexError as exc:
            return rpc_result(rid, {
                "content": [{"type": "text",
                             "text": f"{exc}\n\n原始响应: "
                                     f"{json.dumps(exc.body, ensure_ascii=False)[:1500]}"}],
                "isError": True,
            })
        except KeyError as exc:
            return rpc_result(rid, {
                "content": [{"type": "text", "text": f"缺少必填参数: {exc}"}],
                "isError": True,
            })
        except Exception as exc:
            return rpc_result(rid, {
                "content": [{"type": "text",
                             "text": f"工具执行异常: {exc}\n{traceback.format_exc()[:1200]}"}],
                "isError": True,
            })

    if method in ("resources/list", "prompts/list"):
        key = "resources" if method.startswith("resources") else "prompts"
        return rpc_result(rid, {key: []})

    if is_notification:
        return None

    return rpc_error(rid, -32601, f"不支持的 method: {method}")


# ============================ stdio 传输 ============================

def run_stdio() -> int:
    """MCP stdio 传输：从 stdin 读 JSON-RPC，向 stdout 写响应。

    这是 MCP 客户端用 command/args 拉起本地进程时的默认方式（与 HTTP 不同，
    不监听端口）。关键约束：
      - stdout 只能有协议报文，任何日志都必须走 stderr，否则客户端解析失败
      - 报文按行分隔（MCP 规范），同时兼容 Content-Length 分帧的旧式客户端
    """
    out = sys.stdout.buffer
    inp = sys.stdin.buffer

    def emit(obj: Any) -> None:
        try:
            out.write(json.dumps(obj, ensure_ascii=False).encode("utf-8") + b"\n")
            out.flush()
        except (BrokenPipeError, OSError):
            raise SystemExit(0)

    def log(msg: str) -> None:
        # 绝不能写 stdout —— 会污染 JSON-RPC 流
        print(f"[artex-mcp] {msg}", file=sys.stderr, flush=True)

    def read_message() -> dict | None:
        """读一条报文。返回 None 表示 stdin 关闭。"""
        line = inp.readline()
        if not line:
            return None
        stripped = line.strip()
        if not stripped:
            return read_message()          # 空行跳过

        # Content-Length 分帧：读头部直到空行，再按长度读正文
        if stripped.lower().startswith(b"content-length:"):
            length = 0
            header = stripped
            while True:
                if header.lower().startswith(b"content-length:"):
                    try:
                        length = int(header.split(b":", 1)[1].strip())
                    except ValueError:
                        length = 0
                nxt = inp.readline()
                if not nxt or not nxt.strip():
                    break
                header = nxt.strip()
            if length <= 0:
                return read_message()
            raw = inp.read(length)
            if not raw:
                return None
            try:
                return json.loads(raw.decode("utf-8"))
            except Exception as exc:
                log(f"Content-Length 正文解析失败: {exc}")
                return read_message()

        # 默认：整行就是一条 JSON
        try:
            return json.loads(stripped.decode("utf-8"))
        except Exception as exc:
            log(f"JSON 解析失败: {exc} | 原始: {stripped[:200]!r}")
            emit(rpc_error(None, -32700, f"JSON 解析失败: {exc}"))
            return read_message()

    log(f"v{SERVER_VERSION} stdio 已就绪 | 上游 {ARTEX_BASE} | 工具 {len(TOOLS)}")
    try:
        # 预热令牌：早失败早暴露，避免客户端 initialize 超时后难排查
        artex_token()
        log("ARTEX JWT 签发成功")
    except Exception as exc:
        log(f"警告：{exc}（initialize 仍会响应，工具调用时会返回具体错误）")

    while True:
        try:
            msg = read_message()
        except (KeyboardInterrupt, SystemExit):
            break
        if msg is None:
            break                       # 客户端关闭 stdin，正常退出

        if isinstance(msg, list):
            responses = [r for r in (handle_rpc(m) for m in msg) if r is not None]
            if responses:
                emit(responses)
            continue

        if not isinstance(msg, dict):
            emit(rpc_error(None, -32600, "无效的 JSON-RPC 请求"))
            continue

        try:
            resp = handle_rpc(msg)
        except Exception as exc:
            log(f"handle_rpc 异常: {exc}\n{traceback.format_exc()[:800]}")
            resp = rpc_error(msg.get("id"), -32603, f"内部错误: {exc}")

        if resp is not None:
            emit(resp)

    log("stdin 已关闭，退出")
    return 0


# ============================ HTTP 传输 ============================

class MCPHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = f"{SERVER_NAME}/{SERVER_VERSION}"

    def log_message(self, fmt, *args):
        # 只记错误，正常请求静默（避免刷屏）
        pass

    def _cors(self):
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Headers",
                         "Content-Type, Authorization, Mcp-Session-Id, "
                         "MCP-Protocol-Version")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, DELETE, OPTIONS")
        self.send_header("Access-Control-Expose-Headers", "Mcp-Session-Id")

    def _json(self, code: int, obj: Any, session: str | None = None):
        raw = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        if session:
            self.send_header("Mcp-Session-Id", session)
        self._cors()
        self.end_headers()
        self.wfile.write(raw)

    def do_OPTIONS(self):
        self.send_response(204)
        self._cors()
        self.send_header("Content-Length", "0")
        self.end_headers()

    def do_GET(self):
        path = urllib.parse.urlparse(self.path).path
        if path in ("/health", "/healthz"):
            self._json(200, {
                "ok": True, "server": SERVER_NAME, "version": SERVER_VERSION,
                "protocol": PROTOCOL_VERSION, "artex_base": ARTEX_BASE,
                "tools": len(TOOLS),
            })
            return
        if path in ("/mcp", "/"):
            # 本连接器不主动推送 SSE 流；按 MCP 规范，GET 可返回 405 让客户端走 POST
            self._json(405, {"error": "use POST /mcp for JSON-RPC (streamable http)"})
            return
        self._json(404, {"error": "not found", "path": path})

    def do_DELETE(self):
        self.send_response(204)
        self._cors()
        self.send_header("Content-Length", "0")
        self.end_headers()

    def do_POST(self):
        path = urllib.parse.urlparse(self.path).path
        if path not in ("/mcp", "/"):
            self._json(404, {"error": "not found", "path": path})
            return

        try:
            length = int(self.headers.get("Content-Length") or 0)
            raw = self.rfile.read(length) if length else b""
            payload = json.loads(raw.decode("utf-8")) if raw else None
        except Exception as exc:
            self._json(400, rpc_error(None, -32700, f"JSON 解析失败: {exc}"))
            return

        # 支持批量请求
        if isinstance(payload, list):
            responses = [r for r in (handle_rpc(item) for item in payload)
                         if r is not None]
            self._json(200, responses if responses else [], session="artex-local")
            return

        if not isinstance(payload, dict):
            self._json(400, rpc_error(None, -32600, "无效的 JSON-RPC 请求"))
            return

        try:
            resp = handle_rpc(payload)
        except Exception as exc:
            self._json(500, rpc_error(payload.get("id"), -32603,
                                      f"内部错误: {exc}",
                                      traceback.format_exc()[:800]))
            return

        if resp is None:
            # 通知：按规范回 202 无内容
            self.send_response(202)
            self.send_header("Content-Length", "0")
            self._cors()
            self.end_headers()
            return

        self._json(200, resp, session="artex-local")


# ============================ 自检 ============================

def selfcheck() -> int:
    print(f"ARTEX MCP Connector v{SERVER_VERSION}")
    print(f"  ARTEX base : {ARTEX_BASE}")
    print(f"  jwt.key    : {JWT_KEY_PATH}")
    print(f"  工具数     : {len(TOOLS)}")

    print("\n[1] 读取 jwt.key ...")
    try:
        artex_token()
        print("    OK，本地 JWT 签发成功")
    except Exception as exc:
        print(f"    FAIL: {exc}")
        return 1

    print("[2] 探测 ARTEX ...")
    try:
        h = artex("GET", "/api/health", timeout=5)
        print(f"    OK: {h}")
    except ArtexError as exc:
        print(f"    FAIL: {exc}")
        return 1

    print("[3] 调用 artex_list_tasks ...")
    try:
        r = t_list_tasks({})
        print(f"    OK，共 {r['count']} 个任务，active={r.get('active')}")
        for t in r["tasks"][:5]:
            print(f"      #{t['id']:<4} [{t['status']:<8}] {t['name']}")
    except Exception as exc:
        print(f"    FAIL: {exc}")
        return 1

    print("[4] 调用 artex_get_task(17) ...")
    try:
        r = t_get_task({"task_id": "17"})
        task = r["task"]
        print(f"    OK: {task.get('name')} status={task.get('status')}")
        print(f"        目标 {len(r.get('goals', []))} 条，"
              f"意图 {len(r.get('intents', []))} 条")
    except Exception as exc:
        print(f"    FAIL: {exc}")
        return 1

    print("\n全部通过。启动服务：  python artex_mcp_connector.py --port 8790")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description="ARTEX MCP 连接器")
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=8790)
    ap.add_argument("--stdio", action="store_true",
                    help="用 stdio 传输（MCP 客户端以 command/args 拉起时用这个）")
    ap.add_argument("--selfcheck", action="store_true", help="只跑自检，不起服务")
    args = ap.parse_args()

    if args.selfcheck:
        return selfcheck()

    if args.stdio:
        return run_stdio()

    srv = ThreadingHTTPServer((args.host, args.port), MCPHandler)
    srv.daemon_threads = True
    print(f"{SERVER_NAME} v{SERVER_VERSION} 已启动")
    print(f"  MCP 端点 : http://{args.host}:{args.port}/mcp")
    print(f"  健康检查 : http://{args.host}:{args.port}/health")
    print(f"  上游 ARTEX: {ARTEX_BASE}")
    print(f"  工具数    : {len(TOOLS)}")
    print("\nMCP 客户端配置（HTTP 方式）：")
    print(json.dumps({"mcpServers": {"artex": {
        "url": f"http://{args.host}:{args.port}/mcp"}}}, ensure_ascii=False, indent=2))
    print("\n若客户端只支持 command/args，改用 stdio 方式：")
    print(json.dumps({"mcpServers": {"artex": {
        "command": "python",
        "args": [os.path.abspath(__file__), "--stdio"]}}}, ensure_ascii=False, indent=2))
    print("\nCtrl+C 停止")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        print("\n已停止")
    finally:
        srv.server_close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
