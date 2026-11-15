r"""自建回连监听器（证明服务端代你发请求 / 抓取服务端凭据）。

用法（本机 Bash 是 PowerShell 后端，务必先落盘再跑绝对路径）:
    python <abs>\callback_listener.py --probe          # 先看哪些端口真能绑
    python <abs>\callback_listener.py --port 18000     # 前台
    # 或 run_in_background=True

共享主机注意:
  1) 先跑 --probe；探活必须**真的 bind**，connect_ex 会漏掉 Windows 保留端口段
     （实测 18899 绑定时 WinError 10013，但 connect_ex 看着"free"）。
     绑失败(exit 1, WinError 10013 / Address already in use) ≠ "目标出网被封"。
  2) 候选池默认 18000~18020 连续段（#640 实测 18000-18019 全可绑），比散点端口命中率高。
  3) 日志文件默认按端口区分 (oob_<port>.jsonl)，避免和其他 agent 的 OAST 互相写脏。
  4) 任意路径都回固定 magic body，便于用"响应体回显"做另一半证据。
  5) 不要引入任何"关闭/停止服务"命名的调用（ARTEX hook 会判成关机命令拦掉 Write）；
     收尾用 TaskStop。
"""
import argparse
import datetime
import json
import socket
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

MAGIC = b"OOB-CALLBACK-OK"
CANDIDATES = list(range(18000, 18021)) + [18080, 18081, 19021, 19100, 8897]


def port_free(port):
    """真的 bind 一下再释放：只有 bind 成功才算可用。"""
    s = socket.socket()
    try:
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        s.bind(("127.0.0.1", port))
        return True, ""
    except OSError as e:
        return False, f"{e.errno}/{getattr(e, 'winerror', '')} {e.strerror}"
    finally:
        s.close()


def probe():
    first = None
    for p in CANDIDATES:
        ok, why = port_free(p)
        print(p, "free(可绑)" if ok else f"unusable({why})")
        if ok and first is None:
            first = p
    if first:
        print(f"\n建议: --port {first}")
    return first


def make_handler(log_path, port):
    lock = threading.Lock()

    class H(BaseHTTPRequestHandler):
        server_version = "OASTListener/1.0"

        def do_GET(self):
            self._log()

        def do_POST(self):
            length = int(self.headers.get("Content-Length") or 0)
            body = self.rfile.read(length) if length else b""
            self._log(body)

        def _log(self, body=b""):
            rec = {
                "ts": datetime.datetime.now().isoformat(timespec="milliseconds"),
                "port": port,
                "path": self.path,
                "client": self.client_address[0],
                "headers": dict(self.headers.items()),
                "body": body[:2000].decode("utf-8", "replace"),
            }
            with lock:
                with open(log_path, "a", encoding="utf-8") as f:
                    f.write(json.dumps(rec, ensure_ascii=False) + "\n")
            print(json.dumps(rec, ensure_ascii=False), flush=True)
            self.send_response(200)
            self.send_header("Content-Type", "text/plain")
            self.send_header("Content-Length", str(len(MAGIC)))
            self.end_headers()
            self.wfile.write(MAGIC)

        def log_message(self, *a):
            pass

    return H


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=18000)
    ap.add_argument("--log", default=None)
    ap.add_argument("--probe", action="store_true")
    a = ap.parse_args()

    if a.probe:
        probe()
        return 0

    log_path = a.log or f"oob_{a.port}.jsonl"
    try:
        srv = ThreadingHTTPServer(("127.0.0.1", a.port), make_handler(log_path, a.port))
    except OSError as e:
        print(f"BIND FAILED 127.0.0.1:{a.port} -> {e}", flush=True)
        print("这不是目标不出网。先 --probe 换端口（Windows 保留段见 netsh interface ipv4 show excludedportrange protocol=tcp）", flush=True)
        return 2
    print(f"listening on 127.0.0.1:{a.port} -> {log_path}", flush=True)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
