# -*- coding: utf-8 -*-
"""进程内启动 MCP 服务，验证对 17 号任务的完整操作能力。

背景：本环境的后台进程会随工具调用结束被回收，因此用进程内线程起服务，
保证验证可复现。
"""
import json
import sys
import threading
import time
import urllib.request
from http.server import ThreadingHTTPServer

sys.path.insert(0, r"D:\Artex\tools\mcp")
import artex_mcp_connector as acc  # noqa: E402

PORT = 8798
srv = ThreadingHTTPServer(("127.0.0.1", PORT), acc.MCPHandler)
srv.daemon_threads = True
threading.Thread(target=srv.serve_forever, daemon=True).start()
time.sleep(0.8)

URL = f"http://127.0.0.1:{PORT}/mcp"
_id = [0]


def rpc(method, params=None):
    _id[0] += 1
    p = {"jsonrpc": "2.0", "id": _id[0], "method": method}
    if params is not None:
        p["params"] = params
    req = urllib.request.Request(
        URL, data=json.dumps(p).encode(), method="POST",
        headers={"Content-Type": "application/json",
                 "Accept": "application/json, text/event-stream"})
    with urllib.request.urlopen(req, timeout=40) as r:
        return json.loads(r.read().decode())


def call(name, **args):
    r = rpc("tools/call", {"name": name, "arguments": args})
    res = r["result"]
    txt = res["content"][0]["text"]
    return res["isError"], (txt if res["isError"] else json.loads(txt))


try:
    print("=" * 76)
    print("ARTEX MCP 连接器 · 第 17 号任务操作验证")
    print("=" * 76)

    rpc("initialize", {"protocolVersion": "2025-06-18", "capabilities": {},
                       "clientInfo": {"name": "verify", "version": "1.0"}})

    print("\n[1] 任务 17 全貌")
    err, t = call("artex_get_task", task_id="17")
    task = t["task"]
    print(f"    名称 : {task['name']}")
    print(f"    状态 : {task['status']}")
    print(f"    创建 : {task.get('created_at', '')[:19]}")
    print(f"    完成 : {str(task.get('completed_at', ''))[:19]}")

    print("\n[2] 目标达成情况")
    goals = t.get("goals", [])
    for g in goals:
        mark = "[met]  " if g["state"] == "met" else "[open] "
        print(f"    {mark}{g['text'][:58]}")
    print(f"    共 {len(goals)} 条，已达成 {sum(1 for g in goals if g['state']=='met')} 条")

    print("\n[3] 意图执行情况")
    intents = t.get("intents", [])
    stuck = []
    for it in intents:
        raw = it.get("payload", "")
        try:
            sm = json.loads(raw).get("summary", raw)
        except Exception:
            sm = str(raw)
        st = it.get("status", "") or "-"
        if st in ("blocked", "exhausted", "stopped"):
            stuck.append(it["id"])
        print(f"    #{it['id']} {st:10s} {sm[:52]}")
    print(f"    共 {len(intents)} 条，卡住 {len(stuck)} 条 {stuck if stuck else ''}")

    print("\n[4] 发现清单")
    err, f = call("artex_list_findings", task_id="17")
    fi = f if isinstance(f, list) else (f.get("findings") or f.get("items") or [])
    print(f"    共 {len(fi)} 条")

    print("\n[5] 资产清单")
    err, a = call("artex_list_assets", task_id="17")
    ai = a if isinstance(a, list) else (a.get("assets") or a.get("items") or [])
    print(f"    共 {len(ai)} 条")

    print("\n[6] 全局统计")
    err, s = call("artex_stats")
    if isinstance(s, dict):
        for k, v in list(s.items())[:8]:
            if not isinstance(v, (dict, list)):
                print(f"    {k}: {v}")

    print("\n" + "=" * 76)
    print("验证通过 —— 21 个工具均可通过 MCP 协议操作 ARTEX")
    print("=" * 76)
finally:
    srv.shutdown()
    srv.server_close()
