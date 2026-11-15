---
name: planner-budget-first-round
description: planner 自主循环第 0 轮元数据预算纪律：单目标小任务只允许 1 次 set_goals(2条) + 1 次 set_constraints 后立刻转工具，禁止 add_task_scope / 把建工作区与验收升格为 goal。用于 crackme、单二进制逆向、单接口算法还原等小体量任务；另含「结构性不存在的考点用负向证据正当关闭」与「prove 全 met 立即停手、不留 worker」两条收尾纪律。
---
# 第 0 轮元数据预算纪律

## 硬阈值（实测 13 次同型复发总结，不再弹性）
第 0 轮元数据调用 **≤ 2 次**：

```text
1 次 set_goals        → 恒定 2 条，语义互斥
1 次 set_constraints  → 一次写全，不追加
然后立刻转工具调用
```

`add_task_scope` = **0 次**（本地样本路径已在目标文本里，登记纯烧预算；#569 #593 #605 #611 #623 #629 六次复发，其中 #605 还用错 kind=ip 被 schema 打回，#623/#629 换成 kind=keyword 能成功但无任何作用 —— #629 还把 `value` 写成 `"crackme.exe (D:\...\crackme)"` 被整串规范化成小写，括号和路径都被吃掉，纯亏一次调用）。

第 0 轮实测代价对比：#629 = 2 次 `set_goals` + 1 次 `set_constraints` + 1 次 `add_task_scope`（4 次），第 1 轮 10 次工具调用收口 → 比 #599（10 次元数据 + max_turns）快一个数量级。**第 1 轮的超时/挂死同样算预算**：#629 第一枪是 `ls -la; ls /mnt; find /`，`find /` 挂满 2 分钟被移后台，再 TaskOutput + TaskStop 回收，连烧 3 次调用。第一条命令直接 `Test-Path <exe>` / `Get-ChildItem <样本目录>`，禁止 `/mnt`、`/d/`、`find /`。

**连续达标样本（可直接照抄）**：#653（1 次 `set_goals` + 跳过 scope）、#659（`set_constraints` + 1 条 goal，9 次工具调用收口）、#665（1 次 `set_constraints` + 1 次 `set_goals` 2 条 = 2 次元数据，第 1 轮 2 个 work 并行、第 2 轮 2 次 `prove_goal` 即 done）。共性：零 `add_task_scope`、零 goal 追加、第 1 轮就直接调工具。

## goal 只写 2 条

```text
① 还原算法并产出能通过校验的输入
② 留下可复现证据
```

以下一律**不是 goal**，是第 ② 条的证据面，直接 Write + report_finding：

- 建立 case 工作区 / 写 scope.md / progress.md / FINAL_REPORT.md
- 侦察文件类型 / PE 头解析 / 导入表 / strings
- 定位校验函数 / 反汇编
- 写 keygen 脚本
- 用 -check 验收 / 跑反例
- 收尾与总结

## 三个复发形态（看到就别写）

| 形态 | 例子 | 判定 |
|---|---|---|
| 收尾动作升格 | "建立 case 工作区并记录 progress/findings" | 不是目标 |
| 验收动作升格 | "用 -check 验证输出 OK" | 不是目标 |
| goal 语义重复 | "侦察 PE/架构" 与 "执行 file/PE 头部解析确认架构" | 后者被前者覆盖 |
| goal 文本退化 | `recon` / `gather: file metadata` | 不是目标，是焦虑，立刻转工具 |
| goal 数量溢到 3 条 | #623：静态+动态定位并还原 / 构造 16 位码 / `-check` 验收 | 第 3 条是验收面，删 |

判据：新 goal 若能被已有 goal 直接覆盖，或少于 5 个汉字，或只是动作名 → 不建。

## 第 1 轮开场（预算耗尽 ≠ 失败）
0. **第一条 shell 命令就用 PowerShell 语法**（`Get-Item` / `Get-ChildItem`），不要先探 `/mnt/d`、`/d/`、`find /` —— `find /` 实测挂 2 分钟被移入后台，白丢一轮。第 0 轮若只有元数据工具（无 Bash/Read），那也是正常的，不要写「无法执行分析」的结论。
   **#795 复发**：planner 在 R0 只看到 `set_goals/set_constraints/add_task_scope`，就把「我没有任何 HTTP/命令执行能力，无法访问目标」写进了给用户的结论，R1 一调 `Bash` + `list_assets` 全都在 —— 工具清单按时段注入，**可用性只能靠实打一发确认**（`curl.exe -sS -m 5 http://host/`），R0 一次 `set_constraints` + 一次 `set_goals` 之后就转工具，绝不对用户输出能力自述。
1. `Get-ChildItem -Force <dir>` 列举；有 `<name>.go/.c/README` 就直接 Read —— 源码在盘就别逆向。
2. Read 残留 REPORT / progress / findings / `_key*.txt`。
3. **亲手重跑验收**（不二手采信）：

```powershell
$k='<key>'
for($i=1;$i -le 3;$i++){ $o = & '<绝对路径>\target.exe' -check $k 2>&1 | Out-String; "run$i exit=$LASTEXITCODE out=$($o.Trim())" }
$o2 = & '<绝对路径>\target.exe' -check 'WRONG' 2>&1 | Out-String; "neg exit=$LASTEXITCODE"
```

4. 一条 `report_finding`（带实测输出原文）→ 用返回 id 批量 `prove_goal`，reason 逐条差异化。

## 证据与 prove 规则
- `evidence_id` 只认 `report_finding` / `record_fact` 的返回 id；`set_goals` / `add_intent` / origin 事实节点一律被拒。
- 一条 finding 可打多个 goal，但 reason 必须指向**不同证据面**（公式 / 正反例 rc / 偏移表 / 落盘路径 / PE 头 / 清单）。复制粘贴 = 没证明。
- 全部 goal met 后系统自动判完成，不需要额外收尾 prove。

## 结构性不存在的考点：用「负向证据」正当关闭（别留空、也别硬标达成）
验收里有几个子目标在本环境**根本不可能成立**时（如「会话固定」「密码重置」「写接口」），正确处理是证伪后关闭，不是拖到超时：
1. 源码级双否定：路由表/常量里 grep 无相关路由，且最大档位（MAX_LEVEL）下也不会出现。
2. 运行级对照：候选路径 GET+POST 全 404/501，与随机控制路径**同一兜底响应**；真实路由无凭据分别回 403/401。
3. 用一条 `record_fact`/`report_finding` 承载上面两组证据，再 `prove_goal(reason="【负向结论/不适用关闭】…源码+运行双否定")`。
   #735 实测：planner 用两条负向证据关闭「会话固定」「密码重置」，任务当场 done，且没有伪造证据。

## 判完成即停（收尾纪律）
- `prove_goal` 返回「所有目标均已达成」的**同一秒**停手：不要 `add_intent`、不要派/留 worker。
  仍在跑的 worker 会被系统中断在模型输出阶段（#735 worker 7138 已跑 9 轮/1m57s、证据全拿到，因中断而「未完成」）。
- 要深挖的东西 = 下一个任务；同一任务里追加意图的收益远低于中断损失。

## 环境纪律（PowerShell 后端）
- Bash 工具落 PowerShell：`export PATH=` / `ls -la` / `&&` / heredoc 全部不可用，一次即改语法。
- **`2>nul` / `>nul` 必错**（#665 实测）：报 `out-file : FileStream was asked to open a device that was not a file. For support for devices like 'com1:' or 'lpt1:'` —— PowerShell 不认 cmd 的 `nul` 设备名。丢 stderr 用 `2>$null` 或不重定向；`cd /d D:\...` 同样必错，用 `cd D:\...` 或 `Set-Location`（仅单条命令内有效）。
- **经 `powershell -NoProfile -Command "...$_..."` 包一层时 `$_` / `$x` 会被外层吞掉**（实测 `Where-Object { $_.FullName -like ... }` 报 `.FullName : 无法识别`）。列目录/找文件优先用 LS / Glob 工具，不要绕 shell 管道；确实要在命令里操作对象时用 `Select-Object -ExpandProperty Name` 之类不写 `$_` 的写法。
- 文件 IO 一律**绝对路径**。`cd` 只在同一条 Bash 调用内成立，跨调用/worker 场景失效 —— 不要依赖。
- ≥3 行 Python 直接 Write 到 `.py` 再执行，禁止先试 `python -c`。
- 含 `$`、反引号、中文的**落盘/多行 Python**：用 Write 工具，或 PowerShell **单引号** here-string `@'...'@ | python -`（单引号不展开，`$` 原样；实测 PS 5.1 可用）。**双引号 `@"..."@` 会展开变量，禁用**。

## 脚本自身故障 ≠ 目标故障（#786 复现，先自证再归因）
症状看起来都像「目标接口坏了 / 服务端返回坏数据」，实际是宿主环境。命中任一条，先修环境，不要改请求代码：
| 现象 | 真因 / 修法 |
|---|---|
| `python C:\temp\x.py` 一启动就 Traceback，栈里出现标准库模块名 | 脚本目录进 `sys.path[0]`，同目录残留 `enum.py`/`types.py`/`json.py`/`http.py`/`socket.py`/`code.py`/`token.py` 等把它顶掉 → 改用专用子目录 + 前缀名（`C:\Windows\Temp\pt\r2.py`），把同一脚本搬到干净目录重跑即确诊 |
| `print(中文)` 报 `UnicodeEncodeError: 'gbk' codec` 或输出 `鎹㈡紡` | GBK 控制台：改为 `open(r"...\out.txt","w",encoding="utf-8").write(txt)`，再 `Get-Content -Encoding UTF8 out.txt`；`chcp 65001` 只管控制台，不管 `Get-Content` 的解码 |
| `Get-Content <utf8源码>` grep 出乱码、像「源码被篡改」 | 默认按 ANSI/GBK 解码 → 加 `-Encoding UTF8`，或直接用 Read/Grep 工具 |
| `curl.exe ... > x.json` 后 `json.load` 报 `char 0` | PS 重定向写成 UTF-16 BOM → 用 Python 自己落盘 |

纪律：见到 Traceback/乱码，先写一个只 `print("ok")` 的同目录脚本自证能跑，再发真实请求；
否则会把环境故障写成「端点无响应」的阴性结论。同一命令失败 2 次就换目录/换名/换输出通道。

## 工具调用没回执 ≠ 已落账；分不清哪个 worker 是自己（#786）
- **`model_error` 打断的那次调用等于没发生**：work#7 的 `record_fact` 在模型输出阶段被 `model_error` 掐断，
  事实根本没落账（后续 `node_detail` 查无此 id）。规则：任何写操作（`record_fact`/`report_finding`/`prove_goal`）
  没有拿到返回 id 就必须**重发一次**，不要凭「我记得我写过」继续。
- **分段落账，最小可验收单元一凑齐就报（#794 实测，代价 = 整轮重做）**：第 1 轮第 3 条命令已拿到
  `-check` rc=0 + 独立复算一致，但想「等静态地址也拿到再一起 report」，结果最后一次意图撞 `model_error`
  → 零 finding 落账；第 2 轮 `list_facts` 只剩 origin，目录侦察/读源码/复验/keygen/反汇编全部重做。
  规则：**验收三件套（key + 正例 rc=0 + 反例 rc=1）一并齐，立刻 `report_finding` + `prove_goal`**；
  后续深挖另发一条 finding 再 prove。判据：只要手里有「机器可判定的通过/不通过」，就不允许再攒。
  佐证：最终 finding 里把 `funcnametab` 的 nameOff（0x1012xx）当成了函数 RVA（0xB2xxx）——**报证据只用本轮自己打印的数**。
- **识别「我自己」**：`get_worker_output(<自己的 intent>)` 往往回「该 work 尚无任何输出」，
  `search_findings`/搜索类工具也会**排除自己的步骤**。所以「某意图无任何输出」只说明它没有独立产出，
  不代表它死了 —— 先看自己 cwd 末段 `i<intent>`、或看平台上正在跑的意图里哪个与自己步骤时间线一致，
  别为「找到自己」再烧几轮 trace 查询。
- **同任务两条意图做同一件事 = 必然重复**：本轮 8352/8353 都跑了 `/media` 矩阵，8352 死于 `model_error`，
  最后同一洞的分析被写了两遍。窄范围单点验收只派 1 条意图（或 planner 自己 2-3 轮做完）；
  确需并行时在意图文本里写死「端点 + 参数名 + 档位 + 已验证载荷」，并明确分工（谁做基线、谁做变体矩阵）。

## 连续 model_error：成功轮次是稀缺资源（#936 实测）
形态：R0–R4 连续 5 轮 `model_error`（传输层），**零工具调用**；R5 唯一成功轮次只发了两次裸串 `list_assets`
（`dsl:"8890"` / `dsl:"127.0.0.1"`，必回 `count:0`），随后暂停 → 超时、0 finding。

规则：
1. 一旦出现 `model_error`，下一个成功轮次的**第一条调用必须落在能产出可验收证据的动作**（目标 HTTP 三连 / 样本实测 / 读源码），
   不要花在资产库、scope、goal 追加。
2. 每个成功轮次结束前，手里已有的证据立刻 `report_finding` / `record_fact` 落账；`model_error` 会吞掉未落账的结论。
3. 辅助查询（资产库/历史检索）一次不中即永久放弃，剩余轮次全给目标。
4. 已进入 timeout 收尾轮时不要再重新规划，按已知技能的最短闭环直接发一发。

## 何时放宽
任务本身是多阶段渗透/多目标（非单样本算法还原）时，goal 可到 3-4 条，但仍保持一次 set_goals 建完，不追加。
