# ARTEX 本地部署记录

部署时间：2026-10-23
部署目录：`D:\Artex`（原 `D:\Artex`，2026-10-23 因逆向工具链不支持非 ASCII 路径而迁移）
访问地址：**http://127.0.0.1:8787** （首次进入 `/setup` 设置管理员密码）

> ⚠️ **部署目录必须是纯 ASCII 路径。** radare2 等逆向工具在 Windows 上遇到 `D:\逆向\...`
> 会直接报 `Cannot open file`（与 chcp/编码无关，是工具本身的限制）。
> 这也是当初 D 盘根目录出现 `閫嗗悜` 这类乱码目录的同一根源。

## 1. 组件与版本

| 组件 | 版本 / 位置 | 说明 |
| --- | --- | --- |
| ARTEX | v0.3.15-learn.3 (windows/amd64, go1.26.3) | 基于官方 0.3.15 源码本地编译，新增「课后自主学习」（见 §7.5）；原版备份 `artex.exe.bak` |
| 主程序 | `D:\Artex\artex.exe` | 单二进制，前端已用 `go:embed` 内嵌（编译需 `-tags embedui`） |
| 数据库 | PostgreSQL 17.2 (EDB 免安装版) | `D:\Artex\pg\pgsql` |
| 数据目录 | `D:\Artex\pg\cluster` | 已 initdb 并从 stage 目录搬移 |
| 应用数据 | `D:\Artex\data` | SQLite 存储等，`-data` 指定 |
| 技能目录 | `D:\Artex\skills` | api-recon / playwright-cli / scopesentry / **re-triage**（新增，逆向研判） |
| 运行日志 | `D:\Artex\runlogs` | `artex.log` / `artex.out.log` / `artex.err.log` |
| 逆向工具链 | `D:\Artex\tools` | 见 §7.6 |

端口：`8787` 前端+API（同源 SSE）、`8788` 流量录制代理、`5432` PostgreSQL（仅 127.0.0.1）。

## 2. 访问方式

- 浏览器打开 http://127.0.0.1:8787 → 首次会跳 `/setup` 设置管理员密码。
- 健康检查：`GET /api/health` → `{"ok":true,"service":"artex","version":"v0.3.15-learn.3"}`
- 账号初始化状态：`GET /api/auth/status` → `{"initialized":false}`

## 3. 进程管理

两条 Windows 计划任务负责自启与守护：

| 任务名 | 触发 | 运行账户 | 作用 |
| --- | --- | --- | --- |
| `ARTEX-pg` | 系统启动 | `pgdba`（密码登录） | `pg\pg_ctl_task.cmd start` |
| `ARTEX` | 用户登录 | `Administrator`（最高权限） | 首次登录后启动 |

手动操作：

```bat
schtasks /Run  /TN "ARTEX"
schtasks /End  /TN "ARTEX"
schtasks /Run  /TN "ARTEX-pg"
schtasks /End  /TN "ARTEX-pg"      :: 停止需在 pgdba 上下文跑 pg_ctl，见下
```

停止数据库（以 pgdba 身份执行）：

```bat
"D:\Artex\pg\pg_ctl_task.cmd" stop
```

`start-artex.cmd` 是看护脚本：等 `pg_isready` 通过后拉起 `artex.exe`，异常退出 5 秒后重启；退出码 75 表示页面点了「一键更新」，立即重启换装；0 表示正常停止。

### 手动启停：`artex-ctl.cmd`

```bat
cd /d D:\Artex
artex-ctl.cmd status      :: 看进程 / 端口 / 数据库 / 健康 / 谁在守护
artex-ctl.cmd start       :: 启动并等到 /api/health 通过才返回
artex-ctl.cmd stop        :: 停止服务（不动数据库）
artex-ctl.cmd restart     :: 停完等端口释放再起
artex-ctl.cmd log         :: 跟读错误日志
```

与计划任务的分工：`artex-ctl.cmd` 供手动运维，**进程死了不会自动重启**；`start-artex.cmd` 是任务用的看护循环，会无限重启。两者不能同时用——脚本会检测到看护循环并拒绝启动，避免两个进程抢 8787 端口后陷入无限重试。

脚本会自己等 PostgreSQL（必要时 `schtasks /Run /TN "ARTEX-pg"`），并用 `/D` 显式设置工作目录——`config.json` 是按当前工作目录解析的，从别处启动会静默读不到配置。

> 实现上有两个坑，改这个脚本时别踩回去：
> 1. **不要用 batch 往临时脚本里 echo 中文路径**。cmd 按 OEM 代码页写文件，`D:\逆向` 会变成 `D:\閫嗗悜`，路径比对永远不命中（也正是最初 D 盘根目录多出乱码目录的原因）。脚本改为通过环境变量 `ARTEX_ROOT` 把路径交给 PowerShell。
> 2. **延迟展开模式下 `!` 会吞字符**，`echo [!]` 输出成 `[]`，必须写 `^^!`。同理重定向符 `>` 要写成 `^>`。

## 4. 配置

`config.json`：

```json
{
  "database": { "host": "127.0.0.1", "port": 5432, "user": "artex",
                "password": "artex_local_2026", "dbname": "artex", "sslmode": "disable" },
  "skill_dir": "D:/Artex/skills"
}
```

凭据（**建议首次登录后修改**）：

- 应用库：`artex` / `artex_local_2026`，库 `artex`（UTF8）
- 超管：`postgres` / 见 `pg\pwfile.txt`
- 服务账户：`pgdba` / `Pgdba_Art3x#26`（非管理员，仅用于跑 PostgreSQL）

LLM 未配置。三种方式任选：

1. UI：登录后「LLM 配置」页填写；
2. 环境变量（会被 `ARTEX` 任务继承，需重登或重启任务）：
   `ANTHROPIC_API_KEY` / `OPENAI_API_KEY`，可选 `ARTEX_LLM_PROVIDER`、`ARTEX_LLM_MODEL`、`ARTEX_LLM_BASE_URL`、`ARTEX_LLM_PROXY`；
3. 在 `start-artex.cmd` 里 `set` 相应变量后重启任务。

## 5. 数据库初始化（如需重建）

```bat
:: 1) 以 pgdba 身份初始化集群（Windows 的 postgres.exe 拒绝在管理员令牌下运行）
schtasks /Run /TN "ARTEX-pg"            :: 先确保没在跑
"D:\Artex\pg\pg_bootstrap.cmd"     :: 需在 pgdba 上下文执行
:: 2) 建角色与库
"D:\Artex\pg\pg_mkdb.cmd"
```

已执行结果：集群编码 UTF8、locale C；`artex` 库为 `UTF8 / C`，51 张表由 `artex` 启动时幂等建好；中文读写往返验证通过（`中文测试 Art3x` = 18 bytes）。

## 6. 本次部署中遇到并解决的问题

1. **本机没有 git / Docker / Go** → 用 GitHub codeload 拉源码归档 + 官方 Release 二进制，避免整套工具链。
2. **PostgreSQL Windows 版 initdb 在本机报 `FATAL: invalid byte sequence for encoding "UTF8": 0xc4 0xe6`**
   - 已定位到 `postgres.exe` 的 `report_invalid_encoding` 断言（16.4 与 17.2 均复现，与语言/代码页/UTF-8 beta 开关无关）；
   - 结论：本机 Windows 运行时下服务端 UTF-8 转换路径不可靠；
   - 处理：集群用 `-E SQL_ASCII --locale=C` 初始化，应用库 `artex` 单独用 `TEMPLATE template0 ENCODING 'UTF8'` 创建 —— 应用侧仍是完整 UTF-8，已验证。
3. **`postgres.exe` 拒绝在管理员令牌下运行** → 新建非管理员本地账户 `pgdba`，授予 `SeServiceLogonRight`，用计划任务在其上下文中执行 initdb / pg_ctl / createdb。
4. **本机任务计划器无法运行 PowerShell 启动器**（`cmd` 可以）→ 守护脚本改用 `start-artex.cmd` 批处理实现。
5. **`Expand-Archive` 解 21000+ 条目的大 zip 会中断** → 改用 .NET `ZipFile::ExtractToDirectory`。

## 7. 升级 / 卸载

- 升级：停 `ARTEX` 任务 → 下载新 Release zip 解压，覆盖 `artex.exe` 与 `skills\`（保留 `config.json`、`data\`、`pg\cluster`）→ 启动任务。数据库迁移在启动时自动执行。
- 页面一键更新：Docker 部署不可用，本地二进制可用（版本号非 `dev`）。
- 卸载：停并删除两个任务 → 删除 `D:\Artex` → `net user pgdba /delete`。

## 7.5 本地增强版：课后自主学习（v0.3.15-learn.3）

> 官方 0.3.15 没有任何任务后学习能力。本节是本机自建的功能，源码在本目录（`server/mission_learning.go`、`server/memory_store.go`、`agent/learner.go`），二进制为 `artex.exe`（版本串 `v0.3.15-learn.3`）。**因此本目录不能用上游 Release 的 artex.exe 直接覆盖**，否则该功能丢失；回滚点见 `artex.exe.bak`（原版 0.3.15）。

### 自主开关：界面上的两个按钮（v0.3.16-learn.6 起）

自主学习与自主进化**是两个独立开关**，按钮在 **系统 → 学习中心** 页首（`/system/learning`），不再需要调 API。

| 开关 | settings 键 | 默认 | 管什么 |
|---|---|---|---|
| 自主学习 | `autolearn_enabled` | 关 | 空闲时自己排课、跑课、评分 |
| 自主进化 | `evolve_enabled` | **关** | 判定「漏洞类型空间饱和」后自动把靶场难度升一档 |

设计要点（改之前先读）：

- **必须先独立**。原来 `evolveTick` 只看 `autoLearnEnabled()`，等于「开了自主学习就永远开着进化」，想留自学、只停自动升档做不到。进化改的是靶场契约，会打扰正在跑的任务，必须能单独关。
- **进化默认关**。升档属于「会改变行为」的动作，让操作者显式按开，而不是升级后静默自启。读库失败也返回 false——存储故障不该变成「靶场自己乱升」。
- **关掉不等于降档**。关进化只停「以后不再自动升」，当前 `evolve_range_level` 原样保留。降档是另一个明确动作，不该被一个勾选悄悄带走。
- **文案不能自相矛盾**。开/关两个分支都要改写 `evolve_last_decision`：开启写「已开启，等待下一次决策」，否则会出现「开关是开的、说明写着已关闭」。
- 界面状态从 `GET /api/autolearn` 的 `state` 一次拿全（`enabled` / `evolve_enabled` / `range_level` / `evolve_max_level` / `evolve_last_decision`），避免两次请求造成开关与课程表错位。
- `evolveStateOf()` 用 `sync.Once` 懒创建：这个状态现在既被后台 tick 写、也被 HTTP 读，裸 `if nil { new }` 是数据竞争。

### 工作方式

1. 任务进入终态（`done` / `failed` / `timeout`）时，`Manager.SetTaskStatusGuarded` 这个唯一收口点会回调 `maybeReviewMission`。
2. 复盘在**后台 goroutine** 跑：失败只写日志，绝不影响任务状态、不阻塞引擎。
3. 复用一个内置 Agent `learner`（课后复盘，默认启用）读取任务摘要（目标 / 已确认漏洞 / 执行轨迹，上限 24000 字符）。
4. learner 只能用知识沉淀类工具，**拿不到任何攻击工具**，所以复盘不可能发起新扫描：
   - `RecordMemory` / `RecallMemory` —— 长期记忆读写
   - `create_skill` / `update_skill_file` —— 把可复用方法论固化成技能
   - `record_mission_lesson` —— 结构化结论落库
5. 记忆（`data\memory\*.md` + `MEMORY.md` 索引）跨任务共享；**新会话第一轮**会按话题自动召回相关记忆并注入，后续轮次不重复注入。

### 幂等与并发

- 每个任务只会复盘一次：`settings` 表 `mission_learning_done:<taskID>` 水位。
- 先用 `claimLesson` 原子占位（`claimed`），再花 LLM 调用；两个终态写入者并发时只有一个能占位成功。
- learner 被停用 → 静默跳过且**不写水位**，重新启用后仍会补跑。
- 未配置 LLM → 跳过并记日志，不占水位。

### 新增页面与接口

- 页面：**系统 → 学习中心**（`/system/learning`），两个标签页：`复盘结论`、`长期记忆`。
- 接口（需登录）：`GET /api/lessons?limit=50`、`GET /api/lessons/{task_id}`、`GET /api/memory`。

### 中文记忆检索

norma 自带的分词只认 `[a-z0-9_]+`，纯中文查询会被切成空 token 而永远召回不到。`server/memory_store.go` 加了汉字 bigram 分词（单字保留），中英文都能命中，有测试覆盖（`TestMemoryRelevantCJK`）。

### 自己重新编译

```powershell
$env:GOROOT='D:\Artex\.toolchain\go'; $env:PATH="$env:GOROOT\bin;$env:PATH"
$env:GOPATH='D:\Artex\.gopath'; $env:GOCACHE='D:\Artex\.gocache'
$env:GOFLAGS='-mod=mod'; $env:CGO_ENABLED='0'
cd D:\Artex
go build -tags embedui -trimpath -ldflags "-s -w -X main.version=v0.3.16-learn.4" -o artex.exe ./cmd/artex
```

`-tags embedui` 必须带：不带它编出来的二进制**没有前端**，打开 8803 只会看到一行
「前端未内嵌到此二进制（开发用 next dev；发布用 -tags embedui 构建）」。

这个坑踩过一次，而且**不会报错**：编译照样成功、`/api/health` 照样返回 200，
只有用浏览器打开首页才发现是空白页。所以判断「这次构建对不对」不要只看编译和
健康检查，必须实际看一眼首页：

```powershell
# 正确：返回 HTML，标题是「ARTEX — 自主渗透测试控制台」
# 错误：返回「前端未内嵌到此二进制…」
(Invoke-WebRequest http://127.0.0.1:8803/).Content.Substring(0,200)
```

体积也能作为旁证：带前端约 40MB（`-s -w` 后），不带约 34MB。

前端有改动时先重新导出再编译：

```powershell
cd D:\Artex\web
$env:NEXT_EXPORT='1'; npx next build          # 注意：npm run build:static 的 VAR=1 是 Unix 语法，在 cmd 下不生效
Remove-Item ..\server\webui\dist\* -Recurse -Force
Copy-Item out\* ..\server\webui\dist -Recurse -Force
```

测试（需要 `artex_test` 库）：

```powershell
$env:ARTEX_PG_DSN='postgres://artex:artex_local_2026@127.0.0.1:5432/artex_test?sslmode=disable'
go test ./server/ -run 'ReviewMission|Memory|Lesson|Learner' -count=1 -v
```

> 归零测试库：以超级用户 `postgres`（密码 `postgres_Art3x_2026`）执行
> `DROP DATABASE IF EXISTS artex_test WITH (FORCE)` + `CREATE DATABASE artex_test OWNER artex ENCODING 'UTF8' TEMPLATE template0`。
> 注意每个测试跑完必须把 `agents` 里 learner 恢复为 `enabled=true`，否则后续复盘测试会静默跳过。

### 已知的上游测试失败（非本次改动引入）

`./server` 全量跑有 7 个失败，与未改动的上游基线逐条一致：`TestExecPython`、`TestFindingTrafficAPIAndExport`、`TestFindingTrafficArchiveV3RoundTripAndRetry`、`TestFindingTrafficUTF8SegmentsAndInheritedWrites`、`TestFindingWorkflowAutoHintToPlannerAndSetting`、`TestFindingWorkflowReporterBindsBeforeWritingReport`、`TestSkillRelPath`。对比基线副本在 `.baseline\ARTEX-main`（确认无回归后可删）。


## 7.6 逆向工具链（2026-10-23 新增，全部实测通过）

全部装在 `D:\Artex\tools`，不污染系统 PATH。ARTEX 的 agent 通过 `re-triage` 技能调用。

| 工具 | 版本 | 路径 | 实测 |
| --- | --- | --- | --- |
| radare2 | 6.2.4 | `tools\radare2-6.2.4-w64\bin` | rabin2 识别 PE32+/x86-64 正常 |
| capa | 10.0.0 | `tools\capa\capa.exe` | 25KB 样本 24s，输出 ATT&CK |
| FLOSS | 3.2.0 | `tools\floss\floss.exe` | 字符串/解混淆正常 |
| Ghidra | 12.2 | `tools\ghidra\ghidra_12.2_PUBLIC` | headless 分析成功，8s/25KB |
| JDK | 25.0.4.1 | `tools\jdk25` | **Ghidra 12.2 强制要求 25+** |
| JDK | 21.0.12.1 | `tools\jdk` | 其他 Java 工具用 |
| PyGhidra | 3.2.0 | pip | 反编译出伪代码正常 |

Python 包（装在系统 Python 3.13）：`pefile` `pyelftools` `capstone` `lief` `angr 10.0.5` `frida 17.24.3` `r2pipe` `yara-python` `unicorn 2.1.4` `pyghidra`。

### 用法

```bat
:: 第一步永远是测绘（结构化、省 token，不会倒几十 MB 字符串）
python D:\Artex\skills\re-triage\scripts\re_triage.py <样本>

:: 反编译指定函数拿伪代码
python D:\Artex\skills\re-triage\scripts\gh_decompile.py <样本> <函数名关键词> --max 2

:: Ghidra 批量导入分析（注意：必须走这个 wrapper，它设好了 JAVA_HOME）
D:\Artex\tools\ghidra-headless.cmd D:\Artex\tools\ghidra-projects Proj -import <样本> -overwrite
```

### 踩坑记录（改环境前必读）

1. **目录必须纯 ASCII**。radare2 遇非 ASCII 路径直接 `Cannot open file`，换 chcp 也无效——这是工具自身限制。样本在中文目录时先复制到 `D:\Artex\work\`。
2. **Ghidra 12.2 只认 JDK 25+**。用 JDK 21 会报 `JDK 25+ (64-bit) could not be found`。`ghidra-headless.cmd` 已内置 JDK 25 的 `JAVA_HOME`。
3. **调 Ghidra 必须用参数数组**（`Start-Process -ArgumentList @(...)`）。用 `cmd /c "路径 参数"` 字符串拼接会因引号嵌套丢失 `%*`，症状是打印用法说明或 `> was unexpected at this time`——曾误判为 JDK 版本问题，浪费不少时间。
4. **Ghidra 内置 `.py` 脚本需 PyGhidra 模式**，默认 Jython 会报 `Python is not available`。直接用 `gh_decompile.py`，不要写 Ghidra 目录下的 .py。
5. **capa 有体积门槛**：25KB ≈ 24 秒，38MB 的 Go 程序跑 10 分钟仍未完。**> 3MB 不直接跑 capa**，先看测绘结果是否为 Go/Rust 静态链接（`.symtab` 节 + `Go build ID`），这类样本看导入表和热字符串更快。
6. **Python 解释器曾被指向 MS Store 存根**。ARTEX 自动探测到 `WindowsApps\python3.exe`（0 字节占位），导致所有 script 类自定义工具静默失败。已改为真实路径，见 `settings.python_interpreter`。

### Skill 生效方式

`skill.LoadDir(skillDir)` 每次组装工具时扫盘，**新增 SKILL.md 无需重启**即被识别。可见性由 `agent_skill_visibility` 表控制。

## 8. 未验证项

- 未做重启后的冷启动验证（任务已设开机/登录触发，但本机未重启）。
- **课后复盘已用脚本化 provider 端到端验证**（`TestReviewMissionEndToEnd`：真的调用工具、真的写记忆、真的落库、真的置水位），但**尚未用真实 LLM 跑过一次完整复盘的实测**——需要先在 系统 → LLM 配置 里配好并激活，再让任意任务自然跑到终态，然后看日志出现 `[learner] 任务 <id> 复盘完成,会话 #<conv>`，并在 系统 → 学习中心 看到结论。
- 8788 流量代理仅确认监听，未做实际抓包验证。
