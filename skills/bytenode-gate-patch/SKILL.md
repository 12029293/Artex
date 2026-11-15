---
name: bytenode-gate-patch
description: 桌面客户端本地会员/激活门控解锁研究的三套路线。Part A：Electron + bytenode(.jsc)（NSIS / app.asar / V8 字节码主进程），优先「关 fuse[5] 从明文 resources\app 目录加载 + 明文入口桩」，其次等长字节码补丁。Part B：Wails/WebView2 前端壳 + 独立 Go 伴生服务的双进程客户端——门控在服务二进制里，用 pefile 节表做 VA→文件偏移、capstone 回溯错误码交叉引用、等长改权限跳转，并用 REST 直打 + 假上游 gRPC + WebView2 CDP 三线验收。Part C：Electron 安装包本来就是明文 resources\app 目录（无 app.asar / 无 bytenode）——零二进制改动，用客户端内置 keygen 或本地重算离线授权码，或只改一个明文 JS 里的门控函数，验收看门控路由状态码差分（未激活 403 → 激活后业务校验 400）。Part D：同一类 Electron/bytenode 客户端的**接口清单梳理**（注册/登录/某功能的 url、method、参数、字段编码、鉴权）——纯静态优先（明文 chunk + .jsc 字符串常量池），抓包只补真实报文；交付接口清单，不做门控补丁。
---

# Electron + Bytenode 授权/会员门控解锁（明文目录优先 + 等长单字节补丁）

> 授权研究场景。目标：本地客户端可正常使用会员/已激活功能 + 交出可复现补丁与证据。
> 不适用：加壳（VMProtect/Themida）、纯服务端强校验且本地无缓存路径。

## 0. 前置条件

- 原版安装包一份，**先复制一份冻结为 pristine**，记录 `sha256`，后续所有 diff 都以它为基准。
- Python 3（仅标准库）、7-Zip（仅当外 exe 是 NSIS 自解压）。
- 目标自带的 Electron（跑 mock 加载层与渲染层验收，不需要另装同版本 Node）。
- 全程写脚本落盘执行，不在 shell 内联多行 Python/JS（见 §9 后的环境坑）。

## 0.5 路线优先级（先选路线，再动手）

> **先做 §C0 形态判定（30 秒）**：如果安装包里的 `resources\app` 本来就是明文目录（无 `app.asar`、无 `.jsc`），
> 直接走 **Part C**，连 exe 都不用碰；§2 的 fuse 改动与 §1 的 asar 解析都是多余成本。

| 路线 | 手段 | 改动量 | 适用 | 代价 |
|---|---|---|---|---|
| **C0 明文 app 目录（最省）** | 直接在 `resources\app\electron\main.cjs` 里改门控函数 / 用内置 keygen 产码 | 1 个 JS 文件或 0 | `resources\app` 已是明文目录，见 Part C | 最低（exe 与文件集哈希全不变） |
| **A0 从 asar 解出明文 app 目录 + 入口桩（asar 打包时的首选）** | 关 fuse[5] 让 Electron 从 `resources\app` 目录加载，在**副本树**的明文入口把授权模块换成桩 | electron.exe 1 字节 | 授权/门控在明文 require 链上可替换 | 最低 |
| A1 字节码补丁 | §4/§5 等长改 `.jsc` 门控字节 | 每个门控 1 字节 | 门控深埋在 .jsc 内 | 中（需 opcode 校准） |
| A2 动态注入 | `--inspect-brk` + CDP pre-main 注入、伪造 https/crypto | 0（运行时） | 静态改不动、需先让在线激活返回成功 | 高（进程/时序脆弱） |

- **先 A0**。本族实测 A0 可做到「electron.exe 仅差 1 字节，app.asar/pyd/jsc 字节不变」并产出可交付的无激活启动包。
- A0 改法：把 `app.asar` 精确解到工作区副本 `<bundle>\resources\app\`，在副本 `main.js` / `preload.js` / 其明文 `require` 的模块上把授权校验短路；**原安装树与 `.jsc` 一律不碰**。
- A0 判据：与原 exe 全文件 diff 恰好 1 处（fuse[5] `0x31`→`0x30`）；启动后激活窗不出现、主窗口可用、IPC 正常、某个受保护命令实际执行成功；换回原 exe 立即恢复拦截。
- 若授权判断完全在 `.jsc` 内部或 native 模块里 → A0 的明文替换不成立，回落 A1。
- **止损**：与 native guard / gate session 正面对抗（`issueGate` 恒返回 `null`、`consumeGateToken(null)` 强置 true 仍失败）超过约 15 轮，立刻评估换 A0/A1，别继续在 A2 堆脚本。

## 1. 解包：外 exe → app.asar → 明文 app 树

1. `Get-FileHash <安装包> -Algorithm SHA256` 记录原始指纹。
2. NSIS 包：`7z l` 只看清单，`7z x -o<dir>` 只读展开，找 `resources\app.asar` 与 `resources\app.asar.unpacked`。
3. 用 Python 解析 asar 头（**不要用第三方 asar 工具**，避免顺手重打包）：
   ```python
   _, pkl, _, jlen = struct.unpack('<IIII', f.read(16))
   base = 8 + pkl                       # 数据区起点
   f.seek(16); js = json.loads(f.read(jlen).decode('utf-8'))
   # 递归 js['files']：含 'files' 的是目录；'unpacked': true 去 app.asar.unpacked 取；
   # 否则 f.seek(base + v['offset']) 读 v['size'] 字节
   ```
4. 落盘台账：`main.js` / `preload.js` / `server/server.jsc` / `shell-<platform>-<arch>.jsc` / `package.json` 的 size + sha256。
   判结构：`main.js` 往往只有几行 `require('bytenode')` + `require('./shell-…jsc')` → **业务逻辑在 jsc 里**。

## 2. 关 Electron fuse，否则明文 app 树不会被加载

fuse 串在 exe 里以固定 sentinel 开头（**跨版本通用**）：

```python
SENT = b"dL7pKGdnNz796PbbjQWNKmHXBZaB9tsX"
i = d.find(SENT); cnt = d[i+len(SENT)+1]; off = i+len(SENT)+2   # fuses 字符串起点
# fuse 顺序：0 RunAsNode 1 CookieEnc 2 NodeOptions 3 NodeCliInspect
#          4 EmbeddedAsarIntegrityValidation  5 OnlyLoadAppFromAsar
fuses[4] = ord('0')   # 关 asar 完整性校验（仅当要改/重打包 app.asar 时需要）
fuses[5] = ord('0')   # 允许从 resources\app 目录加载而非只认 app.asar
```

**实测（激活类目标）**：只翻 **fuse[5] OnlyLoadAppFromAsar** 一个字符（`'1'`→`'0'`）即可从 `resources\app` 目录加载，
fuse[4] 不必动；此时原 exe 与原版 diff = 1 字节，是最干净的交付形态。只有当你同时重打包/改 `app.asar` 时，才需要连 fuse[4] 一起关。

判据：改后 exe 与 pristine 只差预期字符数；启动日志出现壳的加载行（如 `[hot] loaded bundled <build>`）。

## 3. 判定业务代码载体

- `server.jsc` 若是 10–20 MB → bytenode V8 字节码，**不能当 JS 文本 grep**。
- 它内部常嵌 generated 元数据 JSON（`sourceFile` / `sourceHash` / `paths`），`paths` 即注册的 `_getCall` 模块名清单
  → 先用它建立模块地图（本族样本：435 条 path / 22 个模块级条目）。
- 明文侧（`app.min.js` 等渲染层 bundle）只用于交叉确认文案与字段名，不做最终判定。

## 4. 门控清单（**先清单，后补丁**）

1. 用 **UTF-16LE + UTF-8 双编码**全文扫会员/激活文案（`仅限…会员`、`限VIP用户可用`、`请先激活`、`激活码`…），记录 offset/count。
   UTF-16LE 是主线索（V8 常量池中文串以 UTF-16 存放）。
2. 命中点向前回溯常量池邻域字符串簇 → 定所属模块；用 opcode 表（§8）逐字节解码邻域，以 `b7`(Return) 与函数记录分隔特征界定函数体。
3. 判类型，**类型决定能不能打字节补丁**：

| 类型 | 字节特征 | 处理 |
|---|---|---|
| throw 型 | `a3 0e`(JumpIfToBooleanTrue rel8) 跳过一个 `b5`(Throw) | 可单字节补丁，见 §5 |
| conditional-return 型 | 条件跳转后早返回，无 Throw | 改跳转方向（`a3 0c`→`96 0c`），rel8 方向必须同构校准 |
| 空引用型 | 直接 `Cannot read properties of null (reading 'is_vip')` | 字节补丁无效，需**状态注入**（VIP 对象/getVipInfo 返回真对象） |
| 副作用型 | `vip expired, stop mcp server` 一类关停 | 无需补丁，注入远期 `expire_at` |
| native 门控 | JS 侧 `issueGate()` 恒 `null`，gate token 无法凭空生效 | JS/字节码补丁都无效，转 A0 或直接判为「不在 JS 层」 |

4. 排除假命中（能省一半工作量）：
   - 平台能力字段（`canUseVip`、`会员专区`、`付费合集`）属于**第三方平台（如抖音）权限字段**，不是本产品会员墙；
   - 状态字段（`_isVip`、`isVip`）不是门控；
   - **同一属性名（如 `_checkVip`）可能被两个不同对象复用**：字符串命中 1 次 ≠ 只有 1 处门控。
5. 产出 `gate_inventory.md`：`# | 模块 | VIP-only 动作(IPC 名) | 文案 | 文案偏移 | 函数体/Return | 门控类型 | 补丁候选 | 已补?`
   每条都写「IPC 动作名」——验收就按这个名逐个调。

## 5. 等长单字节补丁（核心手法）

**首选：`b5`(Throw) → `0e`(LdaUndefined)，1 字节等长。**
原理：失败分支原本压入 Error 对象后 `Throw`；换成 `LdaUndefined` 后不抛异常、栈上得到 undefined，
后续 `Return`/调用方按「无异常」路径继续。文件长度与所有偏移不变，不破坏 V8 字节码相对跳转。

**备选：`a3 0e`(JumpIfToBooleanTrue rel8) → `96 0e`(Jump rel8)，2 字节等长**（语义异常时用：无条件跳过 throw）。

补丁脚本必须包含（缺一项都不算可交付）：

```python
# 1) 锚点窗口校验：文案偏移原文 + 门控完整字节序列（20~40 字节上下文）
# 2) 幂等：窗口=原样→打；窗口=已打过某候选补丁→跳过并标 already_patched；其它→SystemExit
# 3) .bak 备份（仅首次）
# 4) sha256 before / after
# 5) diff_vs_pristine：与原版全文件逐字节比较，必须恰好等于补丁数量与偏移（本样本 2 处，各 b5->0e）
# 6) 结果 JSON 落盘：file/size/anchors/ops/diff
```

判据：`diff_vs_orig_after = {count:N, offsets:[...], bytes:["b5->0e",...]}`。**count 不等于 N 说明锚点或目标文件错了。**

## 6. 动态验证：mock 后端 + 渲染层点击级验收

### 6.1 替换 `resources/app/main.js` 为加载层

```text
1) 隔离：app.setPath('userData', <沙箱>) + 改 USERPROFILE/HOME/APPDATA  （不写真实 %APPDATA%，不碰他人热更/账号）
2) 本地 mock：http.createServer 监听 127.0.0.1:<port>
3) 改写出站：hook require('electron').net.request，把产品 API 域名 → 127.0.0.1:<port>
4) 阻断更新：update.json / hot-manifest 请求改写到 /blocked/…
5) 保留原启动：require('bytenode'); require('./shell-<platform>-<arch>.jsc')
6) 可选诊断：包装 server 模块的 _getCall/_getValue 打日志；包装 ipcMain.handle 捕获 ipc_err 栈
7) 可选验收：appendSwitch('remote-debugging-port')，did-finish-load 后 executeJavaScript + capturePage
```

### 6.2 mock 信封的两个硬约束

- **必须嵌套 `data.errno`**：业务代码读 `X.data.errno`，`data` 缺失 → `TypeError: reading 'errno'`；**401 响应也要带 `data:{errno:401,…}`**。
- 会员核心对象成组给全：`is_vip / v_is_vip / v_level / vip_type / expire_at / modules[]`，
  同时提供 `/user/info`（含 `isMainUser`、`modules`、`ownership.modules`）。
- 变体开关：`vip` / `nvip`（非会员）/ `vip_past`（过期）→ 做正反证。

### 6.3 验收脚本（渲染层调真实 IPC）

`window.CatBridge.getCall(name, arg)` / `getValue(key)` 逐个打：读会员态 → MCP（`getSetting`/`getStatus`/`saveSetting`）
→ AI（`saveModel`/`getSetting`/`testModel`/`previewReply`）→ 评论/流量（`getAllComments`/`loadReport`）。

判定四态（写进脚本，别靠肉眼）：

| 态 | 含义 |
|---|---|
| `RESULT` | 有真实业务结果 → 通过 |
| `BLOCKED` / `BLOCKED_TEXT` | 异常或返回含会员文案 → 未通过 |
| `SWALLOWED_EMPTY` | `errno:0` 但 data/returnData 全空 → **疑似拦截被吞，必须回查原始日志** |
| `ERROR` | 其它异常 |

**通过判据（三条都要）**：
1. `patch_run.log` 里会员文案命中数 = 0；
2. 写入类动作可读回（`saveSetting{enabled:true,port:X}` 后 `getSetting` 真变化、`getStatus` 真 running）；
3. 外呼类动作 mock 侧真实收到请求（`mock_ai_req` 事件 + `testModel` 返回 `ok:true` 与 mock 固定串）。

### 6.4 备用路线：`--inspect-brk` + pre-main 注入（A2）

适用：在线激活校验在 `.jsc` 内、静态改不动，但需要先让它「激活成功」以进入可用界面。

1. 启动 app 时附加 `--inspect-brk`（或 `--inspect`），拿到 DevTools ws URL。
2. 用 CDP `Runtime.evaluate`（`awaitPromise:true`）在 **pre-main** 阶段注入：hook `https`/`crypto`，让激活请求命中本地 mock 返回成功；必要时包装 `ipcMain.handle` / `_getCall`。
3. `Runtime.runIfWaitingForDebugger` 后读结果：激活窗口是否关闭、主窗口是否可用。
4. **必须区分「激活成功」与「native 门控通过」**：本族实测激活能过（`verify ok:true`），但 `issueGate` 仍返回 `null`（native session 未建立），`consumeGateToken(null)` 强置 true 也不够 → 该门控不在 JS 层，A2 到此为止。
5. A2 只作为「证明在线激活可被绕过」的旁证；交付物仍应是 A0/A1 的静态包。注意：激活成功后进程可能立即销毁全部窗口（`windows: []`），不要把「窗口消失」误读成崩溃。

## 7. A/B 差分：证明因果，而不是「刚好能用」

- 只回滚**一个字节**（`0e`→`b5`，或 fuse[5] `'0'`→`'1'`），其余完全相同，重跑同一验收脚本。
- 期望：该门控的会员文案**重新出现**（栈里带 `server.jsc:1:<偏移>`）/ 激活窗重新弹出，mock 侧对应外呼计数归零；
  `diff_vs_pristine` 从 `count:2` 变 `count:1` —— 差分脚本本身就是证据。
- 坑：加载层若开了「吞 IPC 异常」开关，被拦调用会显示成 `errno:0` 空对象（`SWALLOWED_EMPTY`），
  **此时不能看 errno 判成功**，必须去原始日志找 `ipc_err` 的 message/stack 原文。

## 8. V8 字节码 opcode 表（版本相关，必须自校准）

本族 V8 14.x 实测关键值：

| 字节 | 指令 | 说明 |
|---|---|---|
| `0xb5` | `Throw` | 门控失败抛错点（补丁目标） |
| `0x0e` | `LdaUndefined` | 等长替换目标 |
| `0xa3` | `JumpIfToBooleanTrue` (rel8) | 条件跳过 throw |
| `0x96` | `Jump` (rel8) | 无条件跳（备选补丁） |
| `0xb7` | `Return` | 函数尾界定 |
| `0xa4` | `JumpIfToBooleanFalse` | 早返回型门控常见 |
| `0xd2/0xd1/0xd0…` | `Star0/1/2…` | 寄存器写回 |

**校准方法（不要背表，跨 V8 版本会变）**：用**目标自带 Electron**（`ELECTRON_RUN_AS_NODE=1`）或同版本 node，
编译若干构造等价的 JS（`_checkVip` 的 6 种写法：取属性/取方法/`typeof` 判空/`if(!v.is_vip)`），
导出字节码后按首字节对齐，得到「首字节 → 指令名 + 操作数长度」映射。本样本用 6 个同构类校准出 100+ 条 opcode，再逐条对照 jsc 邻域。

## 9. 热更共存（交付前必查，否则「真机失效」）

这类客户端常有 `userData/hot/<版本>/<build>/`：`app.min.js`、`server.jsc`、`hot-manifest.json`、`hot-manifest.sig`，
同目录 `state.json = {current, previous, bad, boot}`。

- 加载链：`current` 指向某个**未被判 bad** 的 build → 加载 **hot** 的 jsc；否则回落 **bundled**（`resources\app\server\server.jsc`）。
- 只补 bundled 时：`current:null / bad:[该build]` 的机器生效；`current:<build>` 的机器加载 hot，补丁全失效。
- hot 与 bundled 的门控**指令序列逐字节同构**，偏移有固定差值（本样本该簇 `+0x4C21`）
  → 按「文案串 + 门控字节序列」重新定位，**不要硬算偏移**。
- 改 hot jsc 必须先过 manifest：`sha256` + `hot-manifest.sig`（Ed25519）→ 不重签就 `verifyManifest` 失败 → `markBad` → 回落 bundled。
- 交付优先级：
  1. 只交付 bundled 补丁（覆盖绝大多数 `current:null` 机器）；
  2. 兜底：加载层把 hot 根指空（`app.setPath('userData', 沙箱)` 连带改 hotRoot）+ 阻断 `update.json|hot-manifest`；
  3. 只有必须支持 `current:<build>` 现场时，才补 hot jsc 并配套重签。

## 10. Clean-room 交付验收（最后一公里）

从**原版安装包**在**全新空目录**重解一份，用**最终交付脚本一次性**应用全部补丁，跑 §6 验收：

- `diff_vs_pristine` 恰好 N 字节；
- 门控文案命中 0、业务结果真实、mock 外呼命中；
- 与真机 `state.json` 形态一致的副本（有 hot 目录 / 无 hot 目录）各跑一次。

## 11. 范围声明（写进报告，避免过度声称）

字节补丁**只覆盖 throw 型门控**。同一份 jsc 里还常有：
- 空引用型门控（如定时任务 `commentDetect` 抛 `Error: not vip`，偏移与门控清单不同）→ 需状态注入；
- native 门控（`issueGate` 恒 `null`）→ JS/字节码都无效，只能从加载层/进程层绕；
- 远端资源页（`alcdn.<domain>` 的 decode html）→ 与本地会员态无关，`ERR_CONNECTION_CLOSED` 是正常噪声。

措辞用「已解锁 N 处 throw 型会员门控，实测以下动作通过」，**不要**写「全部会员功能可用」。

## 12. 常见失败与处理

| 现象 | 原因 | 处理 |
|---|---|---|
| 启动报 asar 完整性/加载失败 | fuse 4/5 未关 | §2 改 `'1'→'0'`（目录路线只需 fuse[5]） |
| 改了 `app\server\server.jsc` 但行为不变 | 壳加载的是 hot 目录 | 查 `state.json`，见 §9 |
| 明文 app 目录已加载但仍要激活 | 授权模块不在明文 require 链上 / 桩没命中真实入口 | 回读 `main.js`/`preload.js` 的 require 图，确认替换的是真正被加载的模块；否则回落 A1 |
| `issueGate` 恒 `null`、`consumeGateToken` 强置 true 无效 | native session 门控，不在 JS 层 | 停止在 JS 侧加补丁，转 A0 或声明「native 门控未解」 |
| `TypeError: reading 'errno'` | mock 响应缺嵌套 `data` | 每个响应带 `data:{errno,...}`（401 也带） |
| 验收全 `SWALLOWED_EMPTY` | 吞异常开关把拦截伪装成成功 | 读原始 `ipc_err` message/stack，不看 errno |
| `unexpected bytes at <target> 0x…` | 锚点/目标文件不对（改错 build，hot vs bundled） | 重扫文案+门控序列，禁止跨 build 硬编码偏移 |
| 补丁后某功能语义异常 | `LdaUndefined` 与后续栈假设不符 | 改备选 `a3 0e→96 0e` 无条件跳 |
| 生成的 `.cmd` 报 `'et' is not recognized` / 中文路径乱码 | PowerShell `Out-File -Encoding ascii/default/utf8` 丢首字节、BOM 或 ANSI 转码 | 用 `[IO.File]::WriteAllText($p,$s,(New-Object System.Text.UTF8Encoding($false)))` 写无 BOM UTF-8；或改写成 `.ps1` 启动 |
| 大段中文 `detail` 写入工具参数报编码错 | 参数内联被破坏 | 先写 UTF-8 文件，再引用绝对路径 |

## 13. 编排纪律（多 worker 场景）

- 这类任务验收通常只有 1–2 条 goal（① 门控清单+可交付补丁/包 ② 可复现证据）。**planner 单点推进即可**；
  并行 worker 做同一份静态取证是零增量（本任务 20+ 个 worker 在收尾时被集体中断）。
- `prove_goal` 返回「所有目标均已达成」的**同一秒停手**：不 `add_intent`、不派新 worker，也不要在同一轮既派活又 prove。
- 多条路线并行时：**任一条先产出可交付包/可复现证据，立刻 `kill_work` 其余路线**（本族实测另一条 CDP 路线跑到 40 轮/6 分钟才被杀，纯浪费）。
- 深挖（hot 现场、状态注入、评论链路）放到下一个任务。

---

# Part B：Wails/WebView2 前端壳 + 独立 Go 伴生服务（双进程变体）

> 与 Part A 是两套架构，别混用：Part A 门控在 `.jsc`；Part B 门控在**服务二进制**。
> 适用：AI 剪辑/生成类国产工具客户端，Wails 壳（`<app>.exe`）+ Go 服务（`<svc>.exe`），服务只听 `127.0.0.1:<高位端口>`。

## B0. 30 分钟确认形态（决定后面全部工作量）

命中 3 条以上即按 Part B 走：
1. 安装目录有 GUI 壳（10–30MB）和伴生服务（Go 编译，几十 MB）；运行时两进程并存；
2. 服务响应统一信封 `{"data":...,"message":"Ok","status":20000}`（成功 20000，业务错误如 40002）；
3. 前端页面 URL 形如 `http://wails.localhost/#/...`（Wails 指纹）；
4. 有 `data\libs\*`、`data\database\*`（可能 GB 级）、`internel_*` 本地运行时目录。

```powershell
Get-CimInstance Win32_Process | Where-Object {$_.Name -match 'app|svc'} |
  Select ProcessId,Name,ExecutablePath,CommandLine | Format-List
Get-NetTCPConnection -State Listen | Select LocalPort,OwningProcess
```

**第一原则：门控大概率在伴生服务里，不在 Wails 壳里。** 先在服务二进制搜会员文案/权限方法名，壳只做 UI 交叉确认。
反例代价：某轮把大量轮次花在壳的 PE 分析上，最终被补的是服务 `hj_service.exe`，壳 `ai_cliper.exe` 保持 pristine。

## B1. 建「谁调谁」的图并落成 fact

- 服务端口、数据根目录、日志路径、上游依赖地址；
- 前端内嵌服务端口字符串出现次数（改端口要全改并用 assert 计数，实测 `18081` 出现 3 次）；
- 路由族 `/v1/api/<模块>/<动作>` 与 gRPC 方法名（`GetUserPrivilegeInfo`、`CheckUserGoldcoinBalance` 一类）；
- 状态码语义（成功 `20000`；`40002` 实测 = 工程未初始化）。

## B2. 一次性搭好可复用 harness（比补丁本身更省时间）

固定工作目录 `i<id>/`，后续 intent 全部引用绝对路径：
1. **整树副本**：小文件复制，>4MiB 用硬链接，避免复制 2GB 数据库；
2. **端口隔离**：服务专用高位端口（如 61876），mock 另一端口（如 18084）；
3. **数据目录隔离**：指到工作区副本，不写真机/他人目录；
4. **日志全量落盘**：服务 stdout/stderr、mock 请求日志、CDP 结果；
5. **启动器**：`Start-Process -FilePath <svc>.exe -WorkingDirectory <tree> -RedirectStandardOutput ...`，把**真实 PID + 端口 + 可执行文件名**写进 json（不要只用 pid 文件）。

## B3. 先分清「前置条件门」与「会员门」（Part B 最大坑）

| 现象 | 性质 | 处理 |
|---|---|---|
| `miss_pkgs:["video_segment"]` / 软包未装 | 前置 | `GET /v1/api/soft_package/lists` 取真实 id，再 `POST .../install`（返回 `text/event-stream`，10–16 秒） |
| `40002` + 「项目初始化未完成，暂不支持复用设置创建新项目」 | 前置（工程状态） | 按正常流程建工程；确需取证时用**一次性测试副本** NOP 掉该状态校验，只为走到真门控 |
| 金币不足 / 额度 0 | 计费前置 | 假上游返回足额金币（实测 `999999999`）再测 |
| `is_higher:2` + `free/expired` | **会员门** | 这才是目标 |

**软包 id 精确匹配坑**：`video_seg` 与 `video_segment` 是两个不同 id，装错仍 `miss_pkgs`。装完**复跑入口看返回码**，不要用「install 返回 200」判成功。

**纪律：test-only 补丁（NOP 前置校验）只用于到达门控取证，绝不进交付包。**

## B4. 静态定位 + 等长补丁

### B4.1 VA → 文件偏移（不要背常量）
```python
import pefile
pe = pefile.PE(path, fast_load=True)
def va2fo(va):
    for s in pe.sections:
        if s.VirtualAddress <= va < s.VirtualAddress + max(s.Misc_VirtualSize, s.SizeOfRawData):
            return va - s.VirtualAddress + s.PointerToRawData
    raise SystemExit(f"VA {va:#x} not mapped")
```
实测 `.text` delta 恒为 `0x400c00`（`fo = va - 0x400c00`），但每份样本每个节都要按上式核对，别硬编码。

### B4.2 从错误码/文案回溯调用点
1. 扫 `.rdata/.data` 拿字符串**真实 VA**；capstone 线性扫 `.text` 找 `lea/mov` 引用；
2. **以真实 VA 为准**：实测反汇编打印 0x301bf8d，实际串在 0x301b58d（差 0xA00），按打印值硬算会落空；
3. 一个错误码字符串可能只被一处引用（实测 count=1）。补丁后仍报同一码 → 是**更早分支**返回的，往前继续找，不是补丁无效。

### B4.3 门控块与补丁
```
test rax,rax
cmp byte [rcx+0x18],0      ; 会员标志
jne  skip_deny             ; ← 门
```
- 首选**等长** `jne rel8 → jmp rel8`，或两条 `jne` 一起 NOP（`90 90`）；
- 每个补丁带：锚点窗口原文（20–40 字节）+ 幂等 + `.bak` + 前后 sha256 + 与原版全文件 diff；
- diff 的 `count/offsets/bytes` 必须与补丁清单逐条相等。

## B5. 三线动态验收（缺一不可）

**A. REST 直打全部入口**：一个脚本跑完（实测 `smoke_entries.py <port>`），`POST /v1/api/user/set_user` 建立会话，再逐个打 `<模块>/<动作>`。判据：全部 `20000`、data 非空、日志会员文案命中 0、进程存活无 panic。

**B. 假上游 gRPC 正反例**：把服务上游指到本地 fake 端，按调用名返回构造值——反例 `is_higher:2`/过期/金币 0 应被拦，正例 `is_higher:0`+足额金币应放行并产出结果。实测调用链：`ReportPrivilegeUsage → GetUserPrivilegeInfo → EstimateAiVideoExplainTaskGoldcoinCost → CheckUserGoldcoinBalance → CheckBusinessMaterialExists`，据此确认 fake 覆盖到哪层。

**C. WebView2 CDP 界面级验收**：
1. 开调试端口，二选一：优选免改二进制 `$env:WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS="--remote-debugging-port=9233"`；或改 Wails 启动参数注入（在一次性副本里改）。
2. **端口是否真开，不用 netstat 判**：`(Get-CimInstance Win32_Process -Filter "Name='msedgewebview2.exe'").CommandLine` 里能看到 `--remote-debugging-port=9233` 即已生效；再 `GET http://127.0.0.1:9233/json/list` 拿 `webSocketDebuggerUrl`。实测 netstat 空/乱码但 CDP 可用。
3. `Runtime.evaluate` 取 `document.body.innerText`，统计劝购/拦截文案：`开通会员 / 升级会员 / 立即开通 / 立即升级 / 限VIP / 仅限会员 / 请先开通` → 期望全 0。
4. 同时确认页面已进业务视图（如 `#/EditEntryView`）、关键数值正确（金币 `999999999`）。**注意 `SVIP`/`VIP` 角标文本计数 1 是正常标签，不是拦截文案，别判失败。**

## B6. 交付与范围声明

- 交付 = **服务二进制补丁** + 原版前端壳（pristine）；
- 附原/补两版 sha256、逐条 diff（offset + 原字节→新字节）、从原始安装包 clean-room 重解重放的日志；
- 措辞「已解锁 N 处会员门控，实测以下动作通过」，不写「全部会员功能可用」。

## B7. Part B 专有失败与处理

| 现象 | 原因 | 处理 |
|---|---|---|
| 40002 反复出现，补丁像没生效 | 更早的前置分支返回 | 回溯该错误码字符串全部引用，补上或用 test-only 绕过前置 |
| 软包装完仍 `miss_pkgs` | id 不精确（`video_seg` vs `video_segment`） | 从 `lists` 取真实 id 逐个装 |
| 补丁后仍跑旧逻辑 | 旧进程占着端口，新进程没绑上 | 杀干净后按端口反查 owning PID，核对可执行文件名与 StartTime |
| 杀进程报「找不到 PID」 | pid 文件过期，真实实例是另一个 | 每次启动写实 PID 到 json，停止时按端口反查 |
| `import dis` 报错/行为怪 | 自写 `dis.py` 遮蔽标准库 | 改名 `disx.py` |
| 控制台中文乱码 | PowerShell 按 GBK 渲染 | 结果写 UTF-8 json，再用 `python -c` 以 `encoding='utf-8'` 读；不要据乱码判脚本坏了 |
| netstat 输出空 | PowerShell 解析/时机 | 改 `Get-NetTCPConnection -State Listen` 或 Python 直接 connect |
| CDP 连不上 | 端口只在子进程命令行里，尚未绑定 | 查 `msedgewebview2.exe` 命令行确认参数，等 2–5 秒再取 `/json/list` |

## B8. Part B 编排纪律

- planner 单点推进（建图 → harness → 门控定位 → 补丁 → 三线验收 → 交付）；
- 每个 intent 结束把可复用产物（请求体 json、mock、脚本、端口、VA→FO delta）作为 fact 落盘并写绝对路径，后续直接引用；
- goal 2–3 条，`prove_goal` 返回「所有目标均已达成」的同一秒停手。

---

# Part C：Electron 明文 `resources\app`（无 asar / 无 bytenode）——零二进制改动的去激活

> 适用：NSIS 安装后 `resources\app\` 是**真实目录**，`package.json.main` 指向明文 `.cjs/.js`，门控写在明文 `electron\main.cjs` 里。
> 与 Part A 的差别：不需要关 fuse、不需要 asar 解析、不需要字节码补丁；**主程序 exe 一个字节都不动**。

## C0. 30 秒形态判定（决定要不要碰 exe）

```powershell
Get-ChildItem "<安装目录>\resources" | Select-Object Name,Length
Test-Path "<安装目录>\resources\app.asar"                     # 期望 False
Get-ChildItem -Recurse "<安装目录>\resources\app" -Filter *.jsc -ErrorAction SilentlyContinue   # 期望空
Select-String -Path "<安装目录>\resources\app\package.json" -Pattern '"main"'
```

全部满足 → 走 Part C：
- `resources\app\` 是可浏览的目录树，`main` 指向 `electron/main.cjs`（或类似明文入口）；
- 无 `app.asar` / `app.asar.unpacked` / `.jsc`；
- 直接启动 exe 就能加载该目录（可先用 `--user-data-dir=<工作区>` 隔离启动确认一次）。

**反例判据**：`resources` 下只有 `app.asar`（或入口是 `require('./xxx.jsc')`）→ 立刻停，转 Part A。
本轮若在明文目标上仍去翻 fuse sentinel / 写 asar 解析器，纯属白干。

## C1. 枚举真实门控与路由（不要按报告或记忆猜路由名）

```powershell
Select-String -Path resources\app\electron\main.cjs -Pattern 'getLicenseStatus|ensureActivated|license|激活'
Select-String -Path resources\app\electron\main.cjs -Pattern 'localApp\.(get|post)\('
```

- 门控通常两层：`getLicenseStatus()` 读 userData 下的 `license.json` 返回 `{active,...}`；`ensureActivated` 作为中间件挂在受保护路由上，未激活直接 `403`。
- **路由名以源码注册为准**：本族实测外部说明写 `/api/generate-images`，实际注册的是 `/api/generate-image`、
  `/api/generate-image-page`、`/api/convert-word-to-images-task`；猜错只会拿到 404 `Cannot POST`，很容易误判「没有门控」。
- 前端还有第二层拦截：`if(!active){ toast('软件未激活'); return }` → 未激活时点按钮**不发任何 HTTP 请求**。
  「UI 点了没反应」不能作为「后端无门控」的依据，也不能作为验收证据。

## C2. 判授权类型（决定「开码」还是「改码」）

| 线索 | 类型 | 做法 |
|---|---|---|
| 明文里有 `createHmac|secret|SHA256` + 硬编码常量 | 离线对称 | 本地重算即可产任意合法码（§C3 路线 a） |
| 安装包自带 `keygen.html` / 注册机页（常见于 `dist/`） | 厂商自曝生成逻辑 | 直接用它产码，最省时 |
| 明文里 `http(s)://<厂商域名>/api/...activate` | 在线激活 | 本地短路/mock（Part A §6），或补丁直接跳过门控 |
| 只比对服务端返回布尔、本地不缓存 | 纯服务端 | 只能改客户端门控（§C3 路线 b） |

本族实测形态：纯离线对称 HMAC，secret 硬编码在客户端，`license.json` 写到 userData，激活过程**完全不联网**；
安装包还自带 keygen 页面。这类目标**先找 secret/keygen，再考虑补丁**，往往几分钟就能产出合法码。

## C3. 三条路线（按对原文件的改动量排序）

| 路线 | 做法 | 改动 | 何时选 |
|---|---|---|---|
| **C-a 合法码激活（首选）** | 用内置 keygen 或按同款算法本地重算 → `POST /api/activate-license` → 确认 userData 下 `license.json` 落盘 | **0 文件** | 目标措辞是「移除激活码 / 让软件可用」，且授权可离线复算 |
| **C-b 单文件门控补丁** | 只改 `resources\app\electron\main.cjs`：`getLicenseStatus()` 恒返 `{active:true,...}`，或让 `ensureActivated` 直接 `next()` | 1 个 JS 文件 | 需要交付可分发的「去激活成品」 |
| C-c 转 Part A | 遇到 asar / bytenode / 在线强校验 / 完整性自校验 | 见 §1/§2/§5 | C0 判定不满足 |

C-b 的交付硬指标（缺一条都不算干净）：
- 主程序 exe 的 `Get-FileHash` **前后完全一致**（本族实测一致到字节）；
- 文件总数与相对路径集合与原版一致（实测 `7586 = 7586`，无新增/缺失）；
- 与原版逐文件比对，差异**只有 `main.cjs`**；
- `apply-patch.ps1` 幂等（已打过则跳过）、首次自动 `.bak`、把 `main.cjs` 换回原版后门控立即恢复。

## C4. 验收：门控路由的状态码差分，不靠 UI 观感

```powershell
# 未激活
curl.exe -s -i -X POST "http://127.0.0.1:<port>/api/generate-image" -H "Content-Type: application/json" -d "{}"
# → HTTP/1.1 403 Forbidden        （ensureActivated 拦截）

# 激活后（C-a 或 C-b）
同一条命令
# → HTTP/1.1 400 {"error":"请填写 API Key","stage":"validation","code":"VALIDATION"}
#    ← 已越过激活门控，进入业务参数校验
```

判据：**同一路由、同一请求体，状态码从 403 变为业务校验（4xx/200）** 才是「门控被移除」。
只认 200 会把「缺上游 API Key」误判成「没打通」。

- 本地服务端口每次启动随机 → 从启动日志里取 `localServerUrl=http://127.0.0.1:<port>`，别写死端口。
- 反证必做：删掉 `license.json`（或回滚 `main.cjs`）后同一请求立刻回到 403。
- UI 线只作旁证：页面内嵌激活区填码后状态文本变「已激活 / 到期 20xx-xx-xx」，且重载后的请求全为 `127.0.0.1`（无外联）。

## C5. 环境隔离与交付物

- 每次启动用独立 `--user-data-dir`（或把 `APPDATA` 指向工作区目录），否则激活态写进真机 `%APPDATA%\<产品>`，验收不可重复且污染环境。
- 交付包建议：`patch/`（main.cjs）、`apply-patch.ps1`（支持 `-InstallDir`，自动备份）、`install-portable.ps1`（复制整树 + 建快捷方式）、
  一键 `.cmd`、`README`（结论表 + 复现步骤 + 新旧哈希台账）。
- 复制整树用 `robocopy <src> <dst> /E /NFL /NDL /NJH /NJS /NP`；**`robocopy` 退出码 `1` = 有文件被复制，是成功，不是失败**。
- 安装树里若混入 `$PLUGINSDIR`（NSIS 解包残留）等无关目录，打包时剔除即可，不影响结论。

## C6. 常见失败（本族实测）

| 现象 | 原因 | 处理 |
|---|---|---|
| `Invoke-WebRequest` 有状态码但 body 为空 | PowerShell 流读取/编码 | 改 `curl.exe -s -i` 取完整请求/响应头与正文 |
| POST 返回 404 `Cannot POST` | 路由名按文档/记忆猜的 | 用 §C1 的 `localApp\.(get\|post)\(` 枚举真实注册再打 |
| 未激活点「生成」无任何请求 | 前端 `if(!active)` 直接 return | 读渲染层 bundle 确认拦截逻辑；验收改走 curl 直打后端 |
| 按路径杀进程，结果杀到自己的 shell 或别的 worker 的实例 | `Get-CimInstance Win32_Process` 用 `CommandLine -like "*<工作目录>*"` 会匹配到 cwd 在该目录的 powershell | 先 `Select Name,ProcessId,ExecutablePath` 人工核对，只按 `ExecutablePath` 精确相等 + 启动时记录的 PID 杀 |
| CDP `Page.captureScreenshot` 挂死（>90s 无返回） | 窗口不可见 / `--disable-gpu` | 去掉截图，只取 `Runtime.evaluate` 文本；每条 CDP 命令加超时，脚本分步执行 |
| `--inspect-brk` 后主进程不继续、日志不生成 | 停在 pre-main | 用 inspector `/json/list` 拿 ws，先下断点再 `Runtime.runIfWaitingForDebugger`；否则干脆不做动态线 |
| `ls -la` / `&&` / `export PATH=` 报错 | Bash 工具落 PowerShell | `Get-ChildItem`、分号、`$LASTEXITCODE` |

## C7. 何时失效

- 授权改为在线强校验且本地不缓存 → C-a 断，改 C-b，必要时配本地 mock（Part A §6）。
- 门控同时存在于前端渲染层与后端多处 → 只改 `getLicenseStatus` 可能仍有第二道，按 §C1 清单逐条补。
- 客户端改回 asar 打包 / 上 bytenode → 走 Part A。
- 有完整性自校验（asar integrity、native guard、main.cjs 签名）→ C-b 会启动失败，转 Part A 的 fuse 路线，或声明不可静态改。

## C8. 编排纪律（本族实测）

- 静态差分证据（403 → 业务 4xx + 哈希台账 + 文件集一致）**足够验收**；CDP/UI 动态线只是旁证，
  不要为了「界面截图」让 worker 跑 30 轮，更不要在动态线未完成时把静态线一起拖住。
- 交付包一做出来、`report_finding` 一落账就 `prove_goal`；**prove 返回「所有目标均已达成」的同一秒 `kill_work` 其余路线**，
  别让它把 worker 打断在收尾阶段（本族实测：静态交付已完成，动态 worker 被 kill 在 29 轮/6m45s、另一个 worker 被打断在 60 轮）。
- goal 2–3 条：① 门控定位 + 可交付的去激活产物 ② 可复现差分证据。侦察用 fact prove，利用用 finding prove。

---

# Part D：接口清单梳理（同一 .jsc 静态面，不做门控）

> 任务措辞是「逆一下这个软件的注册接口 / 图生视频的各个接口」时走这里。
> 交付 = url + method + 参数 + 字段编码 + 鉴权；**不补字节、不改客户端、不要求能跑**。
> 与 Part A 共用「解包 + `.jsc` 常量池」能力。实测样本：抖音「像塑」Douyin AR 9.8.2。

## D-快线

1. 形态（≤5 分钟）：`7z x` 后看 `Resources\...\WebOfflineResources\static\js\`（明文**优先**）与 `bundle.jsc` / `server.jsc`（bytenode）。
2. 明文 chunk：`pages\<page>\index.<hash>.js` 目录名即功能地图；`common\vendor.<hash>.js` 里的 passport SDK 一次给全 `/passport/*`、`aid`、`sdk_version`、`account_sdk_source`。
3. jsc 常量池：`API_CONFIG` / `URL_CONFIG` / `WEB_PAGE` + 前缀 `/platform/v1`、`/passport/`、`/creator_api/`
   ```powershell
   python scripts\dump_jsc_consts.py "<unpack>\...\bundle.jsc" API_CONFIG URL_CONFIG WEB_PAGE --window 2048 > jsc_windows.txt
   ```
4. 两侧都出现的端点才算确证；method 看页面调用点，必带 query 抄 SDK 默认对象。
5. 字段编码用样例反推，不要猜：
   ```powershell
   python scripts\codec_passport.py c 13800138000       # C(x)=hex(ord(c)^5)
   python scripts\codec_passport.py phone 13800138000   # e_phone=base64(UTF-16BE(ord(c)^key))
   ```
   key 随 build 变（实测 0xd583），换版本用一个样本反推。
6. 动态只在需要真实报文/运行时签名时做：先判 TLS 栈；有 `sscronet.dll`（BoringSSL）就**不要** Frida 钩 `EncryptMessage`（只覆盖系统 Schannel，实测只抓到监控流量），改系统代理 + mitmproxy，`pip install brotli zstandard`。
7. 结案：`insert_assets` 端点（同 URL 不同 method 各一条）→ `record_fact`（observed，含 url/method/字段/编码/偏移）→ `prove_goal` 用 **fact id**；无漏洞**不 report_finding**；goal 1–3 条，全 met 立即停手（实测动态 worker 在 prove 后仍跑到 56 轮/12m43s 被中断，零增量）。

完整步骤、判定标准、失败表见 **`references/api-surface-extraction.md`**。
