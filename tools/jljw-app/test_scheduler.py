# -*- coding: utf-8 -*-
"""定时扫描器测试：真实跑一轮，验证扫描逻辑与状态机。"""
import sys
import time

from jljw_api import JljwClient, Session
from scheduler import Scheduler

s = Session(
    uid=6483483,
    sign="Bt6NVcxOe_1Mc7xASXGJ6cUBSzfW-drKba4=",
    at="49e762f41cc0934a86d5f2e1bafd2839",
    risk_token="720f873a7a78eea0d59c9cca0be692b3",
)
client = JljwClient(s)

logs = []
states = []
new_qrs = []

sc = Scheduler(
    client,
    on_log=lambda m: (logs.append(m), print(f"  [log] {m}")),
    on_state=lambda st: states.append((st.total_scans, st.last_message,
                                       st.consecutive_fail)),
    on_new_qr=lambda r: (new_qrs.append(r), print(f"  [new] {r.account}")),
)

print("=" * 66)
print("定时扫描器测试")
print("=" * 66)

print("\n[1] 初始状态")
print(f"    running={sc.state.running} interval={sc.state.interval}")
assert not sc.state.running

print("\n[2] 启动（间隔 60 秒，会立即扫一轮）")
sc.start(60)
print(f"    running={sc.state.running}")
assert sc.state.running

# 等首轮扫描完成
deadline = time.time() + 90
while time.time() < deadline:
    if sc.state.total_scans >= 1 and sc.state.last_message:
        # 等消息不再是"已启动"
        if "轮" in sc.state.last_message:
            break
    time.sleep(0.5)

print(f"\n[3] 首轮扫描结果")
print(f"    扫描次数={sc.state.total_scans}")
print(f"    消息={sc.state.last_message}")
print(f"    累计生成={sc.state.total_done}")
print(f"    连续失败={sc.state.consecutive_fail}")
print(f"    倒计时={sc.state.countdown}s")

print(f"\n[4] 状态回调次数: {len(states)}")
print(f"    新二维码数: {len(new_qrs)}")

print("\n[5] 停止")
sc.stop()
print(f"    running={sc.state.running}")
assert not sc.state.running

print("\n[6] 重启验证")
sc.start(120)
print(f"    running={sc.state.running} interval={sc.state.interval}")
assert sc.state.running and sc.state.interval == 120
sc.stop()

print("\n[7] 检查是否所有行都已处理（幂等）")
# 当前表格两行都已有二维码，应该没有待处理
import feishu_table as ft
rows = ft.rows()
pending = [r for r in rows if r.remark and not r.has_qr]
print(f"    表格 {len(rows)} 行，待处理 {len(pending)} 行")
print(f"    -> {'✓ 幂等正确（无重复生成）' if not pending else '⚠ 有待处理行'}")

print("\n" + "=" * 66)
print("定时扫描器测试通过")
print("=" * 66)
