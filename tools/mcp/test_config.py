# -*- coding: utf-8 -*-
"""完全按 mcp.json 的真实配置启动连接器，验证客户端会成功。

这是最贴近实际的测试：读配置 → 按 command/args 起进程 → 用配置里的 env
→ 走 stdio 握手 → 调工具。任何一项不对，客户端就会 timeout。
"""
import json
import os
import subprocess
import sys
import time

CONFIG = r"C:\Users\Administrator\.workbuddy\mcp.json"

with open(CONFIG, "r", encoding="utf-8") as fh:
    cfg = json.load(fh)

entry = cfg["mcpServers"]["artex"]
print("=" * 74)
print("按 mcp.json 实际配置启动验证")
print("=" * 74)
print(f"  command : {entry['command']}")
print(f"  args    : {entry['args']}")

cmd_ok = os.path.exists(entry["command"])
script_ok = os.path.exists(entry["args"][0])
print(f"  command 存在 : {cmd_ok}")
print(f"  script 存在  : {script_ok}")
if not (cmd_ok and script_ok):
    print("\n[FAIL] 路径不存在")
    sys.exit(1)

env = dict(os.environ)
env.update(entry.get("env") or {})

proc = subprocess.Popen(
    [entry["command"]] + entry["args"],
    stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
    env=env, bufsize=0,
)


def send(obj):
    proc.stdin.write(json.dumps(obj, ensure_ascii=False).encode("utf-8") + b"\n")
    proc.stdin.flush()


def recv(timeout=30):
    deadline = time.time() + timeout
    while time.time() < deadline:
        line = proc.stdout.readline()
        if line:
            return json.loads(line.decode("utf-8"))
        if proc.poll() is not None:
            raise RuntimeError(
                "进程已退出，stderr:\n"
                + proc.stderr.read().decode("utf-8", "replace")[:1500])
        time.sleep(0.05)
    raise TimeoutError(f"{timeout}s 内没收到响应（这就是客户端报 timeout 的原因）")


fail = 0
try:
    print("\n[1] initialize")
    send({"jsonrpc": "2.0", "id": 1, "method": "initialize",
          "params": {"protocolVersion": "2025-06-18", "capabilities": {},
                     "clientInfo": {"name": "workbuddy", "version": "1.0"}}})
    r = recv()
    info = r["result"]
    print(f"    协议 {info['protocolVersion']} | 服务端 {info['serverInfo']['name']}")

    print("[2] notifications/initialized")
    send({"jsonrpc": "2.0", "method": "notifications/initialized"})
    time.sleep(0.2)

    print("[3] tools/list")
    send({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
    r = recv()
    n = len(r["result"]["tools"])
    print(f"    {n} 个工具")

    print("[4] tools/call artex_get_task(17)")
    send({"jsonrpc": "2.0", "id": 3, "method": "tools/call",
          "params": {"name": "artex_get_task", "arguments": {"task_id": "17"}}})
    r = recv()
    payload = json.loads(r["result"]["content"][0]["text"])
    task = payload["task"]
    print(f"    {task['name']} | {task['status']} | "
          f"目标 {len(payload.get('goals', []))} 条 | "
          f"意图 {len(payload.get('intents', []))} 条")

    print("\n[5] 关闭 stdin")
    proc.stdin.close()
    code = proc.wait(timeout=10)
    print(f"    退出码 {code}")

    print("\n" + "=" * 74)
    if code == 0 and n == 21:
        print("全部通过 —— 当前 mcp.json 配置可直接被客户端使用")
    else:
        print("存在问题，见上方输出")
        fail = 1
    print("=" * 74)

except Exception as exc:
    print(f"\n[FAIL] {exc}")
    fail = 1
finally:
    if proc.poll() is None:
        proc.kill()

sys.exit(fail)
