# -*- coding: utf-8 -*-
"""对常驻连接器（8790）做真实调用验证，重点演示对 17 号任务的操作能力。"""
import json
import urllib.request

URL = "http://127.0.0.1:8790/mcp"
_id = [0]


def rpc(method, params=None):
    _id[0] += 1
    payload = {"jsonrpc": "2.0", "id": _id[0], "method": method}
    if params is not None:
        payload["params"] = params
    req = urllib.request.Request(
        URL, data=json.dumps(payload).encode(), method="POST",
        headers={"Content-Type": "application/json",
                 "Accept": "application/json, text/event-stream"})
    with urllib.request.urlopen(req, timeout=40) as r:
        return json.loads(r.read().decode())


def call(name, **args):
    r = rpc("tools/call", {"name": name, "arguments": args})
    res = r["result"]
    txt = res["content"][0]["text"]
    return res["isError"], (json.loads(txt) if not res["isError"] else txt)


print("=" * 76)
print("对常驻连接器的真实调用验证（http://127.0.0.1:8790/mcp）")
print("=" * 76)

rpc("initialize", {"protocolVersion": "2025-06-18", "capabilities": {},
                   "clientInfo": {"name": "verify", "version": "1.0"}})

print("\n[任务 17 全貌]")
err, task = call("artex_get_task", task_id="17")
print(f"  名称: {task['task']['name']}")
print(f"  状态: {task['task']['status']}")
print(f"  创建: {task['task'].get('created_at')}")
print(f"  完成: {task['task'].get('completed_at')}")

print("\n[目标达成情况]")
for g in task.get("goals", []):
    mark = "✓" if g["state"] == "met" else "○"
    print(f"  {mark} {g['text'][:62]}")

print("\n[意图执行情况]")
intents = task.get("intents", [])
blocked = []
for it in intents:
    raw = it.get("payload", "")
    try:
        sm = json.loads(raw).get("summary", raw)
    except Exception:
        sm = str(raw)
    st = it.get("status", "")
    if st in ("blocked", "exhausted", "stopped"):
        blocked.append(it["id"])
    print(f"  #{it['id']} {st or '(无状态)':10s} {sm[:56]}")

print(f"\n  统计: 共 {len(intents)} 条意图，其中卡住的 {len(blocked)} 条")
if blocked:
    print(f"  卡住: {blocked}")

print("\n[发现清单]")
err, fnd = call("artex_list_findings", task_id="17")
items = fnd.get("findings") or fnd.get("items") or []
print(f"  共 {len(items)} 条发现")

print("\n[全局统计]")
err, stats = call("artex_stats")
if isinstance(stats, dict):
    for k, v in list(stats.items())[:6]:
        if not isinstance(v, (dict, list)):
            print(f"  {k}: {v}")

print("\n" + "=" * 76)
print("连接器工作正常 —— 可直接通过 MCP 操作 ARTEX 任务")
print("=" * 76)
