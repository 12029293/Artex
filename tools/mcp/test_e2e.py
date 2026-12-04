# -*- coding: utf-8 -*-
"""MCP 协议端到端测试：模拟真实客户端走完 initialize -> tools/list -> tools/call。"""
import json
import os
import urllib.request

PORT = os.environ.get("MCP_PORT", "8790")
URL = f"http://127.0.0.1:{PORT}/mcp"


def rpc(payload, expect_notification=False):
    data = json.dumps(payload).encode()
    req = urllib.request.Request(URL, data=data, method="POST",
                                 headers={"Content-Type": "application/json",
                                          "Accept": "application/json, text/event-stream"})
    with urllib.request.urlopen(req, timeout=30) as r:
        if r.status == 202:
            return None
        return json.loads(r.read().decode())


print("=" * 70)
print("1. initialize 握手")
r = rpc({"jsonrpc": "2.0", "id": 1, "method": "initialize",
         "params": {"protocolVersion": "2025-06-18", "capabilities": {},
                    "clientInfo": {"name": "e2e-test", "version": "1.0"}}})
info = r["result"]
print(f"   协议版本   : {info['protocolVersion']}")
print(f"   服务端     : {info['serverInfo']}")
print(f"   工具能力   : {info['capabilities']}")

print("\n2. notifications/initialized（应为 202 无响应）")
n = rpc({"jsonrpc": "2.0", "method": "notifications/initialized"})
print(f"   返回: {n}  {'✓ 符合规范' if n is None else '✗ 预期 None'}")

print("\n3. tools/list")
r = rpc({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
tools = r["result"]["tools"]
print(f"   共 {len(tools)} 个工具")
for t in tools:
    req = t["inputSchema"].get("required", [])
    print(f"     {t['name']:26s} 必填={req if req else '无'}")

print("\n4. tools/call: artex_health")
r = rpc({"jsonrpc": "2.0", "id": 3, "method": "tools/call",
         "params": {"name": "artex_health", "arguments": {}}})
print(f"   isError={r['result']['isError']}")
print("   " + json.dumps(json.loads(r["result"]["content"][0]["text"]),
                          ensure_ascii=False))

print("\n5. tools/call: artex_get_task(17)  —— 第17号任务")
r = rpc({"jsonrpc": "2.0", "id": 4, "method": "tools/call",
         "params": {"name": "artex_get_task",
                    "arguments": {"task_id": "17"}}})
res = r["result"]
print(f"   isError={res['isError']}")
payload = json.loads(res["content"][0]["text"])
task = payload["task"]
print(f"   任务名   : {task['name']}")
print(f"   状态     : {task['status']}")
print(f"   目标数   : {len(payload.get('goals', []))}")
print(f"   意图数   : {len(payload.get('intents', []))}")
print("\n   目标清单:")
for g in payload.get("goals", []):
    print(f"     [{g['state']:5s}] {g['text'][:70]}")
print("\n   意图清单:")
for it in payload.get("intents", []):
    p = it.get("payload", "")
    try:
        summary = json.loads(p).get("summary", p)[:70]
    except Exception:
        summary = str(p)[:70]
    print(f"     #{it['id']} {it.get('status', ''):10s} {summary}")

print("\n6. 错误处理：调用不存在的工具")
r = rpc({"jsonrpc": "2.0", "id": 5, "method": "tools/call",
         "params": {"name": "no_such_tool", "arguments": {}}})
print(f"   error.code={r['error']['code']} msg={r['error']['message']}")

print("\n7. 错误处理：缺少必填参数")
r = rpc({"jsonrpc": "2.0", "id": 6, "method": "tools/call",
         "params": {"name": "artex_get_task", "arguments": {}}})
print(f"   isError={r['result']['isError']}")
print(f"   {r['result']['content'][0]['text'][:80]}")

print("\n8. 不支持的方法")
r = rpc({"jsonrpc": "2.0", "id": 7, "method": "foo/bar"})
print(f"   error.code={r['error']['code']} msg={r['error']['message']}")

print("\n" + "=" * 70)
print("端到端测试完成")
