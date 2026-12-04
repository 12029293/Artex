# -*- coding: utf-8 -*-
"""stdio 传输端到端测试：真实拉起子进程，用 stdin/stdout 走完整 MCP 握手。

模拟 MCP 客户端（WorkBuddy / Claude Desktop）实际使用的 transport。
"""
import json
import os
import subprocess
import sys
import time

PY = r"C:\Users\Administrator\.workbuddy\binaries\python\versions\3.13.12\python.exe"
SCRIPT = r"D:\Artex\tools\mcp\artex_mcp_connector.py"

env = dict(os.environ)
env.update({
    "ARTEX_BASE": "http://127.0.0.1:8787",
    "ARTEX_HOME": "D:\\Artex",
    "PYTHONIOENCODING": "utf-8",
    "PYTHONUTF8": "1",
    "HTTP_PROXY": "",
    "HTTPS_PROXY": "",
    "http_proxy": "",
    "https_proxy": "",
})

proc = subprocess.Popen(
    [PY, SCRIPT, "--stdio"],
    stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
    env=env, bufsize=0,
)

_id = [0]


def send(obj):
    raw = json.dumps(obj, ensure_ascii=False).encode("utf-8") + b"\n"
    proc.stdin.write(raw)
    proc.stdin.flush()


def recv(timeout=25):
    """读一行响应（带超时保护）。"""
    import select
    if os.name == "nt":
        # Windows 上 select 不支持管道，用轮询
        deadline = time.time() + timeout
        while time.time() < deadline:
            line = proc.stdout.readline()
            if line:
                return json.loads(line.decode("utf-8"))
            time.sleep(0.05)
        raise TimeoutError("等响应超时")
    r, _, _ = select.select([proc.stdout], [], [], timeout)
    if not r:
        raise TimeoutError("等响应超时")
    return json.loads(proc.stdout.readline().decode("utf-8"))


def request(method, params=None, timeout=25):
    _id[0] += 1
    msg = {"jsonrpc": "2.0", "id": _id[0], "method": method}
    if params is not None:
        msg["params"] = params
    send(msg)
    return recv(timeout)


def call(name, timeout=30, **args):
    r = request("tools/call", {"name": name, "arguments": args}, timeout)
    res = r["result"]
    txt = res["content"][0]["text"]
    return res["isError"], (txt if res["isError"] else json.loads(txt))


ok = fail = 0


def check(cond, label, detail=""):
    global ok, fail
    if cond:
        ok += 1
        print(f"  [PASS] {label}")
    else:
        fail += 1
        print(f"  [FAIL] {label}  {detail}")


try:
    print("=" * 74)
    print("stdio 传输 · 端到端测试（真实子进程 + stdin/stdout）")
    print("=" * 74)

    print("\n[1] initialize 握手（客户端等的就是这一条）")
    r = request("initialize", {
        "protocolVersion": "2025-06-18", "capabilities": {},
        "clientInfo": {"name": "workbuddy", "version": "1.0"}})
    check("result" in r, "收到 initialize 响应", r)
    res = r["result"]
    check(res["protocolVersion"] == "2025-06-18", "协议版本", res["protocolVersion"])
    check(res["serverInfo"]["name"] == "artex-mcp", "serverInfo")
    print(f"       服务端={res['serverInfo']}")

    print("\n[2] notifications/initialized（不回应）")
    send({"jsonrpc": "2.0", "method": "notifications/initialized"})
    print("  [PASS] 已发送通知（无响应符合规范）")
    ok += 1

    print("\n[3] tools/list")
    r = request("tools/list")
    tools = r["result"]["tools"]
    check(len(tools) == 21, f"工具数 {len(tools)}")
    names = [t["name"] for t in tools]
    check("artex_get_task" in names, "含 artex_get_task")

    print("\n[4] artex_health")
    err, h = call("artex_health")
    check(err is False and h.get("ok") is True, "ARTEX 可达", h)

    print("\n[5] artex_get_task(17)")
    err, t = call("artex_get_task", task_id="17")
    check(err is False, "调用成功")
    task = t["task"]
    check(str(task["id"]) == "17", "任务 ID=17")
    check(task["name"] == "剧里剧外接口", f"任务名 {task['name']}")
    check(len(t.get("goals", [])) == 3, f"目标 {len(t.get('goals', []))} 条")
    check(len(t.get("intents", [])) == 7, f"意图 {len(t.get('intents', []))} 条")
    print(f"       状态={task['status']} 目标={len(t.get('goals', []))} "
          f"意图={len(t.get('intents', []))}")

    print("\n[6] artex_list_tasks")
    err, lt = call("artex_list_tasks")
    check(lt["count"] > 0, f"共 {lt['count']} 个任务")

    print("\n[7] 异常路径 → 未知工具")
    r = request("tools/call", {"name": "bogus", "arguments": {}})
    check(r.get("error", {}).get("code") == -32602, "返回 -32602", r.get("error"))

    print("\n[8] 异常路径 → 未知方法")
    r = request("no/such", {})
    check(r.get("error", {}).get("code") == -32601, "返回 -32601", r.get("error"))

    print("\n[9] 关闭 stdin，进程应正常退出")
    proc.stdin.close()
    try:
        code = proc.wait(timeout=10)
    except subprocess.TimeoutExpired:
        proc.kill()
        code = -1
    check(code == 0, f"退出码 {code}")

    print("\n[10] stderr（诊断日志，不能污染 stdout）")
    err_text = proc.stderr.read().decode("utf-8", "replace")
    lines = [ln for ln in err_text.strip().splitlines() if ln.strip()]
    check(len(lines) > 0, f"stderr 有 {len(lines)} 行诊断信息")
    for ln in lines[:5]:
        print(f"       {ln}")

    print("\n" + "=" * 74)
    print(f"结果：PASS {ok} / FAIL {fail}")
    print("=" * 74)

finally:
    if proc.poll() is None:
        proc.kill()

sys.exit(0 if fail == 0 else 1)
