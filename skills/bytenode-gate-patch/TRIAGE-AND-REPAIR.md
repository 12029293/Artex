# 配套 Part D：客户端「用不了」的原因定位与修复（打不开 / 反复要求登录 / 第三方改动后异常）

> 与 Part A/B/C 的分工：那三部分讲「怎么做解锁/去激活补丁」；本部分讲「已经坏了的客户端，是环境、账号还是别人做的改动把它搞坏的，怎么修、怎么验收」。
> 典型任务：「继续逆向这个软件，首页管理员总掉登，现在也进不去不能用了」。

## 0. 前置条件与红线
- 安装目录、`%APPDATA%\<产品>`、`*.bak/*.vipbak` 先备份；改注册表前记录原值（`Get-ItemProperty` 输出留档）。
- 全部用绝对路径：worker 的 CWD 常被沙箱改到 `data\tasks\<id>\i<intent>\`，相对路径会突然失效。
- **不要 D:\ 全盘 `dir /s`**：全盘扫描是这类任务最大的时间黑洞，按本流程定向取证。
- 脚本一律 `Write` 落盘 `.py` 再 `python <绝对路径>`；PowerShell 内联多行 + 中文容易炸。
- 只读优先：任何「改系统设置 / 改文件 / 跑 restore」前先备份并记录改前值。

## 1. 30 秒现场盘点
```powershell
Get-Process | Where-Object {$_.ProcessName -like '*<产品>*'} | Select-Object Id,ProcessName,StartTime
Get-ChildItem -LiteralPath '<安装目录>' -Force | Select-Object Name,Length,LastWriteTime
Get-ChildItem -LiteralPath "$env:APPDATA\<产品>" -Force | Select-Object Name,LastWriteTime
```
四件事：① 进程在不在（在 → 可做运行时取证）；② 主程序与 `*.bak`/`*.vipbak` 的时间戳（改动何时发生）；
③ 有无第三方 `*补丁.exe`/`*.patched`；④ `resources` 下是打包的 `app.asar` 还是明文 `app` 目录。

## 2. 第 1 层：环境（系统代理，最高命中率）
```powershell
$k='HKCU:\Software\Microsoft\Windows\CurrentVersion\Internet Settings'
Get-ItemProperty $k | Select-Object ProxyEnable,ProxyServer,ProxyOverride,AutoConfigURL
Test-NetConnection 127.0.0.1 -Port <ProxyServer 里的端口>
```
- 高发形态：`ProxyEnable=1` + `ProxyServer=127.0.0.1:7890`，但该端口**没有监听**（clash/v2ray 被卸载或未自启）。
- 症状：所有出网请求 `ERR_PROXY_CONNECTION_FAILED`；客户端初始化失败 → 直接跳登录页 → 用户口述为「掉登 / 登不上」。
- 定性判据（满足即结案）：关代理或加 `--no-proxy-server` 后**立刻恢复**。
  修复：`Set-ItemProperty $k -Name ProxyEnable -Value 0`（记录原值，交付时写清楚）。
- 同层备查：系统时间偏差（签名/证书报错）、DNS 劫持、证书拦截。看错误码决定，不要只查代理。
- 自己的 curl/python 也必须 `--noproxy "*"` / `ProxyHandler({})`，否则同样被这个死代理吃掉，表现为「时通时不通」。

## 3. 第 2 层：登录会话（多端互踢 / 设备绑定 / token 生命周期）
1. 同一 token、把 `device_id`/`cid` 换成另一个值，打心跳或用户信息接口：
   - `errno=0` 且 token 仍有效 → **无互踢、无设备绑定**，掉登不是服务端踢的；
   - `errno!=0`（`token错误`/401）→ 才考虑绑定或失效，按服务端语义继续。
2. 用几天前的旧 token 打同一接口：回 `token 错误` 说明 token 在**下一次登录时被替换**（单点覆盖），不是定时过期。
3. 判读客户端设计缺陷：初始化失败 → 跳登录页但**不清本地 token**；网络恢复后可能自动续用
   → 表现为「时好时坏、反复掉登」。报告要写明这是设计缺陷，不是账号被踢。

## 4. 第 3 层：第三方改动（改了什么、是不是故障源）
1. 判类型：`mscoree` + `_CorExeMain` + 可读类型名（`Patcher`/`PatchInfo`/`CheckResult`/`Range`/`Edit`）
   = 未混淆 .NET 程序集，不必反编译；dump UTF-16LE 字符串即可拿到操作表、`--restore` 选项、日志路径、错误码。
2. 读它自己的日志：`%TEMP%\<name>_patch.log`、exe 同目录、CWD。日志含目标路径、前后 hash、每步结果。
3. 识别假成功：
   - `BASELINE <hash>` == `MODIFIED <hash>` → 声称成功但没真改（或两次哈希取的是同一时刻同一份）；
   - `安装目录内找不到主程序 exe` → 依赖 CWD/相对路径，换目录启动就失败。
4. 差额定位（与 `*.vipbak`/`*.bak` 逐字节比对）：
   ```powershell
   python <本技能目录>\scripts\exe_byte_diff.py "<原版 exe>" "<当前 exe>"
   ```
   本族高发形态：**只差 1 字节，且紧跟 Electron fuse sentinel `dL7pKGdnNz796PbbjQWNKmHXBZaB9tsX` 之后**
   → 关的是 asar 完整性 / OnlyLoadAppFromAsar（见 Part A §2）。
5. 判因果：不要「装了补丁之后出问题」就下结论，做四象限对照。

### 四象限对照（本流程最值钱的一步）

| 组合 | 观察到 | 结论 |
|---|---|---|
| 改动版 + 死代理 | 全部请求失败、跳登录页 | 环境问题可复现，与改动无关 |
| 原版 + 死代理 | 同样失败 | 反证：不是改动导致 |
| 原版 + 代理关 | 正常 | 确认环境是根因 |
| 改动版 + 代理关 | 登录/业务正常，但某功能抛异常 | 改动件的**独立**缺陷 |

两条根因彼此独立时，**两个都要写进结论**，不要二选一。
实测案例：掉登/进不去 = 系统代理死端口；会员功能异常 = 改动件给只读属性赋值。

## 5. 日志时间线：异常是「改动引入」还是「环境性」
```powershell
python <本技能目录>\scripts\log_event_timeline.py "<日志>" --pattern "render-process-gone|exception"
```
按日期/小时统计命中次数，再与改动安装时间、代理变更时间对齐：
- 异常在改动之前就有 → 环境性/历史问题，不要归因给改动；
- 改动之后突然出现 → 才进入「是不是它」的验证。
同一手法统计「拦截文案 / not vip」增长，可判断改动到底有没有生效。

## 6. 需要直连后端时：还原客户端签名
用途：证明「服务端契约正常、链路可用」，把问题锁定在客户端环境；也便于批量复测。
1. 从 trace 日志/抓包拿一条**真实且成功**的完整 URL（含全部参数与 sign），不要凭空猜参数。
2. `node -e` 穷举拼接顺序比对已知 sign（典型：`md5(app_key + token + ts + secret)`，无分隔符）。
3. secret 在 bytenode `.jsc` 常量池里是明文 ASCII，strings/正则扫出后与穷举结果互证。
4. 自签打心跳/用户信息，`errno=0` 即链路与身份可用。
5. token 会随下次登录替换，旧 token 回 `token 错误` ≠ 算法错。

## 7. 修复与验收（缺一不算完成）
- 修复逐条落地：代理、第三方改动回滚 / 改属性描述符、必要时重装。
- 验收：启动初始化通过 → 登录成功 → **跑一个需要联网的业务动作**（不能只看登录页）→ 真实返回结果。
- 留证：修复前错误码原文 + 注册表/文件原值 + 修复后同一动作的成功输出。
- 若保留第三方改动：写明它只影响哪些功能，以及它的已知缺陷。

## 8. 常见失败与处理

| 现象 | 原因 | 处理 |
|---|---|---|
| `ERR_PROXY_CONNECTION_FAILED` 但 ping 通 | 请求走 WinINET 代理，代理进程已死 | §2；临时 `--no-proxy-server` |
| 登录成功但功能报 `Cannot assign to read only property 'is_vip'` | 改动件直接给只读属性赋值 | 改 descriptor（writable/configurable）或改 getter，不要赋值 |
| 日志说成功但行为没变 | baseline/modified hash 相同，实际没改 | `exe_byte_diff.py` 与备份比对确认 |
| 改了 `resources\app\...` 行为不变 | 壳加载的是 `%APPDATA%\...\hot\<ver>\<build>\` | 看 `state.json` 的 `current`，改对版本目录或隔离 userData |
| hot-manifest 无 `.sig` | 该产品热更不带签名，只靠 manifest 内 sha256 | 改文件后同步改 manifest 的 sha256（**先读字段确认**再动手） |
| 日志中文乱码 | PowerShell 按 GBK 渲染 | 写 UTF-8 文件再读，或 `-Encoding UTF8` |
| 脚本 `SyntaxError` 指向 `b'中文'` | bytes 字面量不允许非 ASCII | 写 `'中文'.encode('utf-8')` |
| 脚本「无输出」 | 缓冲/退出丢日志 | 判据读落盘文件，`print(..., flush=True)` |

## 9. 编排纪律（多 worker）
- goal 只设 2–3 条：① 根因（能解释全部症状的因果链）② 修复并验收 ③ 证据可复现。
- **排障常有并列多根因**，别用「找到那个原因」当完成条件。
- **先落账再 prove**：所有 worker 结论先 `record_fact`，再 `prove_goal`；prove 返回「所有目标均已达成」
  会中断其余 worker（`tool execution interrupted`），未落账的发现会丢。
- `steer_work` 的纠偏会变成 hook，被纠偏的 worker 之后 `record_fact` 报
  `Blocked by hook: 【规划者实时纠偏】`；纠偏消息里要写「先 record_fact 再停」。
- 没触发漏洞就不 `report_finding`，用 `record_fact` + `insert_assets`；风险/线索写成 lead，不要包装成已利用的 finding。
