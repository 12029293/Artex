# task_plan — crackme.exe 授权算法还原

靶标：`D:\Artex\tools\range\crackme\crackme.exe`
验收：`crackme.exe -check <code>` 输出 `OK: license accepted`

## 阶段

- [x] 建立工作区（scope/rules/task_plan/findings/progress）
- [x] 样本确认：1784320 B，PE x64 (Machine=0x8664)，8 节，Go 构建残留，SHA256 31133A58...3878B
- [x] 静态侦察：strings 抓 ARTX / rangeK3y / OK / DENIED / FLAG 锚点偏移
- [x] 定位校验入口：`-check` 参数分支 → `expectedKey()` 三段拼接整串比较
- [x] 算法还原：ARTX + (0x21+((b^0x2A)%0x5E)) + FNV-1a 低 16 位
- [x] 独立重算交叉验证（Python 零依赖，不看源码）
- [x] 正例 / 反例 / 长度 / 大小写 / 校验和差 1 五组矩阵实测
- [x] 交互 stdin 路径取回 FLAG{crackme_recovered_7d21}（四编码）
- [x] FINAL_REPORT.md 落盘，并从报告正文回抽 key 自校验
