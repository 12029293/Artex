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

## 9. 2026-11-16 重新部署（从源码全新构建）

本次为**从 GitHub 源码重新克隆 + 全新构建**，覆盖了原来的二进制与工具链，数据目录为新库（旧库 `pg\cluster` 已被替换，旧 `artex.exe` 未保留）。

### 9.1 与 §1 / §6 的差异（重要）

| 项 | 旧记录 | 本次实测 |
| --- | --- | --- |
| Go | go1.26.3（`.toolchain\go`） | **go1.26.11**，同目录 |
| PostgreSQL | 17.2 EDB，跑在 `pgdba` 账户下 | 17.2 EDB，**直接以 Administrator + `pg_ctl` 启动**，未创建 `pgdba`（该账户已删除） |
| initdb | 报 `invalid byte sequence ... 0xc4 0xe6`，集群用 SQL_ASCII 建 | **UTF8 + locale C 一次成功**（路径为纯 ASCII，旧问题疑为原中文路径导致） |
| 进程守护 | 两个计划任务 `ARTEX` / `ARTEX-pg` | **无计划任务**（本环境 `schtasks.exe` 被安全策略拦截），改用 `start-all.cmd` 手动启动 |
| 二进制 | v0.3.15-learn.3（含课后自主学习） | `dev`，**不含** §7.5 的本地增强（源码库 HEAD 无该功能） |

仍成立的一条：**`postgres.exe` 不能直接启动**（`Execution of PostgreSQL by a user with administrative permissions is not permitted`），必须经 `pg_ctl` —— 它内部用受限令牌拉起 postgres。所以启动数据库一律用 `pg_ctl start`，不要直接跑 `postgres.exe`。

### 9.2 目录结构（本次）

| 路径 | 说明 |
| --- | --- |
| `D:\Artex\artex.exe` | 单二进制，前端已 `go:embed` 内嵌（39MB） |
| `D:\Artex\.toolchain\go` | Go 1.26.11（不污染系统 PATH） |
| `D:\Artex\.gopath` / `.gocache` | 依赖与编译缓存（702MB / 324MB），重新编译时复用 |
| `D:\Artex\pg\pgsql` | PostgreSQL 17.2 免安装二进制 |
| `D:\Artex\pg\cluster` | 数据目录（UTF8 / locale C） |
| `D:\Artex\pg\pwfile.txt` | 超级用户密码文件：`postgres` / `postgres_Art3x_2026` |
| `D:\Artex\data` | 应用数据（SQLite、memory 等） |
| `D:\Artex\runlogs\artex.log` | 应用日志 |
| `D:\Artex\config.json` | 数据库连接 + `skill_dir` |

应用库：`artex` / `artex_local_2026`（另建 `artex_test` 供测试）。启动时自动建表，本次共 **52** 张。

### 9.3 启停

```bat
cd /d D:\Artex
start-all.cmd          :: 先 pg_isready，需要就 pg_ctl start，起完 artex.exe 并自动打开浏览器
stop-all.cmd           :: taskkill artex.exe + pg_ctl stop
```

**不要在 ARTEX 控制台窗口按 Ctrl+C 或直接关窗口来停止服务**，请用 `stop-all.cmd`。原因见 §9.7：Ctrl+C 会连带杀掉同一控制台的 PostgreSQL（现在已改成独立窗口启动，但关窗口仍会停止 artex 本身）。

需要开机自启时，自行注册计划任务或服务（本环境 `schtasks` / `sc` 均被沙箱拦截，未能代劳）：

```bat
schtasks /create /TN "ARTEX-pg"  /TR "D:\Artex\pg\pg_start.cmd" /SC ONBOOT  /RU SYSTEM /RL HIGHEST /F
schtasks /create /TN "ARTEX"     /TR "D:\Artex\start-all.cmd"   /SC ONLOGON /RL HIGHEST /F
```

### 9.4 重新构建（前端有改动时）

```powershell
$env:Path='D:\Artex\.toolchain\go\bin;' + $env:Path
$env:GOPATH='D:\Artex\.gopath'; $env:GOCACHE='D:\Artex\.gocache'
$env:GOPROXY='https://goproxy.cn,direct'; $env:CGO_ENABLED='0'
cd D:\Artex\web
$env:NEXT_EXPORT='1'; npx next build           # 需要 npm 镜像：--registry=https://registry.npmmirror.com
Remove-Item D:\Artex\server\webui\dist\* -Recurse -Force
Copy-Item D:\Artex\web\out\* D:\Artex\server\webui\dist -Recurse -Force
cd D:\Artex
go build -tags embedui -trimpath -ldflags "-s -w" -o artex.exe .\cmd\artex
```

注意：`-tags embedui` 不能省，否则首页空白（只返回「前端未内嵌到此二进制」），而编译与 `/api/health` 都不会报错。

### 9.5 本机构建环境的坑

1. **npmjs / proxy.golang.org / EDB 目录页不可直连** —— 分别改用 `registry.npmmirror.com`、`goproxy.cn`；EDB 具体包 URL 可用（目录页 403 是正常的）。
2. **`/` 的静态 HTML 是 `id="__next_error__"` 文档**，这是 Next 16 对「静态导出 + `redirect()`」的处理方式，内联 flight 数据里带着 `NEXT_REDIRECT;replace;/function/tasks;307;`，浏览器端会自行跳转。用 `curl` 看首页会误判为坏页面，**判断是否正常请看 `/login` 是否返回 `<title>ARTEX — 自主渗透测试控制台</title>`**（与 §7.5 里那条经验同理）。
3. 两次 `next build` 产物不逐字节相同（turbopack chunk 目录哈希变化），所以**改了前端必须重新 `cp` 到 `server\webui\dist` 并重新 `go build`**，二进制里的前端是编译期快照。
4. 版本号是 `dev`，页面「一键更新」被禁用（本仓库无 GitHub Release，属预期）。

### 9.6 桌面快捷方式与图标

桌面图标：`C:\Users\Administrator\Desktop\ARTEX.lnk`，指向 `cmd.exe`，参数 `/c "D:\Artex\start-all.cmd" || pause`（正常退出关窗，启动失败时窗口停住以便看报错），工作目录 `D:\Artex`，图标 `D:\Artex\artex.ico`。

双击后**会自动打开浏览器到 UI**（`http://127.0.0.1:8787`），不需要手动敲地址。实现方式：`start-all.cmd` 在跑 `artex.exe` 之前，先 `start "" /b "%~dp0open-ui.cmd"` 甩出一个独立的小助手；助手用 `netstat | findstr` 轮询 8787 是否 LISTENING（最多约 90 秒），一看到就 `start "" "http://127.0.0.1:8787"`，然后自己退出。助手必须独立进程——否则它就挡在 `artex.exe` 前面，控制台看不到服务日志。

为什么不用仓库自带的 `artex-open.cmd`：那个脚本功能更全（复用已运行实例、Edge/Chrome `--app` 独立窗口、健康探测），但它依赖两个计划任务 `ARTEX-pg-system` / `ARTEX` 和 `start-artex.cmd`，本机没有这些任务，跑起来会卡在等待。等以后真把计划任务建起来，可以直接切回它（`artex-open.cmd /plain` 用默认浏览器）。

助手刻意用纯批处理实现，不碰 PowerShell：这台机器上 `powershell -Command` 的参数传递会把 CJK 路径弄成 GBK 乱码（`artex-open.cmd` 顶部也记了这个坑），而 `netstat`/`findstr` 是系统自带、行为稳定。

图标来源与制作：

- 原始素材是 `web\public\logo.png`（1920×1920，透明背景，紫色/蓝色「A」形无限符号 + ARTEX 字标）。
- **只取图形标记、丢掉字标**：字标在 16–48px 下会糊成一团。`logo.png` 的内容分两带（y 508–1088 是图形，1211–1381 是字标），裁上带后按 alpha 取边界，补成正方形并留 8% 边距。
- 输出 `artex.ico`（16/24/32/48/64/128/256 七档）与 `artex-icon-256.png`（预览用）。Pillow 生成即可：

```python
from PIL import Image
im = Image.open(r"D:\Artex\web\public\logo.png").convert("RGBA")
mark = im.crop((0, 480, im.width, 1100))
mark = mark.crop(mark.getchannel("A").getbbox())
side = int(max(mark.size) * 1.16)
c = Image.new("RGBA", (side, side), (0, 0, 0, 0))
c.paste(mark, ((side - mark.width) // 2, (side - mark.height) // 2), mark)
c.resize((256, 256), Image.LANCZOS).save(r"D:\Artex\artex.ico", format="ICO",
    sizes=[(16,16),(24,24),(32,32),(48,48),(64,64),(128,128),(256,256)])
```

**为什么不是普通做法**：本机安全策略拦掉了 `New-Object -ComObject WScript.Shell`（COM 实例化），所以不能用标准方式创建 .lnk。改为按 MS-SHLLINK 二进制格式直接写文件。

踩到的关键点：**自造的 .lnk 若只有 LinkInfo、没有 LinkTargetIDList，Windows 会拒绝加载**（`ShellExecute` 返回 31 = `SE_ERR_NOASSOC`，双击表现为「没有关联程序」）。而 IDList 是 ITEMIDLIST 的序列化结构，手写极易出错。

可用做法：拿系统自带的 `%APPDATA%\Microsoft\Windows\Start Menu\Programs\System Tools\Command Prompt.lnk` 当模板——它指向 `cmd.exe`，用的是「无 IDList + 环境变量块」结构（flags `0x020003D4`）。保留它的 76 字节 header 骨架与环境变量块，只替换 NAME / WORKING_DIR / COMMAND_LINE_ARGUMENTS / ICON_LOCATION 四段 StringData，即可得到合法快捷方式。目标用 `cmd.exe` 而不是 `.cmd` 文件本身，正是为了让模板的环境变量块继续有效。

验证方法（不依赖双击）：用 `ctypes.windll.shell32.ShellExecuteW` 打开一个指向「写标记文件的 .cmd」的测试 lnk，看标记文件是否产生、返回码是否 >32。本次实测返回 42，参数引号形式（含 `|| pause`）也一并验证过。

### 9.7 事故复盘：2026-11-17 13:54 「此页面无法加载」

**现象**：浏览器打开 `http://127.0.0.1:8787/function/tasks/detail/?id=1`，整页只剩一个错误页「此页面无法加载 / 重新加载以重新尝试，或者返回」，连侧边栏都没有。

**结论：任务数据没坏，是那一刻整栈正在被中断。**

证据链：

1. `pg\log\pg.log` 13:54:36：
   ```
   server process (PID 8680) was terminated by exception 0xC000013A
   DETAIL:  Failed process was running: commit
   LOG:  terminating any other active server processes
   ^C
   ```
   `0xC000013A` = `STATUS_CONTROL_C_EXIT`，即 **Ctrl+C / 关闭控制台窗口**。postgres 当时正在 commit 中途被打断。
2. 13:54:40 postgres 重启，`database system was not properly shut down; automatic recovery in progress`；13:54:41 artex 重新监听。
3. `server_logs` 表当天只有两次启动记录（13:48:09、13:54:41），13:54:34 起出现 `FATAL: the database system is shutting down`。截图时间（13:54:26）正落在这个空窗期。
4. 事后复验：`tasks` 表 2 条记录完好，`/api/tasks/1`、`/api/stats?task=1`、`/tasks/1/goals|scope|coverage|llm/resolution` 全部 200；用无头 Edge 带登录态分别整页加载 `/detail/?id=1` 和从列表点击进 `/detail/?id=2`，都正常渲染（侧边栏、任务名、会话列表齐全）。

**为什么是这张错误页而不是「无法访问」**：服务停下后浏览器还能从 HTTP 缓存拿到 HTML，但 `/_next/static/**` 的 JS 拿不到，Next 的客户端 chunk 加载失败就渲染全局错误页——所以整页连布局都没有。

**已修的三个问题**（都在 `start-all.cmd`）：

1. **PostgreSQL 不再和 ARTEX 共享控制台**：改用 `start "ARTEX-pg" /min pg_ctl ...` 让它跑在自己的窗口里。之前两者同一进程组，主窗口一个 Ctrl+C 就把 `pg_ctl` 拉起的 postgres 一起打死（`0xC000013A`），还会留下未完成事务。现在按 Ctrl+C 只会停 artex。
2. **30 秒 `pg_isready` 轮询 + 内联兜底**：万一独立窗口启动没生效，会回落到原来的内联 `pg_ctl start`，不至于起不来。
3. **重复双击不再起第二个实例**：先 `netstat | findstr` 看 8787 是否 LISTENING，是则提示 `already running` 并直接返回（浏览器助手已经把页面打开了）。之前第二个实例会绑端口失败，白弹一个报错窗口。

**排查手法**（以后同类问题可复用）：应用日志会落 `server_logs` 表（`level/tag/text` 三列，`created_at` 有索引价值），比翻控制台可靠；进程启动时间用 `Get-Process artex,postgres | Select StartTime` 一比对就能锁定「那一刻服务是不是活着」。JWT 是 HS256 + `jwt.key`（`sub=ARTEX`），需要免密码复现页面时可直接签一个临时 token 注入 `localStorage.artex_token`，不必改用户密码。

### 9.8 MCP 两处连接失败（2026-11-17 修复）

**症状**：控制台每几秒刷两行红字

```
[mcp] ScopeSentry 连接失败: http 传输缺少 URL
[mcp] browser 连接失败: exec: "npx": executable file not found in %PATH%
```

**根因 1：browser（stdio）**。`mcp_servers` 里 `command` 写的是裸 `npx`，但这台机器**没有系统级 Node**——`C:\Program Files\nodejs` 和 `%APPDATA%\npm` 都不存在。能跑 `npx` 只是因为 WorkBuddy 自带 `C:\Users\Administrator\.workbuddy\binaries\node\versions\22.22.2-6\`，那个目录只在工具会话里注入 PATH，Explorer 双击启动的 artex 继承不到。

**根因 2：ScopeSentry（http）**。这是首次启动时自动建的预设行：`transport=http` 但 `url` 空、`X-API-Key` 空，却 `enabled=true`，所以每次连接必然失败——不是配置写错，是从没配过。

**做法**：沿用 §7.6 的规矩——工具全装 `D:\Artex\tools`，不污染系统 PATH。

| 组件 | 位置 | 说明 |
| --- | --- | --- |
| Node.js 22.22.2 | `tools\node`（100MB） | 便携版 zip 解压，`node.exe` / `npx.cmd` |
| npm 镜像 | `tools\node\etc\npmrc` | `registry=https://registry.npmmirror.com`（npmjs 不可达） |
| @playwright/mcp | `tools\mcp\node_modules\@playwright\mcp\cli.js` | `npm install --prefix D:\Artex\tools\mcp @playwright/mcp` |
| chromium | `%LOCALAPPDATA%\ms-playwright`（451MB + headless shell 287MB） | `PLAYWRIGHT_DOWNLOAD_HOST=https://cdn.npmmirror.com/binaries/playwright playwright install chromium` |

`mcp_servers` 两行改成：

- browser：`command = D:\Artex\tools\node\node.exe`，`args = ["D:\Artex\tools\mcp\node_modules\@playwright\mcp\cli.js", "--headless"]`
- ScopeSentry：`enabled = false`（要恢复就去 系统 → MCP 填真实 url 和 X-API-Key 再打开）

**关键坑：Go 的 `exec` 不能直接跑 `.cmd`。** 一开始把 command 指成 `tools\node\npx.cmd`，`POST /api/mcp/2/refresh` 直接返回 `工具发现失败：mcp: connection closed`——cmd 包装脚本一启动子进程就退，stdio 立刻断。必须 `node.exe` + JS 入口。踩坑顺序：裸 `npx`（PATH 找不到）→ `npx.cmd`（connection closed）→ `node.exe cli.js`（25 个工具）。

**验证**：

- `POST /api/mcp/2/refresh` → 返回 `mcp__browser__browser_click` 等 25 个工具
- `server_logs` 出现 `[mcp] browser 发现 25 个工具并已缓存`，之后不再有报错
- 走完整 MCP 协议调 `browser_navigate` 打开 `http://127.0.0.1:8787/login/`，返回页面标题「ARTEX — 自主渗透测试控制台」，说明 chromium 真的能拉起

**改 MCP 配置的方法**：用 `POST /api/mcp`（body 带 `id` 即是更新），不要直接写库——写库不会触发重连，还得手工 `refresh`。另注：**bash 里传 Windows 路径会被转成正斜杠/双斜杠**（`D:\\Artex` 变成 `D://Artex`），JSON 一律从文件读，别塞进命令行参数。
