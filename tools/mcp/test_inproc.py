# -*- coding: utf-8 -*-
"""端到端测试：在进程内启动 MCP 服务（真实 HTTP 监听），走完整协议栈。

这样不依赖外部进程存活，测试完自动关闭。
"""
import json
import sys
import threading
import time
import urllib.error
import urllib.request

sys.path.insert(0, r"D:\Artex\tools\mcp")
import artex_mcp_connector as acc  # noqa: E402
from http.server import ThreadingHTTPServer  # noqa: E402

PORT = 8799
srv = ThreadingHTTPServer(("127.0.0.1", PORT), acc.MCPHandler)
srv.daemon_threads = True
t = threading.Thread(target=srv.serve_forever, daemon=True)
t.start()
time.sleep(1.0)

URL = f"http://127.0.0.1:{PORT}/mcp"


def rpc(payload):
    data = json.dumps(payload).encode()
    req = urllib.request.Request(
        URL, data=data, method="POST",
        headers={"Content-Type": "application/json",
                 "Accept": "application/json, text/event-stream"})
    with urllib.request.urlopen(req, timeout=40) as r:
        body = r.read().decode()
        if r.status == 202 or not body.strip():
            return None
        return json.loads(body)


ok_count = fail_count = 0


def check(cond, label, detail=""):
    global ok_count, fail_count
    if cond:
        ok_count += 1
        print(f"  [PASS] {label}")
    else:
        fail_count += 1
        print(f"  [FAIL] {label}  {detail}")


try:
    print("=" * 78)
    print("MCP 协议端到端测试（真实 HTTP，端口 %d）" % PORT)
    print("=" * 78)

    # --- 1. health ---
    print("\n[1] 健康检查 GET /health")
    with urllib.request.urlopen(f"http://127.0.0.1:{PORT}/health", timeout=5) as r:
        h = json.loads(r.read().decode())
    check(h.get("ok") is True, "服务健康", h)
    print(f"       工具数={h.get('tools')} 协议={h.get('protocol')}")

    # --- 2. initialize ---
    print("\n[2] initialize 握手")
    r = rpc({"jsonrpc": "2.0", "id": 1, "method": "initialize",
             "params": {"protocolVersion": "2025-06-18", "capabilities": {},
                        "clientInfo": {"name": "e2e", "version": "1.0"}}})
    res = r["result"]
    check(res["protocolVersion"] == "2025-06-18", "协议版本协商",
          res["protocolVersion"])
    check(res["serverInfo"]["name"] == "artex-mcp", "serverInfo 正确")
    check("tools" in res["capabilities"], "声明 tools 能力")
    print(f"       服务端={res['serverInfo']}")

    # --- 3. notifications/initialized ---
    print("\n[3] notifications/initialized（应 202 无响应体）")
    n = rpc({"jsonrpc": "2.0", "method": "notifications/initialized"})
    check(n is None, "通知返回空（符合规范）", n)

    # --- 4. ping ---
    print("\n[4] ping")
    r = rpc({"jsonrpc": "2.0", "id": 2, "method": "ping"})
    check(r is not None and r.get("result") == {}, "ping 返回空对象")

    # --- 5. tools/list ---
    print("\n[5] tools/list 工具清单")
    r = rpc({"jsonrpc": "2.0", "id": 3, "method": "tools/list"})
    tools = r["result"]["tools"]
    check(len(tools) == len(acc.TOOLS), f"工具数 {len(tools)}", len(acc.TOOLS))
    for tl in tools:
        schema_ok = tl["inputSchema"].get("type") == "object"
        check(schema_ok, f"  {tl['name']:26s} schema 合法")
    print(f"       共 {len(tools)} 个工具")

    # --- 6. artex_health ---
    print("\n[6] tools/call → artex_health")
    r = rpc({"jsonrpc": "2.0", "id": 4, "method": "tools/call",
             "params": {"name": "artex_health", "arguments": {}}})
    payload = json.loads(r["result"]["content"][0]["text"])
    check(r["result"]["isError"] is False, "调用成功")
    check(payload.get("ok") is True, "ARTEX 可达", payload)

    # --- 7. artex_list_tasks ---
    print("\n[7] tools/call → artex_list_tasks")
    r = rpc({"jsonrpc": "2.0", "id": 5, "method": "tools/call",
             "params": {"name": "artex_list_tasks", "arguments": {}}})
    p = json.loads(r["result"]["content"][0]["text"])
    check(p["count"] > 0, f"拿到 {p['count']} 个任务")
    print(f"       active={p.get('active')}")

    # --- 8. artex_get_task(17) 核心用例 ---
    print("\n[8] tools/call → artex_get_task(task_id=17)  【第17号任务】")
    r = rpc({"jsonrpc": "2.0", "id": 6, "method": "tools/call",
             "params": {"name": "artex_get_task",
                        "arguments": {"task_id": "17"}}})
    res = r["result"]
    check(res["isError"] is False, "调用成功")
    p = json.loads(res["content"][0]["text"])
    task = p["task"]
    check(str(task["id"]) == "17", "任务 ID = 17")
    check(len(p.get("goals", [])) > 0, f"目标 {len(p.get('goals', []))} 条")
    check(len(p.get("intents", [])) > 0, f"意图 {len(p.get('intents', []))} 条")
    print(f"\n       任务名 : {task['name']}")
    print(f"       状态   : {task['status']}")
    print(f"       目标   : {len(p.get('goals', []))} 条")
    for g in p.get("goals", []):
        print(f"         [{g['state']:5s}] {g['text'][:66]}")
    print(f"       意图   : {len(p.get('intents', []))} 条")
    for it in p.get("intents", []):
        raw = it.get("payload", "")
        try:
            sm = json.loads(raw).get("summary", raw)
        except Exception:
            sm = str(raw)
        print(f"         #{it['id']} {str(it.get('status','')):10s} {sm[:60]}")

    # --- 9. 错误：未知工具 ---
    print("\n[9] 异常路径 → 未知工具")
    r = rpc({"jsonrpc": "2.0", "id": 7, "method": "tools/call",
             "params": {"name": "nope", "arguments": {}}})
    check(r["error"]["code"] == -32602, "返回 -32602 Invalid params",
          r.get("error"))

    # --- 10. 错误：缺参 ---
    print("\n[10] 异常路径 → 缺少必填参数")
    r = rpc({"jsonrpc": "2.0", "id": 8, "method": "tools/call",
             "params": {"name": "artex_get_task", "arguments": {}}})
    check(r["result"]["isError"] is True, "isError=True")
    print(f"       {r['result']['content'][0]['text'][:60]}")

    # --- 11. 错误：未知方法 ---
    print("\n[11] 异常路径 → 未知 method")
    r = rpc({"jsonrpc": "2.0", "id": 9, "method": "foo/bar"})
    check(r["error"]["code"] == -32601, "返回 -32601 Method not found",
          r.get("error"))

    # --- 12. 批量请求 ---
    print("\n[12] JSON-RPC 批量请求")
    req = urllib.request.Request(
        URL, data=json.dumps([
            {"jsonrpc": "2.0", "id": 10, "method": "ping"},
            {"jsonrpc": "2.0", "id": 11, "method": "tools/list"},
        ]).encode(), method="POST",
        headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=20) as r2:
        batch = json.loads(r2.read().decode())
    check(isinstance(batch, list) and len(batch) == 2, "批量返回 2 条",
          len(batch) if isinstance(batch, list) else batch)

    # --- 13. 无效 JSON ---
    print("\n[13] 异常路径 → 非法 JSON")
    req = urllib.request.Request(URL, data=b"{not json", method="POST",
                                  headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=10) as r3:
            err = json.loads(r3.read().decode())
    except urllib.error.HTTPError as exc:
        err = json.loads(exc.read().decode())
    check(err.get("error", {}).get("code") == -32700, "返回 -32700 Parse error",
          err)

    print("\n" + "=" * 78)
    print(f"结果：PASS {ok_count} / FAIL {fail_count}")
    print("=" * 78)
finally:
    srv.shutdown()
    srv.server_close()

sys.exit(0 if fail_count == 0 else 1)
