# -*- coding: utf-8 -*-
"""GUI 冒烟测试：启动界面、等待数据加载、验证渲染结果。"""
import sys
import time

import app as gapp

a = gapp.App()
a.update()

print("窗口已创建")

# 等后台加载完成（最多 40s）
deadline = time.time() + 40
while time.time() < deadline:
    a.update()
    if a.rows and a.dashboard and not a.busy:
        break
    time.sleep(0.1)

print(f"表格行数      : {len(a.tree.get_children())}")
print(f"状态栏        : {a.status_lbl.cget('text')}")
print(f"记录数标签    : {a.count_lbl.cget('text')}")

d = a.dashboard
if d:
    print(f"账号          : {d.user.get('name')} / {d.user.get('phone')}")
    print(f"收益项        : {list(d.profit.items())[:4]}")
    print(f"订单条数      : {len(d.orders)} (truncated={d.orders_truncated})")
    print(f"分成条数      : {len(d.shares)} (truncated={d.shares_truncated})")
    print(f"分成合计      : ¥{d.total_share}")
    print(f"平台数        : {len(d.platforms)}")
    print(f"错误          : {d.errors}")

print(f"订单表行数    : {len(a.order_tree.get_children())}")
print(f"分成表行数    : {len(a.share_tree.get_children())}")

# 检查收益卡片是否更新
for k, lbl in a.profit_labels.items():
    print(f"  卡片 {k:12s} = {lbl.cget('text')}")

# 检查 Treeview 内容
kids = a.tree.get_children()
if kids:
    print(f"首行内容      : {a.tree.item(kids[0])['values']}")

print(f"提示标签      : {a.trunc_lbl.cget('text')}")

# 测试单条预览（不真的点按钮，直接调核心逻辑已在别处验证）
print("\n界面渲染验证完成")
a.destroy()
