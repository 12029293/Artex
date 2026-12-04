# -*- coding: utf-8 -*-
"""GUI 端到端测试：真实触发「生成」按钮，验证二维码在界面上渲染出来。"""
import time

import app as gapp

a = gapp.App()
a.update()

# 等初始加载
deadline = time.time() + 40
while time.time() < deadline:
    a.update()
    if a.rows and a.dashboard and not a.busy:
        break
    time.sleep(0.1)
print(f"初始加载完成，表格 {len(a.tree.get_children())} 行")

# 切到单条试跑页
a.nb.select(1)
for _ in range(15):
    a.update()
    time.sleep(0.03)

# 填入备注并触发「生成」按钮的逻辑（等效于点按钮）
a.remark_var.set("界面联调测试")
print("已填入备注，调用 run_single()")
a.run_single()

# 等待生成完成
deadline = time.time() + 60
done = False
while time.time() < deadline:
    a.update()
    time.sleep(0.1)
    if a._last_qr and not a.busy:
        done = True
        break

print(f"生成结果: {'成功' if done else '超时/失败'}")
print(f"二维码文件: {a._last_qr}")
print(f"信息栏: {a.single_info.cget('text')}")
print(f"保存按钮状态: {a.btn_save.cget('state')}")

# 检查画布上是否真的有图像对象
items = a.qr_canvas.find_all()
print(f"画布对象数: {len(items)}")
has_img = any(a.qr_canvas.type(i) == "image" for i in items)
print(f"画布含图像: {has_img}")

# 截图保存
try:
    from PIL import ImageGrab
    a.lift()
    a.attributes("-topmost", True)
    for _ in range(20):
        a.update()
        time.sleep(0.04)
    time.sleep(0.6)
    a.update()
    x, y = a.winfo_rootx(), a.winfo_rooty()
    w, h = a.winfo_width(), a.winfo_height()
    ImageGrab.grab(bbox=(x, y, x + w, y + h)).save("screenshot_qr.png")
    print("已截图 -> screenshot_qr.png")
except Exception as exc:
    print(f"截图失败: {exc}")

assert done and has_img, "端到端验证失败"
print("\n✓ GUI 端到端验证通过：点击生成 → 二维码显示在界面")
a.destroy()
