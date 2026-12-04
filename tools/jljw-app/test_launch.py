# -*- coding: utf-8 -*-
"""验证 start.cmd 能真正拉起 GUI 窗口（不是静默退出）。"""
import ctypes
import subprocess
import sys
import time
from ctypes import wintypes

APPDIR = r"D:\Artex\tools\jljw-app"


def find_windows(keywords):
    user32 = ctypes.windll.user32
    found = []

    @ctypes.WINFUNCTYPE(ctypes.c_bool, wintypes.HWND, wintypes.LPARAM)
    def cb(hwnd, _lp):
        if user32.IsWindowVisible(hwnd):
            n = user32.GetWindowTextLengthW(hwnd)
            if n:
                buf = ctypes.create_unicode_buffer(n + 1)
                user32.GetWindowTextW(hwnd, buf, n + 1)
                t = buf.value
                if any(k in t for k in keywords):
                    found.append(t)
        return True

    user32.EnumWindows(cb, 0)
    return found


print("启动 start.cmd ...")
p = subprocess.Popen(["cmd", "/c", "start.cmd"], cwd=APPDIR,
                     stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                     text=True, encoding="utf-8", errors="replace")

# 等窗口出现（最多 25 秒）
deadline = time.time() + 25
wins = []
while time.time() < deadline:
    time.sleep(1)
    wins = find_windows(["剧里剧外", "Jljw"])
    if wins:
        break
    if p.poll() is not None:
        break

print(f"进程存活: {p.poll() is None}")
print(f"匹配窗口: {wins}")

rc = None
if p.poll() is None:
    print("\n>>> GUI 窗口已成功显示")
    p.terminate()
    try:
        p.wait(timeout=5)
    except subprocess.TimeoutExpired:
        p.kill()
    rc = 0
else:
    rc = p.returncode
    print(f"\n>>> 进程提前退出，退出码 {rc}")
    out = p.stdout.read() if p.stdout else ""
    print("输出:")
    print(out[:3000])

sys.exit(rc if rc is not None else 1)
