# APK → 桌面复刻交付（算法还原 + 一致性矩阵 + 成品验收）

> 适用：授权任务为「把这个 APK 逆向出来，按它的算法复刻一个电脑版软件」。
> 典型目标：Android 工具类 App（视频/图片处理、内容发布、营销助手），业务链 = Java 业务类 + Dex2C/native + 内置 ffmpeg + 服务端签名接口。
> 不适用：只要求改包去门禁 → `deactivation-delivery.md`；只还原单个签名算法 → `../hmac-token-signing-reproduction`。
> 与 pentest 报告的区别：交付物是**能跑的软件 + 可计数的一致性矩阵**，不是漏洞条目。

## 0. 开工顺序（前 30 分钟）

1. **先翻同一目标的既有 fact / 上一版工程**。同族任务通常已经把契约（登录/卡密/签名/ffmpeg argv）观测过并落了 fact；直接读 `node_detail`，不要重测。上一版桌面工程（v5.4）的校准表、单测、冒烟脚本就是新版的脚手架。
2. **冻结基线**：原始 APK 复制一份、记 sha256，之后所有 diff 以它为准。
3. **先写矩阵再写码**（见 §2）；否则会陷入「补功能—看起来能用—再补」的循环。
4. 每个意图只改自己的目录：工程目录 + 本意图产物目录；不跨意图改文件。

## 1. 契约提取（把「行为」变成可断言的字段）

### 1.1 静态（只用来定位，不用来下结论）
```powershell
jadx -d jadx_out app.apk
apktool d -f -o unpack app.apk
```
- 加固 / Dex2C 的包：静态只能拿到壳，字段名和分支可能是空壳；**结论一律以运行期 observed 为准**。
- 静态的正经用途：找 UI 控件绑定 → 反查触发点 → 决定 hook 哪个方法。

### 1.2 离线动态环境（复刻任务的关键合规前提）
```powershell
adb reverse tcp:80 tcp:8000            # 设备 80 → 宿主机 mock
# 设备内：
# /system/etc/hosts: 业务域名 → 127.0.0.1
# iptables OUTPUT 按 app uid 仅放行 127.0.0.1
```
- 好处：**零真实外部流量**，响应完全可控（能造 `code!=0` 的负例），事后也解释得清。
- mock 只监听 127.0.0.1，日志落盘（命中记录就是证据）。

### 1.3 每条契约写全这些字段
`method | path | query 键序 | body 键序与编码 | sign 材料拼接顺序+算法 | 响应判定字段 | 命中/拒绝文案 | 有效期语义`
- 签名类：抓一条真实报文，本地按材料拼出来复算，**逐字节等于线上值**才算 confirmed；把该向量写进单测（如 213B 材料 → 32 位小写 md5）。
- 文案也要抄准：拒绝时弹「需要登录」这类字符串是 parity 的一部分。
- 语义边界要显式：例如「有效期只认服务端 `expires_ts`，不做本地比较」——推翻旧推断时要在版本块里写清。

### 1.4 ffmpeg / 处理链契约
- 在关键入口 hook 出**完整 argv**（每条一行落盘），按「模式 × 特效 × 开关三态」穷举采集。
- 输出侧对拍：帧级 `framemd5`、容器 tag 集、`pix_fmt/profile/fps/帧数/时长`、体积差百分比。
- 版本差异（原包 ffmpeg 4.0 vs 桌面 9.0.2）优先用**校准参数**吸收，不改命令骨架：例 `fluter3` 单独追加 `-pix_fmt yuvj444p`，其余 8 个特效与 4 个模式命令逐字不变，并用 argv 全量 dump + 单测锁住。

## 2. 一致性矩阵（口径就是交付）

一行一个 APK 行为面：`行号 | 链路 | APK 证据(fact id) | 桌面实现位置 | parity | 备注`

| parity | 含义 | 判定要求 |
|---|---|---|
| `confirmed` | 有 observed 证据，桌面等价 | 附回归向量/对拍数字 |
| `degraded` | 桌面有该能力，但 APK 侧无可观测行为或不可比 | **叠加标注，不改变行 status** |
| `infeasible` | 原包根本没有这条功能面 | 必须有否证链（§3） |
| `missing` | 还没还原出来（缺算法） | 不允许长期停留，要么还原要么改判 |

- 统计口径固定写法：「N 行 = 已实现 x / 缺算法 y / 不可行 z；degraded 叠加 w」。
- **「不可行」≠「缺算法」**：前者是原包没有，后者是自己没干完。混淆会被打回。
- **计数只有一个数据源**：矩阵存 JSON → `scripts/export-docs.js` 生成文档表格 → 主进程/GUI 也读同一 JSON。验收时三处（脚本 stdout / 文档 / GUI marker）数字必须一致。
- 离线 / mock 必须在文档首段写成 **parity 前提**（「默认本地 mock、零外部流量；自建服务是 parity 前提」），**禁止把「离线无条件放行」包装成与线上一致**。

## 3. 否证链（要写「APK 没有 X」时）

五路零命中，缺一路别下结论：
1. 全部 dex + native 池（含加密容器解出的条目、dex 尾部游离区）搜键名/字面量，零命中；
2. 布局/资源零绑定（无对应控件、无功能文案）；
3. 目标 ffmpeg 的 filter / 访问器（`ff_vf_*`、metadata 读写）除注册点外零引用、零 fnPtr 调用点；
4. 运行期受控三态（关 / 开 / 开+副开关开）：关键方法读取 0 次、argv 0 条、输入输出逐字节一致；
5. 产物侧：目标产出文件的 tag 集与随包容器 tag 集不含目标 tag。

结论写「**在可观测范围内不存在**」+ 观测边界（哪个崩溃/退出点之后不观测）。

## 4. 运行期归因实验（判定「读到 N 次」是业务还是噪声）

1. **自身簿记不得调用被 hook 的方法**：读状态走独立 `selfread`，只在测量窗口外、带 phase 标定执行，然后 `reset` 清零。
2. 每个窗口开始打 `[RESET] was=N`；窗口内**首见签名立即 `send()` 落盘**（进程随后崩溃证据也不丢）。
3. 每条命中记：相对时间、`线程名#id`、`this.getClass().getName()`、`getText()`、返回值、Java 栈前 10 帧、原生栈映射、phase、SIG 去重号。
4. 四组对照：空闲静止（期望 0）／HOME→返回 或 Picker 往返（复现「数百次」噪声）／业务动作三态／时间锚（`[ARGV]`、进度 `setText`）。
5. 判据：
   - 栈顶 framework（`onCreateDrawableState`/`onSaveInstanceState`/构造期 `setChecked`）→ 噪声；
   - 裸栈 + frida JS 线程 → 自己的 selfread；
   - 业务线程 + 业务栈帧 + 窗口内 → **真消费**（唯一算数）。
6. 结论落成可复算数字（「空闲 0 / 一次 HOME 往返 201 / 三态主链 0」），再决定矩阵是维持 degraded 还是补实现——**不要凭感觉删功能或加功能**。

> 环境边界：arm APK 在 x86+houdini 模拟器上 native 符号枚举/hook 会挂死、`Java.choose` 不可靠、反射触达 app 的 ffmpeg 封装必 SIGABRT ⇒ 方案默认只留 Java 层，native 依赖项记 degraded/infeasible 并注明「需真 arm64 设备」。

## 5. 桌面落码结构（Electron 为例）

```
src/main/            主进程：窗口、IPC、出站 HTTP、门禁编排
src/main/core/       graph（命令图）/ adlog / sign / api / license / card
src/renderer/        index.html + app.js
config/calibration.json   可覆盖校准表（schemaVersion 每次结构变更加 1）
vendor/ffmpeg/       随包分发（记录 origin=bundled + 版本）
scripts/             smoke-packaged.js / mock-net-selftest.js / export-docs.js
```
- confirmed 的每条链都要有：单测 `node --test`、selfcheck、**本地 mock 端到端**（仅 127.0.0.1）。
- 门禁类链路做四步 flow 断言：`loginOk`（`code=0`+`result='1'`+`expires_ts` 才放行）→ `blockedOk`（`code!=0` 用同文案阻断）→ `restoreOk` → `gateOpenFinal`。
- 网络面默认关闭、默认本地 mock，界面明示「不外发」。

## 6. 构建（离线可重复）

```powershell
& $node node_modules\electron-builder\out\cli\cli.js --win dir       # 最快，冒烟用
& $node node_modules\electron-builder\out\cli\cli.js --win portable  # 单文件 exe，交付用
& $node node_modules\electron-builder\out\cli\cli.js --win zip       # 备用，不作交付答复
```
- `package.json` 里 `npmRebuild:false`，electron 二进制已在 `node_modules/electron/dist` → **不需要联网**。
- **构建前 `Stop-Process` 清掉所有 `<Product>*` 残留**：便携版占着 `%Temp%\<Product>`，会与新实例互删。
- 一致性：
  - 源码哈希表 vs `win-unpacked/resources/app.asar` 内逐文件 MATCH；
  - portable 自身解包 payload 的 asar 尺寸+SHA256 与 win-unpacked 相同。
- 源码改完必须**重打包**（本轮首轮构建后 main.js 又被改过一次，导致 exe 与源码不同源）。
- 构建日志常是 `Tee-Object` 产的 UTF-16，转 UTF-8 再读；`EXITCODE=0` 也要核产物时间戳是否晚于最后一次源码修改。

## 7. 验收（成品 exe 本体才是验收对象）

三层，全部要跑：
1. **win-unpacked 态**：`$env:ELECTRON_RUN_AS_NODE=1; & dist\win-unpacked\<Product>.exe scripts\smoke-packaged.js --exe ...`，可拿 stdout，快速迭代。
2. **portable 本体**：`ELECTRON_RUN_AS_NODE=1 <Product>-portable.exe wrapper.js`，wrapper 用 `process.execPath` 当 `--exe`、读 `%Temp%\<Product>\resources\app.asar`，证明跑的就是当前源码。
3. **GUI 态 marker**：环境变量（`USHI_SMOKE=1` + `USHI_SMOKE_MARKER=<abs json>`，网络页再给 `..._NET_SMOKE_MARKER`）让主进程 `did-finish-load` 后统计 DOM/矩阵计数/内置 ffmpeg 版本，写 marker 后自退。

要点：
- **便携版 stdout 被 detach**：`Start-Process` → **轮询 marker 落盘 + 等进程退出** → 读 marker 断言；只看退出码会把「崩了但没写」当通过。
- **单实例串行**：并发两个便携实例会互删解包目录 → `ffmpeg exit=4294967294`、`ffprobe 无法解析产出` 这类假失败。
- 断言集要含负例（同毫秒命名碰撞、只选片不处理、错误卡密被阻断）。

## 8. 交付冻结

1. 交付答复只认一种产物（例：portable exe）；zip/目录标「备用，不作交付答复」。
2. `FINAL_STATE.md` 记：绝对路径、字节数、mtime、SHA256、FileVersion、内置依赖版本、所有测试计数、证据文件名。
3. **收口前用脚本实测这三项**（存在/字节数/SHA256）并与之前落的 fact 比对，再 prove goal；不要引用记忆里的数字。
4. 文档只新增版本块（v5.5 改了什么 + 依据哪条 fact），不改历史口径；文档改完要重新同步到交付目录。
5. 收尾清理：`Get-Process` 确认 `<Product>*` = 0；停掉本地 mock 端口监听。

## 9. 本环境工具坑（实测）

| 现象 | 原因 | 处理 |
|---|---|---|
| `powershell -Command "$p=...; $h=..."` 报 `At line:1 char:N` | Bash 工具实为 PowerShell，外层对 `$` 二次插值 | 用 Write 写 `.ps1`/`.py` 再执行 |
| `cat > f.py <<'EOF'` 失败 | PowerShell 无 heredoc | 用 Write 工具建文件 |
| `2>/dev/null` 报 `D:\dev\null` 不存在 | 重定向语义不同 | 用 `2>$null` |
| `python` 无输出 exit 1 | WindowsApps 商店 stub | 用真实解释器绝对路径 |
| Tee 日志里全是空字符 | UTF-16LE | `[IO.File]::ReadAllText($p,[Text.Encoding]::Unicode)` 后去 `\0` |
| `cd X; Get-Content 相对名` 找到别处 | 复合命令里 cd 未生效 | 全部绝对路径 |
| 中文 md 读到乱码 | 默认 ANSI 读 UTF-8 | `-Encoding UTF8`，先核字节再判断「损坏」 |
| `build.cmd` 中文注释报语法错 | 编码/BOM/CRLF 不匹配 | 存 CRLF + UTF-8 BOM，或注释改 ASCII |
