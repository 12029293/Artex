# -*- coding: utf-8 -*-
"""稳定截图：只抓本应用窗口，避免抓到其他前台窗口。"""
import ctypes
import time
from ctypes import wintypes

import app as gapp
from PIL import ImageGrab


def find_own_window(title_kw="剧里剧外"):
    user32 = ctypes.windll.user32
    found = []

    @ctypes.WINFUNCTYPE(ctypes.c_bool, wintypes.HWND, wintypes.LPARAM)
    def cb(hwnd, _lp):
        if user32.IsWindowVisible(hwnd):
            n = user32.GetWindowTextLengthW(hwnd)
            if n:
                buf = ctypes.create_unicode_buffer(n + 1)
                user32.GetWindowTextW(hwnd, buf, n + 1)
                if title_kw in buf.value:
                    found.append(hwnd)
        return True

    user32.EnumWindows(cb, 0)
    return found


a = gapp.App()
a.update()
a.deiconify()

dl = time.time() + 45
while time.time() < dl:
    a.update()
    if a.rows and a.dashboard and not a.busy:
        break
    time.sleep(0.1)

# 切到试跑页并生成一张，展示完整效果
a.nb.select(1)
for _ in range(15):
    a.update()
    time.sleep(0.05)
a.search_var.set("失控")
a.do_search()
for _ in range(10):
    a.update()
    time.sleep(0.05)
a.remark_var.set("张三的号")
a.run_single()
dl = time.time() + 70
while time.time() < dl:
    a.update()
    time.sleep(0.1)
    if a._last_qr and not a.busy:
        break
for _ in range(60):
    a.update()
    time.sleep(0.04)

# 置前并抓屏
a.lift()
a.focus_force()
try:
    a.attributes("-topmost", True)
except Exception:
    pass
for _ in range(30):
    a.update()
    time.sleep(0.04)
time.sleep(1.2)
a.update()

x, y = a.winfo_rootx(), a.winfo_rooty()
w, h = a.winfo_width(), a.winfo_height()
img = ImageGrab.grab(bbox=(x, y, x + w, y + h))
img.save("screenshot_main.png")

import numpy as np
arr = np.array(img.convert("L"))
print(f"截图 {w}x{h}  平均亮度 {arr.mean():.1f}")
a.destroy()
