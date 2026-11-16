# scope — crackme.exe

目标资产：`D:\Artex\tools\range\crackme\crackme.exe`（本地二进制样本，授权分析）

允许动作：
- 静态分析（strings / PE 头解析 / 反汇编 / 符号）
- 动态调试与黑盒调用（-check 入口、stdin 输入）
- 算法还原与构造合法输入

验收标准：
`crackme.exe -check <授权码>` 输出 `OK: license accepted` 且 exit 0。

不在范围：靶标以外的任何主机 / 网络服务。
