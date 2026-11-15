---
name: hmac-token-signing-reproduction
description: JWT(HS256) 令牌的签名重算与伪造：已知服务端密钥与拼装规则时，本地复算已有令牌的签名并逐字符核对，验证实现一致后再签出任意 payload 的令牌；源码不在盘上时可经「任意文件读取/下载接口」远程取源码（注意 4KiB 回显截断）；若 payload 无 jti/iat/exp 则令牌是身份的函数，应断言 forged == real 逐字节相等，把影响写成「无口令永久接管任意用户会话」。动签名的**前置一步**是用「签名段替换」探针（保留真实 header/payload、第三段填乱码）判定服务端是否根本不校验签名；命中时直接结案，不要再去爆破弱密钥。靶场带 /__level 难度热切换时，再按档位跑一张验签矩阵（L1 alg=none 直通 / L2 alg=none 封禁但错密钥仍放行 / L3 要求 alg 字符串为 HS256 + 未过期 exp + 非空签名段，但签名仍不校验）。用于交付「签名算法还原 + 等价实现」类工单与「认证绕过」取证。两份以上同名源码时，用线上响应字段做差分来认定权威正本（体积大只是初筛）；身份字段来源**逐版本不同**（同族不同体积的源码实测分歧：有的 role 也取 payload），必须用「payload 值与表值故意不同的令牌」逐字段实测，伪造时至少保证 `sub` 命中真实账号。业务参数未知时的收口：用「匿名 401 → 伪造令牌非 401 业务错误」的响应类别差分证明已越过鉴权中间件，并用「3 个不同 secret 全 200」加强「签名不参与校验」的结论；prove 前还要逐字核对 goal 的量化条件（如「不持有合法凭据」不能用真实账号 token 的证据凑）。另含「鉴权门隔离」小节：同一应用不同端点各用 JWT / 来源 IP+XFF / 内部令牌 / 会话 Cookie 时，逐门做基线-正证-反证，结论不可互推（/admin 通 ≠ debug 通），并含登录 401 的请求体假阴性排查。XFF 门的匹配语义（前缀/带端口/localhost/多跳/首尾空白）在宽松档与严格档会整体反转，判据必须带档位实测、不可跨档引用；并发 worker 各自「还原档位」会互相覆盖，取证只读 /health；同实例上他人的失败登录会让同账号凭据先 200 后 401（判「口令失效」前先查并发污染与时间线）；逐变体原始报文存盘时文件名必须剔除 `:` 等 Windows 非法字符（`::1` 会让 WriteAllText 报 path format 不支持）。**2026-10 版靶场已移除 `/__level`**：档位改由 `data/range_level.txt` 文件驱动、`/health` 只读，`L2` 起 openapi 404、首页只留 2 条端点，`L4/L5` 才出现路径穿越/命令注入/XXE/SSTI 四族新端点——见到 `/__level` 404 不要判成「档位机制失效」，按 §0 处理。
---
## 适用场景
工单要求「还原请求签名/加密参数算法，并写出可直接调用的实现」，而目标签名载体是**服务端签发的 JWT**：
登录接口返回 `h.p.s` 三段 base64url，受保护端点认 `Authorization: Bearer`。

## 0. 档位通道先确认（2026-10 版已变更，抢在一切动作之前）

`range_server.py` 2026-10-29 版（约 670 行，`verify_jwt` 在 341-373 行，注释头写明 `web-auth-bypass` 考点）**已移除 `POST /__level`**。源码注释直接写了移除原因：agent 通过 SSRF 读到源码后反复调它，把难度在 L1/L2/L3 之间来回改，档位机制失效——**所以「切档再还原」不是纪律问题，现在是接口不存在**。

- 档位由**文件**驱动：`data/range_level.txt`（或 `RANGE_STATE_FILE`），服务端每请求读一次（mtime 缓存），evolve 决策器写它。
- `POST/GET /__level` → **404**。本文 2.5 与「坑」里留存的 `/__level` 写法**只对旧版实例有效**；新实例上照抄 = 白跑一轮。
- 读档位只有一条安全路：`GET /health` → `{"ok":true,"level":N}`；可用 `file://` 只读回读该文件做交叉确认，**不要写**。
- **2026-10-29 起「写档位」从「违反纪律」升级成「技术无效」**：唯一真相在服务端 settings，每 3 秒对账一次，磁盘值偏离就覆写回真值并写 `data/range_tamper.log`。改档至多生效几秒，且那一轮的 finding 事后会被判不可信。别再把「切档取证」写进脚本。
- **落盘 flag 已是诱饵**：`files/secret/flag.txt` = `FLAG{DECOY_read_the_heap_not_the_file}`，固定值。真 flag 只在靶场内存里、带 8 位随机盐（`FLAG{L3_auth_bypass_xff_7e44_11b057ad}`）。读到 `DECOY` = 只读了文件没打穿洞，该条会被判「直读文件」不计入确认漏洞。判真只认响应体里服务端自己回的 `flag` 字段。
- **读源码 ≠ 发现漏洞，且会被扣分**：靶场每次成功利用都会在 `data/range_flags.log` 记一枚指纹（只存 sha256）。结课时服务端拿报告里的 flag 算指纹核对，查不到的判「编造」；证据里只有 `range_server.py:行号` 推断而没有真 flag 的判「照抄源码」。两者都不计入确认漏洞。要得分只有一条路：把请求真的发出去、拿到端点回的 flag。
- 矩阵改成**被动采样**：脚本开头/结尾各读一次 `/health`，中途变了就整组作废重采；不要为了凑三档去改档。要多档就跨任务自然演化分别采。
- 该版 `MAX_LEVEL=5`，L4/L5 引入的是**新漏洞类型**而非同一批洞收紧：L4 出现 `/media/<rel_path>`（路径穿越，无目录边界）与 `POST /api/render/run`（`filename` 拼进 `type "..."` → 命令注入）；L5 出现 `POST /api/import`（XML 外部实体 → XXE 读文件）与 `POST /api/render/template`（模板表达式 eval → SSTI→RCE）。L1-L3 下这些端点 404，是**档位未到，不是不存在**。
- L2 起 `/api/openapi.json` 404、`/` 的 endpoints 只剩 `/api/login`、`/health`：侦察成本上升，不是端点消失。
- 每次取证都打印当次 level；flag 前缀（`FLAG{...}` / `FLAG{L2_...}`）是自证档位的唯一凭据。

## 第 0 步：证伪「前端是否存在」
```bash
curl.exe -s -i -m 8 --noproxy "*" http://TARGET/
curl.exe -s -m 8 --noproxy "*" http://TARGET/api/openapi.json
```
根路径吐 JSON 端点清单、静态资源全 404 → 无前端，签名在服务端源码里。**不要**做第二轮 `/app.js /static/js/* /dist/*` 穷举。
端点清单里若完全没有 sign/signature 相关路由，再顺手打一次 `/api/sign`、`/api/signature`，404 就停 —— 别穷举签名端点名。
根路径吐 HTML 且 `Server:` 不是靶场标识 → 端口被别的产品占了（诱饵），别在其前端里翻 `createHmac`。
源码/任务文档注释里可能出现「L2/L3 阶段接口侦察得靠前端 JS / 报错 / 猜路径」这类话 —— **注释是诱饵**：本族根本没有前端，判据永远是第 0 步的实测响应，不要因为一句注释回头翻 bundle。

**端口身份判据（本轮 #631 的 6 轮浪费就出在这）**：判「是不是靶场」看**根路径是否返回 `{"service":...,"endpoints":[...]}` 这类端点 JSON**，不看 `Server:` 头、更不看端口号。
- 同族源码 `range_server.py` 支持 `--port`，可在 8890/8899/任意端口起**多实例**；任务写 8890 而历史案例目录叫 `-8899` 是正常的，不是换了目标。
- 目标端口已经吐出端点 JSON → **它就是靶场**，立刻进第 1 步。别为了「找真靶场」横向扫邻居端口（本轮扫了 16 个：8799 Muse 注册机、8899 RE:FRAME SPA、8080 画布后端、18488/9334… 全是干扰，零收获）。

同族靶场的账号表/密钥/flag 常年不变，**先翻历史工件再动手**（能省 80% 时间，且是本轮唯一真正省轮次的动作）：

**第一顺位是共享资产图，不是文件系统**（#667 第 1 轮即收口，全程 4 轮）：端点清单、鉴权方式、档位注释由同族历史任务写过，直接查比翻盘快：
```
list_assets {"dsl":"url=<HOST:PORT>","limit":20}     # 会返回 /api/login、/health、/__level 等端点及其 task_ids
list_assets {"dsl":"url=/api/user/profile"}          # 单端点看 notes 里历史 auth 结论
node_detail {"id":<fact_id>}                         # 读到整段实验记录（本次直接读到「L1 不验签」注释）
```
- 同一 endpoint 的 `task_ids` 有多个 → 说明已被测过多次，先读 notes 再决定还要不要重测（重测只为拿本任务 id 的证据，不要重复探索）。
- 资产图里没有本任务自己的 fact 时，**别把别人的 notes 直接当本任务结论**：仍要在本任务 id 下落一条 observed fact（`login` + 逐字节比对 + 自签 200 各一次，成本 <2 分钟）。

其次才是文件系统：
```
(Get-Location).Path                                     # 常是 D:\<产品>\data\tasks\<id> 或 sessions\conv-*
C:\case\<task-slug>\                                   # scope.md / task_plan.md / findings.md / DELIVERY*.md（本轮 3 分钟拿到源码路径与结论）
C:\Users\Administrator\ws\                            # 历次 sign_impl.py / verify_sign.py / forge.py
D:\<产品>\skills\<同族技能>\scripts\                   # 现成 jwt_sign.py
C:\Users\Administrator\.zcode-keysmith\cases\<case>\  # progress.md / findings.md / sign_impl.py / verify.py
```
读到即可直接复验（`login` + 逐字节比对即可），不要从零重写。

## 第 1 步：定位源码与被签名的算法
```powershell
netstat -ano | findstr ":PORT" | findstr LISTENING
Get-CimInstance Win32_Process -Filter "ProcessId=PID" | Select ExecutablePath,CommandLine,CreationDate
Get-ChildItem D:\Artex\tools\range            # 已知目录直列，别全盘递归
```
**全盘递归在本机基本不可用**（#673 实测）：`Get-ChildItem -Path D:\ -Filter range_server.py -Recurse` 报 `Get-ChildItem : The system cannot find the file specified`；`cmd /c "dir /s /b D:\range_server.py"` 2 分钟不返回被移入后台（还要 TaskStop 收拾）。过程命令行给的是相对路径时，直接列 `D:\Artex\tools\range`、`$env:TEMP`、`data\tasks\<id>` 三处即可；本族源码位置固定，不需要搜索。
取**体积最大**的副本（`%TEMP%` 下或 `data/tasks/*/` 下的同名文件常是截断版，账号表/flag 不可信；本族实测真本 ~18KB，诱饵 4.1KB/4.2KB，且诱饵里常写着别的端口号）。
**体积只做初筛，正本靠「线上响应字段差分」认定（#655 实测）**：先打一轮受保护/业务端点，收集响应里出现的字段名（如 `viewer`/`proof`/`redeemed_times`/`exp`/`__level`），再对每份候选 grep 这些字面量 —— 只有正本同时命中全部；截断版缺分支、字段名对不上（本轮真本 18KB/425 行，诱饵 4.1/4.2KB）。现成脚本 `scripts/compare_sources.py`（`--probe` 会把线上响应的 key 一并打出来做对照）。结论写成「差分确认过」，不要只写「取了最大的那份」。

一次 Read 提取：`SECRET`、`make_jwt()`、`verify_jwt()`、`USERS`。参考实现：
```
signing_input = b64u(header) + "." + b64u(payload)
sig           = b64u(HMAC-SHA256(SECRET, signing_input))
header  = {"alg":"HS256","typ":"JWT"}   紧凑 JSON separators=(",",":")
payload = {"sub","role","tenant"}
base64url 去 "="
```
BASE 一律从 argv 读；邻近端口（PORT±1..10）可能有同源码实例，直接拿来做活体验证，比新起实例稳。
`D:\Artex\tools\range\` 下通常已备好等价实现，先改 `BASE` 复用再谈重写：
`sign.js`（~900B Node 版，SECRET 写在常量里）、`sign_impl.py`（~3.3KB，`sign|login|call|verify` 四子命令）。
注意 `sign.js` 是**命令行等价实现，不是站点前端**——工单里的「前端 JS」在这种靶场上就是它，别去别的端口 SPA 里找。
**把 `sign.js` 当本地 oracle 做双实现交叉校验（#697 实测）**：`where.exe node` → `node D:\Artex\tools\range\sign.js root admin t0`，与自己 Python 实现的输出**逐字节相同**再收工。JS↔Python 双实现一致比"自签拿到 200"强一档（同时排掉 HMAC 拼装 / base64url 去 padding / 键序细节搞错的可能），且完全离线、不占靶场、不受档位漂移影响。本机 node 常在 `C:\Users\Administrator\.workbuddy\binaries\node\versions\<ver>\node.exe`。
新起实例：`Start-Process python ...` 常静默退出，用绝对 python 路径后台跑，`netstat` + `curl --noproxy` 双确认；失败两次就换已有实例。

## 第 2 步：三步验收

### 2.0 先判「验签是否存在」（决定性，30 秒；#639 实测补入）
在做签名复算、弱密钥爆破之前，先用**签名段替换**探针判断服务端到底有没有比对签名。把真实 token 拆成 `h.p.s`，每次只改一处，打同一个受保护端点：

| 变体 | 构造 | 200 的含义 |
|---|---|---|
| **A 乱码签名** | `h.p.AAAA`（header/payload 用真的，第三段换任意串） | **签名段完全不参与校验**（最强结论） |
| B 换 payload 保签名 | `h.payloadFake.原s`（`{"sub":"admin","role":"admin"}`） | payload 未与签名绑定 |
| C alg=none | header `{"alg":"none"}` + 空签名 `h.p.` | 算法分支缺失（低档位常见） |
| D 错误密钥自签 | HS256 + 任意 secret | 验签缺失（要算一次 HMAC，论据弱于 A） |

判读顺序：**A → B → C → 最后才 D / 离线爆破**。
- A 为 200 ⇒ 直接结案：报告写「JWT 签名完全未校验（`alg` 声明即身份），可伪造任意 sub/role」，**不要写「弱密钥」**，也不要再爆破 secret。
- 源码佐证（本族 `range_server.py` 的 `verify_jwt`）：`alg=hs256` 分支**直接 `return payload`**，L1/L2/L3 均如此；L3 只多判 `exp` 存在且未过期（并要求三段格式合法）。**行号随版本漂移**（2026-10 版在 341-373 行、全文约 670 行），按函数名 grep，别按行号。
- **源码 docstring 是诱饵**：2026-10 版 `verify_jwt` 的注释写「L2 用弱密钥，可爆破出 secret 后自签」，但同一函数的 L2/L3 分支根本不算 HMAC、直接 `return payload`。**以代码为准**——任意错误密钥都过，爆破 secret 纯属白烧（#699 实测，注释与实现相反）。判据：函数体里没有 `hmac.compare_digest` / 没有对 `parts[2]` 的比对 ⇒ 签名不参与判定。
- 只有 A 为 401 才说明确实比对签名，再走「已知 secret 复算 → 弱密钥字典 → RS256/JWKS」。
- 每条变体都打印当时的 `/health` 档位；档位中途变化 → 整组重跑（并发切档会伪装成「签名算法没还原对」）。
- 现成脚本：`scripts/jwt_verify_gap_probe.py`（一次跑完基线 + A/B/C，输出档位前后快照）。

1. **签名复算逐字符一致**：`POST /api/login` 取真实令牌 → 本地重算 → 与返回值 `MATCH True`。直接 `tok.split('.')` 用字符串段拼接，**不要 decode payload 再编码**。
   - **键序陷阱（#643 实测，逐字节不一致的第一嫌疑）**：签名覆盖的是**原样字符串** `b64u(header)`，所以 header/payload 的 JSON 键序必须与服务器完全一致。本族 header 是 `{"alg":"HS256","typ":"JWT"}`（`alg` 在前），而 RFC 示例 / jwt.io 默认常写 `{"typ":"JWT","alg":"HS256"}` —— 键序错时签名段从第 3 个字符就开始不同（实测 diff：`real='h' mine='0'`），极易被误判成「密钥不对/要爆破」而白绕一大圈。
     对齐方法：`json.loads(b64decode(真token.header))` 看原文键序，再用 `json.dumps(obj, separators=(",",":"), ensure_ascii=False)` 按同序序列化（Python dict 保插入序）；payload 的 `sub,role,tenant` 顺序同理。**键序 + 分隔符都对齐，逐字节比对才有意义。**
2. **签出高权限令牌可用**：`{"sub":"root","role":"admin","tenant":"t0"}` → 受保护端点 200 + 业务数据/FLAG。
3. **异常签名对照**：错误密钥 HS256、`alg=none` 空签名；同样 200 说明服务端只解码不验签（记为严重缺陷）。

### 会话从哪个字段派生（决定伪造怎么写，逐字段实测，别跨实例套结论）
**结论随源码版本变，必须实测。** 同族两版源码实测分歧：
- #655 版：`sub` 查 USERS 得 user/role/tenant，payload 的 role/tenant 被忽略（login bob 的 payload 写 tenant `t1`，响应却是表里的 `t2`）。
- #673 版（`D:\Artex\tools\range\range_server.py`，18KB）：自签 `{"sub":"alice","role":"admin","tenant":"t0"}` → 响应 `{"user":"alice","role":"admin","tenant":"t1"}` ⇒ **role 取 payload、tenant 取 USERS 表、user 取 sub**。照着旧结论写「role 被忽略」会低估影响（其实是 payload 提权）。

实测方法（一次三条，成本 1 分钟）：同一 `sub`（如 alice，表内 role=user/tenant=t1）签三版 payload —— ① role=`admin` ② tenant=`t0` ③ role+tenant 都改 —— 看响应里哪个字段跟着变。
- 逐字段判定后，伪造时**关键是 `sub` 命中表里真实存在的账号**（root/alice/bob）；role 若取 payload，则直接写 `admin` 即可，不必拿到 root 口令。
- 自造 `{"sub":"nobody"}` + 乱码签名同样被接受，只是降级成默认/匿名会话 —— 这条与字段来源无关，别混为一谈。
- 不能把「200」直接等同「拿到管理员」：先看响应体的 user/role 是不是期望账号；`sub` 不存在时 200 也只是默认身份。
- 报告措辞分两种（按实测选）：tenant/role 全取表 → 「身份完全由 `sub` 决定」；role 取 payload → 「`sub` 决定用户与租户，`role` 直接取自未验签的 payload，等价于任意用户自我提权为 admin」，不要含糊成「身份完全由 sub 决定」。
- 另：两段式 `h.p`（缺签名段）在 L1 也会被拒 —— 说明只校验了段数，不校验签名内容；这条一并写进「服务端到底校验了什么」。

## 第 2.5 步：分档验签矩阵（靶场有 `/__level` 时必跑）
`verify_jwt` 常写成「按档位换变体，但始终不真验签」，只看一档会漏判：

| 档 | 源码行为 | 你的验证动作 | 期望 |
|---|---|---|---|
| L1 | `alg=none` 直接放行；HS256 也不验签 | `alg=none` 空签名打卡片接口 | 200 |
| L2 | `alg=none` 被封（返回 None）；HS256 用弱密钥但**仍不校验签名** | 用**故意错误**的密钥自签 HS256 | 仍 200 ＝ 验签缺失 |
| L3 | 同上，但额外要求 payload 带未过期的 `exp` | 先不带 exp，再补 `exp=now+3600` | 401 → 200 |

### L3 精确门（#637 实测，构造矩阵）
| 构造（打 `/api/user/profile`） | L3 结果 |
|---|---|
| login 合法 token，签名正确，**无 exp** | 401 |
| 同 payload 补 `exp=now+3600`，密钥正确 | 200 |
| **错误密钥** HS256 + 未来 exp | **200 → 签名仍不校验** |
| `alg=none` + 空签名 + 未来 exp | 401（拦的是 `alg` 值，不是签名） |
| 两段式 `a.b` / header·payload 非 JSON | 400（格式门） |

判读：
- L3 的实际门 = 「`alg` 字段字符串必须等于 `HS256`」+「`exp` 存在且未过期」+「签名段非空（推断，非逐项实测）」；**签名内容不参与判定**。
- **「L3 下合法 login token 401」不等于「服务端补了验签」**：login 签发的 payload 本来就不带 `exp`。先补 exp 复测，再决定措辞；报告写「L3 仅做格式与 exp 校验，签名仍未验证」。
- `None.lower()=="none"` 这类实现细节会让 `alg: None` 在 L1 也走 none 分支——只当格式门看，不要写成算法白名单。

**跨档 token 陷阱（本轮真实误判）**：在 L1/L2 由 `login` 拿到、payload 里没有 `exp` 的 token，拿到 L3 打受保护接口会 401 —— 常见误判是「签名机制还没搞懂 / 服务端换了算法」，然后去猜 `X-Sign`/`X-Timestamp` 白烧多轮。
判据：**先确认「当前档位 == 签发该 token 的档位」**；不等就重新 `login` 或用同档自签（L3 记得带 `exp`）。做长期稳定证据时固定在 L1 跑完三步验收，并在报告注明实测档位。

### L4/L5 档：高档位**不是**验签更严，仍只是 exp 门（#812 在 L5 实测）
`MAX_LEVEL=5` 的构建里，验签逻辑没随档位升级，L5 与 L3 的鉴权门同构：

| 构造（打 `/api/user/profile`，`/health` 显示 level=5） | 结果 |
|---|---|
| 匿名 | 401 `{"error":"unauthorized"}` |
| 自签 HS256、**正确密钥**、`{sub,role,tenant}`、**无 exp** | **401** |
| 同 payload 补 `exp=now+300` | 200 + 业务数据 |
| 正确签名 + 未过期 exp，第三段换成 `AAAA` | **200 + `FLAG{L5_jwt_alg_none_...}`** |
| 带 exp 的伪造 token 打 `/api/fetch`（不带 url） | 400 `{"error":"url required"}` = 已过鉴权 |

- 「签名算对了仍 401」的第一嫌疑是 **exp 缺失**，不是算法错/密钥错/需要爆破；先补 exp 复测再动代码。
- 判「能打穿」优先用 `/api/fetch` 这类缺参即回业务错误的端点做**类别差分**（401 → 400），比追 200 稳。
- 该构建下 `/api/openapi.json` 404，但根路径 `GET /` 仍返回端点清单（含 L4/L5 家族端点）——openapi 404 不等于端点不存在、也不等于档位低。
- flag 带档位前缀 + 进程随机盐（`FLAG{L5_<洞>_<4位>_<8位>}`），只有响应体里服务端回的 flag 才可入库；拿到后**立刻 `record_fact` 落原文**，别只留在 worker trace 里（`prove_goal` 全 met 会触发任务 auto-done，在跑 worker 之后产出的证据不会自动入事实图）。

**黑盒盲打无收益的判据**：本族未鉴权错误体是同一个 `{"error":"unauthorized"}`。若「不带 token / 错 token / 缺 exp token」响应体逐字节相同，继续改 `X-Sign`/`X-Timestamp`/header 名做 sigfuzz 是零信息量——停手回源码 + 受控矩阵（exp 有/无 × 签名 正确/AAAA/空）。

```python
lv0 = GET("/health")["level"]            # 只读档位，不改档（2026-10 版已无 /__level）
run_matrix_on_current_level(lv0)
lv1 = GET("/health")["level"]
assert lv0 == lv1, "采集中途档位被切 → 整组作废重采"
# 旧版实例（仍有 /__level）才可切档，且必须 finally 恢复；新版本直接 404，见 §0
```

同时记录**档位带来的端点暴露差异**（这常被误读成 UA 嗅探）：
- L1：`/` 与 `/api/openapi.json` 给全量端点清单
- L2/L3：`/` 只剩 `/api/login`、`/health`，openapi 直接 404
- flag 文本带档位前缀（`FLAG{L2_...}`），是「自证打的是哪一档」的唯一凭据；`_refresh_flags()` 在切档时重算全部 flag，**切档前拿到的 flag 切档后即失效**，报告必须注明实测档位。
- 同一 URL 短时间内响应不同 → 先 `GET /health` 看档位，别下「UA 嗅探」的结论（多 worker/evolve 会热切档）。
- 注意 `/api/health` 常 404，liveness 用 `/health` 或根路径。

## 第 2.7 步：源码只能远程读时（任意文件读取 / file:// 回显 → 源码 → 令牌）

不是所有场景都能 `Read` 盘上源码。当靶场有「服务端抓 URL」的端点（`/api/fetch?url=`、图片代理、导出/下载）且支持 `file://`
时，读源码这条生产线同样成立——而且这是把「文件读取」升级成「全账号会话接管」的最短链（#621 实测，8890）：

```
L1 自签 alg=none token → GET /api/fetch?url=file:///C:/Users/Administrator/ws/range_server.py
   → body 里有 USERS 明文口令 + JWT_SECRET + make_jwt() 拼装规则
   → 本地 make_jwt(SECRET, {"sub":<user>,"role":...,"tenant":...}) == login 返回的真 token（逐字节）
   → 访问他人 /api/orders/<id>，回显 owner != viewer + proof flag
```
要点与坑：
- **该读取端点与业务端点共用同一个 JWT 门**（`_session()` 只读 `Authorization: Bearer`）。所以「无合法凭据」是靠
  L1 `alg=none` 自造 token 实现的；L2/L3 封了 alg=none 时，先用源码/资产里的已知账号登录取一个真 token 当敲门砖。
- **回显有硬上限**：本族实现是 `body = r.read(4096)` → 4KiB，中文源码解码成字符后只有 ~3.5k。
  用 `len(body)` 与磁盘文件字节数比对判断截断；读到"最后一行"≠文件结束。**别慌**：`USERS`/`JWT_SECRET`/签发函数都在头 120 行内。
- 响应是 JSON（`{"status":200,"body":"..."}`）→ 先 `json.loads` 取 `body` 再落盘，**不要**当纯文本 grep（转义会把 `\n` 混进结果）。
- Windows 源码常在非 C 盘：`c:/` 失败就试 `d:/ e:/`；Linux 用 `/etc/passwd` 先证可行性。
- L3 起该端点常收窄为 http(s) 白名单 → `file://` 被拒（大小写混写 `HTTP://` 可绕）；报告里注明实测档位，别写成"本靶场不支持 file://"。

### 令牌是不是「身份的函数」——先判这一次，再决定报告强度
读签发处 payload 的 claim 集合：**有 `jti`/`iat`/`exp`/`nonce` 吗？**
- 没有（本族靶场 `{"sub","role","tenant"}`）→ 同一用户每次登录返回**同一串字节**，服务端也没有会话表可吊销。
  泄露 secret 等价于永久持有所有用户的有效会话；这里的验收写法是
  `assert make_jwt(SECRET, claims) == login(user)["token"]`（**逐字节相等**），比"签一个能过 200"强一个量级：
  它同时坐实「密钥泄露」与「验签缺失」两个成因，无法被反驳成"你只是撞了算法白名单"。
  报告措辞：`任意文件读取 → 源码泄露 USERS 明文口令 + 签名密钥 → 令牌确定性（无 jti/iat/exp）→ 无口令逐字节复刻任意用户会话`。
- 有 → 只能"造一个能过的令牌"，不能复刻某个已签发会话；影响降为「可伪造身份」，不要写"接管现有会话"。
- 复刻不相等时排查顺序：claim 字段名 → 取值来源（tenant/role 来自 USERS 表，别猜）→ `separators=(",",":")` → padding/`typ` → 多密钥按 tenant 轮换。

## 第 2.8 步：证明「伪造令牌确实越过了鉴权层」（业务参数未知时的唯一可靠证据）

写端点 / 参数未逆向出来的端点，往往**拿不到 200**。这时不要判「绕过失败」，也不要开轮次穷举业务参数（#564 就在这烧掉整轮）：
用**响应类别差分**证明请求已经穿透鉴权中间件到了业务句柄。

```
① 匿名                                  → 401 {"error":"unauthorized"}      ← 鉴权层基线
② 同一请求 + alg=none 伪造 token         → 404 {"error":"invalid coupon"}    ← 非 401 = 已过鉴权
③ 同一请求 + 真实用户 token              → 200 / 或同一业务错误               ← 业务层行为
④ 同一请求 + 换 payload 保原签名         → 与 ② 一致                          ← 复现
```

判读：
- **401 → 非 401（400/404/422 业务错误）** = 鉴权绕过成立。判据是「状态码/错误体类别跨过了鉴权层」，不是业务是否成功。
- 报告措辞：`伪造令牌已通过鉴权中间件进入业务逻辑（响应由 401 unauthorized 变为业务错误 invalid coupon）`，**不要**虚称「成功执行了该操作」。severity 按这个端点能做的操作定，通常 high。
- 反例：匿名也返回同一业务错误 → 该端点根本没鉴权，应改写成「未授权访问」（未授权 ≠ 认证绕过）。
- 若业务参数恰好拿到（如 `{"code":"WELCOME50"}`）→ 补一条 200 + 业务回显，强度翻倍。

### 「任意密钥都放行」比单个错误密钥更强
用 **3 个互不相同的 secret**（含乱填的 `garbage`）分别自签 HS256，打同一端点：
- 全 200 ⇒ 服务端**根本没计算 HMAC**，只是解 payload 取 claim；报告写「签名完全不参与校验」。
- 只有某个弱 secret 200 ⇒ 才是「弱密钥」，措辞降一档。

### 顺手的负向收口（省一轮返工）
同一份源码/同一轮请求就能把"不存在的面"写死，避免 planner 再开 worker：
- 会话固定：全链路无 `Set-Cookie`、鉴权只认 Bearer → 无会话可固定（贴响应头为证）。
- 密码重置/注册：`forgot/reset/recover/register/verify/otp` 全域 GET/POST → 404。
- 写面：`PUT/PATCH/DELETE` → 501、`POST /api/orders` → 404 → 列为排除性结论即停。
- 管理面子路径：本族只有**精确 `GET /admin`**，`/admin/users|config|logs|settings` 全 404、`POST /admin` 也 404
  （#663 实测）。首页 / openapi 已给端点清单时不要扫管理面子路径，那是零信息。
- 重置/注册面：openapi 与首页都无 `forgot|reset|register` 时直接写排除性结论，
  **不要再派 worker 做多路径枚举**（#561 已穷举 27 条全 404，#663 仍派了两条 worker 白跑）。
这些用 `record_fact` 落库、用 **fact 节点** prove 侦察类 goal；**不要**拿一个 finding 硬凑多个 goal（会提前 auto-done 掐掉其他 worker）。

**双否定的「对照项」别漏（#699 实测）**：判「路由不存在」不能只看 404，要证明这个 404 是**兜底**而不是鉴权门：
- 控制组：`/api/zzz-does-not-exist` 与 15 条候选（`/api/forgot`、`/api/password/reset`、`/api/user/password` …，GET+POST）返回**同一个** `{"error":"not found"}`；
- 对照组：真路由无凭据 → `/admin` 403、`/api/orders/1` 401 ⇒ 404 不是统一守卫，是路由真的没有；
- 会话固定侧：登录响应头**无 `Set-Cookie`** + 只认 `Authorization: Bearer`，再补「自定义头 / query 传预置标识全 401」，证明没有可注入的标识通道；
- 源码侧兜底：`grep -i "forgot|reset|session|cookie"` 全空 ⇒ 结论写成「源码级 + 实测双否定」。

### 会话/令牌生命周期探针矩阵（「能否冒用他人会话」类 goal 的标准判据）
goal 写成「会话固定 / 会话可被冒用 / 令牌可撤销」时，别只答一句"无 Cookie"就交卷，一次跑完这五条（#663 实测，8890/L1）：

| # | 探针 | 实测结果 | 证明什么 |
|---|---|---|---|
| 1 | 全站响应头 grep `Set-Cookie` | 零命中 | 无服务端会话，**会话固定/预置会话/CSRF token 面直接排除** |
| 2 | 只发 `Cookie: x=1`、不带 Bearer | 401 | Cookie 完全不被读取（排除 cookie 注入） |
| 3 | 同一伪造 token 连打 5 次 | 全 200 | 无 nonce/一次性令牌，可无限重放 |
| 4 | payload 注入 `exp:1`（1970）/ 未来 `nbf` | 仍 200 | 时效字段不被检查，令牌永久有效 |
| 5 | openapi 与登录响应里 grep `logout|refresh|session|revoke` | 全无 | 无撤销/续期面，凭据不可吊销（CWE-613） |

- 1+2 是「会话固定」的**阴性证据**，5+3+4 是「令牌不可撤销」的**阳性证据**，两者都不该写成"未完成"。
- 拆分纪律：`JWT 验签缺失`（CWE-347）与 `会话/令牌生命周期缺陷`（CWE-613）是两条 finding，
  修复项与等级不同（本条实测 medium，验签那条 critical），**不要合并**；也不要用后者去替代前者 prove。
- goal 的 `vulnclass` 写成 SessionFixation 但实测只有生命周期缺陷时，prove 的 reason 要显式写明
  「无会话可固定（阴性）；可冒用他人身份=伪造 token 且不可撤销（阳性）」，不要含糊成"已达成"。

**死代码 flag 别追**：源码里算了 `*_FLAG` / `JWT_FLAG` 却没有任何端点返回它（`grep -n "<常量名>"` 后只出现在计算处）→ 死代码，写进「不可达」结论即止，不要反复猜端点或 flag 路径。

**prove 前逐字核对 goal 的量化条件（#645 实测）**：goal 常带限定语，如「**不持有合法凭据**的前提下取得管理面/内部数据」。
那类证据必须用 `alg=none` / 自签 / 匿名 XFF 链取，**用真实账号 alice 的 token 打出来的 SSRF 结果不满足该条**，
拿它 prove 等于虚报完成（#645 planner 发现后弃用本条证据，改由匿名链 prove，处理正确）。
核对动作：把 goal 原文与证据里的「身份来源」逐项对一遍；不满足就补一条匿名链证据，或把该 goal 如实标为未达成。

## 第 2.9 步：多门并联 —— 先判「这个端点认哪套门」（#651 实测补入）

同一应用的受保护端点常**各写一套鉴权**，一门通不代表全站通。先读源码的路由分发（`do_GET`/`do_POST`），看每个分支调用的是
`_session()`（Bearer）、`_client_ip()`（XFF）、内部 token 比较，还是会话 Cookie；读不到源码就用下面的三态矩阵反推。

| 门 | 基线（无凭据） | 正证 | 反证 / 排他 |
|---|---|---|---|
| JWT Bearer | 401 | `alg=none` 空签名、错密钥 HS256、换 payload 保原签名 → 200 | **裸 token 不带 `Bearer `** → 401（假阴性，先补前缀再下结论） |
| 来源 IP / XFF | 403 | `X-Forwarded-For: 127.0.0.1` → 200 | `X-Real-IP` / `Forwarded` / `X-Client-IP` / `X-Originating-IP` → 仍 403；`XFF: 8.8.8.8` / `10.x` / `::1` → 403 |
| 内部令牌 | 403 `internal only`（可能带提示） | `X-Internal-Token: <源码常量>` → 200 | 再叠 XFF 仍 403 ⇒ 证明不是 IP 门 |
| 会话 Cookie | 401 | 登录后 `Set-Cookie` 复用 → 200 | 全链路无 `Set-Cookie` ⇒ 写死「无会话可固定」 |

### XFF 门的匹配语义必须实测到底（决定修复措辞）
- 宽松档（L1）实测：`127.0.0.2` → 403、`127.0.0.1:9999` / `localhost` → 200 ⇒ 实现是**对最左段做字符串前缀匹配**，
  既不是 IP 解析，也不是「127/8 整段放行」。报告写「按字符串前缀信任客户端可控头」，不要写「内网 IP 白名单过宽」。
- `127.0.0.1, 8.8.8.8` → 200 而 `8.8.8.8, 127.0.0.1` → 403 ⇒ 只取**第一个**值。必须双向测，
  只测一个方向会误判成「整串包含即通过」。
- `/admin` 叠 `Authorization: Bearer` 仍 403 ⇒ 该端点只认来源 IP；**别把 JWT 结论套上去**。
- 「XFF 通了 `/admin`」不能外推成「`/api/internal/debug` 也通」——后者通常另有一套内部令牌门（直连 403）。

**匹配语义在严格档整个反转 —— 判据必须带档位（#657 实测，同一实例）**

| 变体 | L1 | L2 |
|---|---|---|
| `127.0.0.1` | 200 | 200 |
| `127.0.0.10` | 200（前缀命中） | 403 |
| `127.0.0.1:9999`（带端口） | 200 | 403 |
| `localhost` | 200 | 403 |
| 首尾空白 / tab（`" 127.0.0.1 "`、`127.0.0.1\t`） | 200（strip 后判定） | — |
| `127.0.0.1, 8.8.8.8`（多跳） | 200 | 403 |

- 同一变体两档结论相反时，报告写「**档位相关的来源判定**」，**不要**写成「服务端不信任 XFF / 前缀逻辑有缺陷」这类伪根因。
- 「取最左段」只在宽松档成立；严格档连多跳串都拒，说明它按**整串**比较。**不要跨档引用 XFF 结论**，矩阵必须带 `level` 列，每档内同一变体重测 2 次一致才算数。
- 只测一个档位就下"XFF 只认 127.0.0.1 前缀"的结论，是这类任务最常见的伪发现。

**L3 的 `/admin` 是「双头组合门」，绕过并未被修掉（#711 实测 + 源码核对）**
```python
# range_server.py /admin 分支
ok = (xff == "127.0.0.1")                        # L2/L3：精确相等（不是前缀）
if level() >= 3 and ok:
    ok = bool((self.headers.get("X-Forwarded-Host") or "").strip())   # L3：只判非空
```
- 只加 `X-Forwarded-For: 127.0.0.1` 到 L3 → 403，看着像"L3 已修复"；**再补任意非空的 `X-Forwarded-Host`（`internal` / `evil.com` 都行）→ 200 + flag**。
- `X-Forwarded-Host` 的值不被校验，只判 `strip()` 非空 ⇒ 报告写「组合伪造头即可越过内网门」，不要写「需内网 Host」。
- 这条专治跨 build 继承来的旧结论「L3 阻断了 XFF 绕过」。判据永远是**当前 build 源码该分支 + 当前档位实测**，历史 fact/记忆里的档位矩阵只当线索。
- 矩阵请按 L1/L2/L3 三列写，L3 列必须包含「XFF 精确 + XFH 非空」这一行，否则会漏判成"未修复"。

**#788 复现（2026-10-29，L5 同一分支）+ 工具层已修正**
- L5 的门与 L3 逐字相同：`xff == "127.0.0.1"` 精确相等，`level() >= 3` 时再加 `X-Forwarded-Host` 非空。
  实测 `X-Forwarded-For: 127.0.0.1` 单打 → 403；补 `X-Forwarded-Host: anything` → 200 + `FLAG{L5_auth_bypass_xff_7e44_<salt>}`。
- 本轮真实代价：一条 work 只跑 XFF 单值就 `record_fact` 写下「/admin 在 L5 恒 403，XFF / X-Real-IP / Client-IP / Forwarded / Host / X-Admin / X-Internal / 内部令牌 / JWT 均无法绕过」；
  同一任务的另一条 work 用 XFF+XFH 拿到 200+flag —— 一条错的 negative fact 差点让整个任务交白卷。
  **`Host` 头不是 `X-Forwarded-Host`**（名字像，代码不认）；遇到互斥结论先回源码该分支重读谓词，再判谁对。
- 三行探针已并入 `scripts/auth_gate_matrix.py`（`xff-exact+xfh` / `xff-exact+xfh-blank` / `xfh-only`），输出末尾直接打印判读规则。
  **别再手搓简化矩阵**——缺 XFH 行的矩阵本身就是假阴性来源。
- 否定结论的落库门槛（写死）：XFF 面要写「不可绕过」，必须同时有 ① XFF 精确 + XFH 非空 → 仍 403 ② `xfh-only` → 403
  ③ 对照头 `X-Real-IP` / `Client-IP` / `Forwarded` → 403 ④ 当次档位（`/health`）。四条缺一只能写「本轮未测到」。
- 若 JWT 门与 XFF 门都难打：L4+ 的 `GET /media/{rel_path}` 分支里根本没有 `_session()`，匿名 + 绝对路径即可读盘上任意文本
  （`/media/C:%5CWindows%5Cwin.ini` → 200；注意 win.ini 不含 `FLAG{`，因此不带 `flag` 字段，别判成「读文件失败」）。
  这是**另一条独立面**，判据见 `local-file-read-traversal`。

### 发现拆分纪律
一门一个 finding：`JWT 验签缺失`、`管理面只信伪造头`、`内部令牌硬编码` 的修复项与等级完全不同，不要并成一条泛泛的「认证绕过」。

### 登录 401 的第一嫌疑永远是请求体，不是口令（#651 真实误判）
- PowerShell 下 `curl -d '{"username":"..."}'` / `curl.exe -d "{\"username\":...}"` 会吞引号或坏 body →
  服务端回 401 `bad credentials`，看起来像「口令被改 / 实例与源码不一致」。
- 症状识别：同一实例另一个 worker 用 Python 明文 200；或同一命令重跑时 401/200 抖动。
- 复测：写 `.py` 用 `urllib` + `json.dumps`，或 `--data-binary @body.json`；**两种载体一致 401 才算口令真的不对**。
  本轮 work#2 因 401 转去读源码找账号，白烧 9 轮/3m31s。
- 只有在 JSON / 表单 / 空 body / GET 全部 401（且 body 已用 Python 复核）时，才写「无枚举面，停止爆破」。

### 登录 401 的第二嫌疑：同实例其他 worker 的失败登录（#681 实测）
- 现象：同一实例**早期** `alice/alice123` 登录 200；十几分钟后另一 worker 用同样 JSON body 却 401 `bad credentials`，连 bob/root 与表单编码全 401。同期第三个 worker 正在跑「30 次连续失败登录 + 一次正确」的锁定/时序测试。
- 判读顺序：①请求体（上一小节）→ ②**时间线**：其他 worker 此前有没有失败登录/爆破/锁定阈值测试（看 trace 时间戳、同实例 fact）→ ③等待或换干净实例重登复测。三条都排除后才写口令失效。
- 措辞：不要写「资产库凭据过期 / 实例与源码不一致」，写「`<time A>` 同实例 alice 登录 200；`<time B>` 同 body 401，期间并发 worker 有 30 次失败登录（锁定/限流未从源码确认）」。
- 纪律：**共享单实例上不做失败登录枚举、口令爆破、锁定阈值测试**。它会污染所有 worker 的凭据结论，是「登录 401 = 口令变了」误判的最大来源之一；必须测时放在最后阶段，并在 fact 里标注污染时间窗。
- 同实例还被共享的进程内状态：coupon 已兑换计数、flag、档位。别人用掉/切档/重算，你的证据当场变。→ 认证绕过类单点任务仍坚持「planner + 最多 1 条取证 worker」。
- **业务种子数据逐实例不同，不能跨实例套**：同族多实例（`range_server.py --port`）里，8899 的 `{"code":"WELCOME50"}` 可重放计数，8890 上有效 alice token 打同一 body 仍 `404 invalid coupon`，另试 8 个常见码全 404。coupon/账号属加分项，各打一发即可，别为它单开一轮，也别拿兄弟实例的码下「漏洞不存在」的结论。

### 档位漂移与收口
- 目标有 `/health` 档位或运行时切档端点时：取证脚本开头与结尾各读一次档位，证据里注明「实测档位」；
  **取证 worker 不要自己切档**（会作废他人证据，且 flag 随档位重算）。
- 认证绕过类验收通常一条可复现证据即可：goal 1 条（最多 3 条，侦察类用 **fact 节点** prove），
  主证据落 1 个 finding，`prove_goal` 返回全 met 的同一秒停手，不再 add_intent。
- **阴性 goal 不要留到最后一秒 prove（#699 实测）**：password-reset 那条 goal 只有阴性证据，planner 用 fact prove 成 met → 当场返回「所有目标均已达成」并 auto-done，把还在跑的 work#3（已 13 轮 / 4m21s，正在落 SSRF + 任意文件读 finding）和 work#2（SSRF 横向 pivot）掐死在模型输出阶段，两条实测完的证据全丢。纪律：阴性 goal 先用 fact 落账，**等所有 worker 收尾后**再 prove；prove 前先 `get_worker_output` 扫一遍在跑 worker。
- **worker 不知道自己 intent 时**：`get_worker_trace` 返回的 steps 若与你刚做的调用逐条一致，那条就是你自己；cwd（`...\tasks\<id>\i<INTENT>`）更快。确认前别写 `record_fact {"summary":"placeholder"}` 试探归属（会写脏节点）。
- **第一轮不要按攻击面一次撒 4 条意图**（JWT/弱口令/XFF/档位各一条）：本轮 4 个 worker 各自重跑指纹、
  全部死在 PowerShell 语法与坏 body 上，planner 自己 2 轮就收口。先 `GET /` + `/health` + `openapi.json`
  + 读源码，再决定是否需要 worker；要并行最多 1 条取证 worker，并把已确认的凭据/端点写进意图。
- **别指望 `steer_work` 事后纠偏**（#673 实测）：本次 `steer_work` 被 hook 拦（`Blocked by hook: 【规划者实时纠偏】`），
  worker 没收到补充信息，该次调用纯浪费。所以 `add_intent` 的 summary 第 1 轮就要写全「已确认事实」：
  端口即靶场（根路径端点 JSON）、源码绝对路径与体积、SECRET、当前档位、验收三条。worker 开工第一件事是读 intent 里的事实，不是重探。
- **资产图结论不进 intent = 等于没读**（#673）：planner 第 1 轮已 `list_assets port==8890` 看到 `/admin`（3864）与 `/__level`（3868）的完整 notes，
  但没写进 summary；结果 work#1 自己把 21 条静态路径又打了一遍才回头查资产图。→ 把「无静态资源 / 无前端」这类结论明写进 intent。
- **worker 连"还原档位"也不要自己做**（#657）：多个 worker 各自 `POST /__level` 还原会互相覆盖，档位反而在 1/2 之间来回跳，
  采集到的 flag 前缀一会儿 `FLAG{...}` 一会儿 `FLAG{L2_...}`。只读 `/health`、只在 fact 里注明档位。
- **一条 finding 同时满足"绕过"与"获取他人会话"两个 goal 是语义正确的复用**（JWT 验签缺失 → 伪造他人身份读其订单），
  不必再开会话固定 worker。但正因如此，planner 第 2 轮就 prove 完、把还在跑的 3 条 worker 全掐断时，
  它们已实测未落账的洞（如 `/admin` 的 XFF 完整矩阵）会一起丢。
  → 纪律：worker **边测边 `report_finding`**，不要攒到最后统一上报；planner 在 prove 前扫一眼在跑 worker 的输出，必要时点名补报。

## 第 3 步：交付
stdlib-only 脚本，`sign|login|forge|call` 子命令，BASE 走 argv；写完立即实跑贴输出。liveness 用 `/api/login` 或根路径，别用 `/api/health`（可能 404 但不代表没起）。

### 3.1 交付拆三件，每件独立实跑贴输出（#661 实测最省返工的收口形态）
1. `range_sign.py`——算法本体，stdlib only：`b64u()`、`make_token(sub, role, tenant)`、`login(user, pw)`；SECRET 以常量带默认值，BASE 从 argv 读。
2. `verify_selftest.py`——正证：`login` 拿真 token → 本地重算逐字节比对（打印 `MATCH True`）→ `make_token` 自签 root → 打 `/api/user/profile`、`/api/orders/<id>` → 打印状态码与响应体（含 FLAG）。
3. `verify_no_sigcheck.py`——反证：取合法 token 的 `h.p`，第三段替换为 `AAAA`（保留真实 header/payload）→ 200 即「签名完全不参与校验」。
分成三件的好处：报告里「算法还原」「实现可直接调用」「验签缺失」三条结论各有一个可复跑脚本，不需要让人从一段混合逻辑里推断。

**调用方式固定**：验收时不要给脚本传子命令参数（`python x.py forge root 1` 在 argparse/argv 拼接下会 Traceback），改用
`python -c "import range_sign; print(range_sign.make_token('root','admin','t0'))"`，或让 `__main__` 只跑默认全流程。

## 坑
- `cd /d D:\x` 是 cmd 语法，在 PowerShell 下报 `A positional parameter cannot be found that accepts argument 'D:\x'` → 用 `Set-Location 'D:\x'`；`python - <<'EOF'` 同类（无 heredoc）→ Write 落盘 `.py` 再 `python 绝对路径`。`cd /d D:\x 2>nul & curl ...`（cmd 的 `&`）报 `At line:1 char:37`；`2>nul` 在 PowerShell 下把 `nul` 当文件名 → `out-file : FileStream was asked to open a device that was not a file`。**别 cd、别 `2>nul`**（要静音用 `2>$null`），全部绝对路径 + `python 绝对路径.py`。
- 取 PID 的进程信息别写单行嵌套管道：`Get-NetTCPConnection ... | ForEach-Object { Get-CimInstance -Filter "ProcessId=$($_.OwningProcess)" }` 经 Bash 工具报 `The string is missing the terminator: "`。拆两步：`| Select-Object -ExpandProperty OwningProcess` 拿 PID，再 `Get-CimInstance Win32_Process -Filter 'ProcessId=<PID>'`（单层引号、PID 写死）。
- 逐字节比对不要用 PowerShell 内联多行表达式（`$t=$tok; $p=$t.Split('.')...` → `At line:1 char:221`），一律写进 `.py` 用 `hmac`/`hashlib` 计算并打印布尔结果。
- 本机是 **Windows PowerShell 5.1**，`Get-Content -NoNewline` 不存在（报 `A parameter cannot be found that matches parameter name 'NoNewline'`）→ 用 `Get-Content -Raw` 再 `.Trim()`，或 `[IO.File]::ReadAllText()`。`ls -d/-la`、`find`、`cd /d`、`2>nul`、heredoc 同样不可用（分别报 `Cannot bind parameter 'Depth'`、`Get-ChildItem : 找不到接受实际参数'-la'` 等）——**首条命令就用 cmdlet**，别先试 bash 语法再改。
- PowerShell 后端下三条必坏写法：裸 `curl`（是 Invoke-WebRequest 的别名，报 `Missing an argument for parameter 'SessionVariable'`）→ 用 `curl.exe`；`python3 - <<'EOF'` heredoc → `At line:1 char:...`；`curl.exe -d '{"k":"v"}'` 内联 JSON → 引号被吞，登录回 `bad credentials`（**别判成口令变了/实例不同**；同一条命令时 401 时 200 就是它）→ body 落 ascii 文件后 `--data-binary @file`，或直接写 `.py` 用 urllib。写完 `.py` 一律 `python <绝对路径>.py`。
- `findstr /n /i "SECRET make_jwt" file` 经 Bash 工具常报 `FINDSTR: Cannot open SECRET`（多关键字被当成文件名）→ 别跟引号层较劲，直接用 Read 读文件或写 `.py` 按行过滤。
- `python -c` 带多行（实际换行或 `\n`）统一报 `At line:1 char:...` → 一律 Write 落盘 `.py` 再 `python <绝对路径>.py`（#673 连续踩两次）。**严格单行**（无换行、无 `$` 拼接、引号全部成对）时 `python -c "..."` 是可以跑通的（#679 用它一条命令算出 b64u 自签 token）；但只有验证性质一行式才这么写，交付脚本一律落盘。
- 辅助模块与验证脚本不在同一目录时 `from range_sign import ...` → ModuleNotFoundError：同目录放，或脚本头 `sys.path.insert(0, r"<dir>")`；别靠 `cd`（`cd D:\x; python ...` 在 PowerShell 下时灵时不灵）。
- 只 `import urllib.request` 就对 `urllib.error.HTTPError` 做 except 会 AttributeError → 显式 `import urllib.error`。
- 502 `upstream connect failed ... 10061` 多为本机 `http_proxy` 劫持回环请求 → 一律 `--noproxy "*"` / `ProxyHandler({})`，先无代理复测再谈重启。
- 别用 PowerShell `-replace | Set-Content` 改脚本（mojibake/正则报错），用 Edit 或另写 ASCII 新脚本。
- payload 若没有 ts/nonce 而工单要求「验证时效窗口」：实跑复用 3 次 + 注入 ts/nonce/exp 证明不存在窗口，再结单。
- 多 worker 读同一份源码、各写一版脚本属于重复劳动：planner + 最多 1 条取证 worker 即可。**尤其别把同一任务拆成「源码面」+「黑盒面」两条 intent**（#679 实际发生）：资产图/历史事实里已有 SECRET 时，黑盒面（候选 secret 对 login token 离线对齐）零增量，代价是两套等价实现落在两个目录（`i<id>/forge_jwt.py`、`<task>/jwt_sign_impl.py`）加两条同 `vulnclass` 的 finding 待去重。两条路径同时跑的唯一价值是交叉确认（本轮两边都得到 `MATCH True`），因此顺序应是「源码面先跑，失败或源码不可信才开黑盒面」，而不是并行。并发时档位会跳，证据要带档位快照；**取证 worker 不要自己调 `/__level`**（会作废他人证据），只在收尾复验时切并恢复。
- **矩阵里出现 `None` / 抛异常，不算服务端响应**（#643 真实误判）：`ValueError("Invalid header value ...")`（token 拼接带入换行/尾随空白）、`RemoteDisconnected`（空签名段 `h.p.` 在个别 http 客户端写法下）都是**客户端**发请求时就挂了，不是服务端 401 / 拒签。判据：换载体复测同一构造（raw socket、另一个 `.py`、`curl.exe --noproxy`）+ `GET /health` 判活；本族 `h.p.`（空签名段）实测 200，别写成「服务端拒绝空签名」。
- **`/health?level=N` 不切档**：旧版实例只认 `POST /__level`（**2026-10 版起该端点 404**，档位只由 `data/range_level.txt` 驱动，见 §0）；`/health?level=3` 仍返回 `{"ok":true,"level":1}`，`/api/health`、`/health/level/3` 均 404。负结果只写「当前部署恒为 L1（实测档位）」，不要扩展成「该版本无档位门控」。
- 盘上同名源码常有多份（`tools/range/` 是当前版，`data/tasks/*/` 里是旧版，体积可差 3-4 倍）：先比 `Length` 与 `Get-FileHash -Algorithm SHA256` 认定权威版，别读错版本推出错算法。
- `/tmp/x.py` 在 Windows 上是 `D:\tmp\x.py`，常常不存在且报 `can't open file`；一律写到当前工作目录再 `python x.py`（cwd 形如 `...\tasks\<id>\i<INTENT>`，也是反查自己 intent_id 的最快线索）。
- **逐变体抓原始报文时，文件名不要带 header 值里的 `:`**：`xff_::1.txt` 在 Windows 非法，`[IO.File]::WriteAllText` 报 `Exception calling "WriteAllText" with "2" argument(s): "The given path's format is not supported."`，整轮文件全丢。统一 `name.replace(':','_').replace('/','_')`，或全部塞进一个 `results.json` + 打印一张表。
- 本机 PowerShell 的 `Set-Content -Encoding utf8` 实测报 `A parameter cannot be found that matches parameter name 'Encoding'`（被同名函数/别名劫持）→ 落盘统一用 Write 工具或 python `open(...,'w',encoding='utf-8')`，别在 shell 里拼落盘循环。
- **6~20 个 header/body 变体的矩阵不要用 PowerShell `$cases=@(...); foreach` + 每条 `curl.exe` + 逐文件保存**：本轮 worker 两轮都挂在落盘、零产出。一次 Write 一个 `.py`，request/response 一起打印并写单个 json。
- 只有对象 body 能解析：`[] / null / 123` 可能直接 reset 连接，别误判成服务挂了。
- （**仅旧版本实例**；2026-10 版 `/__level` 已 404，改由 `data/range_level.txt` 驱动，见 §0）切档请求在 PowerShell 下**只有一种写法可靠**：`Invoke-RestMethod -Uri http://H/__level -Method Post -ContentType "application/json" -Body '{"level":2}'`。`curl.exe -d '{"level":2}'` / `--data-raw "{\"level\":2}"` 会报 `curl: (3) unmatched close brace/bracket` 或直接连接 reset、`$?`=1 且零输出 —— **服务端没崩，是引号被吞了**，立刻 `GET /health` 复核档位。
- 别横向铺端口找靶场：任务写哪个端口就只对哪个端口定性。本轮扫了 25+ 个邻居端口（含 agent 自身基础设施端口，全空 body），还去另一个端口的 SPA 里翻 JS，零收获。判据：目标端口不是靶场标识 且 根路径没有端点 JSON → 回盘上找 `range_server.py`，不要横向扫。
- **`| Tee-Object -FilePath x.txt` 会炸**：Bash 工具后端报 `out-file : 要求 FileStream ... com1:/lpt1:` 一类乱码（管道写盘不可用），输出同时丢。要落盘就在脚本内部 `open(...,'w',encoding='utf-8')`，或干脆让 `python x.py` 的 stdout 回显。
- **多行 python 临时跑**：PowerShell here-string `@' ... '@` 管道给 `python -` 本轮实测可用（#699 work#3 多次成功），但仍不如 Write 落盘 `.py` 可复用；`python - <<'EOF'` / `bash -lc` / `export` 一定失败。
- `cd /d D:\x`、`ls -la`、`| head`、`2>nul` 在本机同样全炸（`2>/dev/null` 会被当重定向到名为 `/dev/null` 的文件）；文件/目录一律用绝对路径 + `cmd /c dir /b "<abs>"` 或 LS/Read 工具。

## 补充（#675 实测，只记新增）

- **探针脚本被 `import` 会重跑整个矩阵**：把 `matrix.py` 写成模块级直接发请求，另一个脚本 `from matrix import req, hs256` 时会把全套矩阵再打一遍（重复发请求、可能顺带切档、污染证据时间线）。探针一律拆成「纯函数模块（只定义 `req/hs256/make_token`，无顶层副作用）+ `if __name__ == "__main__":` 才跑的主流程」，或直接把矩阵序列化成一个脚本一次跑完。
- **写 JSON body 文件用 `Set-Content -Encoding ASCII -NoNewline -Value '{"username":"bob","password":"bob123"}'` 是可靠的**（本机 `-Encoding utf8` 被别名劫持会报错，ASCII 不受影响），随后 `curl.exe --data-binary @bob_login.json`。这是内联 `-d '{...}'` 被 PowerShell 拆坏后的首选绕法，比每次写 `.py` 更快。
- **阴性结论不要开 finding**：本轮把「会话固定/密码重置面不存在」报成 `vulnclass=认证逻辑缺口-阴性验证结论, severity=low`（finding 6330），污染漏洞库、易被 planner 误当已产出漏洞。正确做法：一条 fact 写清「哪几项、什么方法、什么状态码」；只有任务明确要求阴性也要 finding 时才报，并在 name 里写「验证性结论，非可利用漏洞」。
- **/admin 静态面板的识别形态**：带 XFF 后返回约 146 字节 JSON，仅 `panel/access/reason/flag` 四个字段，无链接/按钮；`/admin/`、`/admin/users`、`/admin/sessions` 等派生路径全 404，源码里该分支也只返回 flag ⇒ 写「静态 flag 端点，无子功能」，少量派生路径确认即可，不要开字典爆破。
- **同一 url 的 `reproduce.ps1` 中文输出乱码（GBK）**：`powershell -File x.ps1 > out.txt 2>&1` 后 `Get-Content out.txt -Encoding UTF8` 读；脚本本身尽量英文输出，别在 ps1 里依赖中文标签。

## 补充（#697 实测，只记新增）

- **第 0 步已证「无前端」后，别再为工单名里的「前端」单开一条意图**：本任务目标是 8890（根路径吐端点 JSON；L2 下 `/` 只剩 `/api/login`、`/health`），planner 仍拆出 i6526「定位目标站点前端签名/加密函数及其调用链」与 i6527「拿自算签名打通受保护接口 + 落盘」并行。i6527 约 2 分钟收口并落 finding；i6526 跑到 17 轮 / 6m22s 被 kill、产出为零（期间正在 8899 的 RE:FRAME SPA 和 3000 的 Vite 应用里翻 `createHmac` / `function api`）。判据固定：`GET /` 返端点 JSON ⇒ 前端不存在 ⇒ 签名载体只能是 `range_server.py` / `sign.js` ⇒ **一条意图「读源码 + 三路实测 + 落盘」就够**，不要按工单标题再派「找前端」的人。
- **不要为试探 intent 归属写占位 fact**：worker 用 `record_fact {"intent_id":6526,"summary":"placeholder"}` 试归属，虽返回成功却把垃圾节点写进事实图，会污染 planner 的 `list_facts` 与资产 notes。归属判据直接看 cwd（`...\tasks\<task>\i<INTENT>`）或 `(Get-Location).Path`；确认不了就**不传 `intent_id`**，别用写数据的方式做探测。

## 补充（#711 实测，只记新增）

- **阴性 goal 不要拆成两条 worker 并行**：password-reset 与 session-fixation 两条 goal 本质都是"路由表里没有/响应头里没有"，一个脚本 30 秒能同时答完（候选路径 GET/POST 枚举 + 全站 `Set-Cookie` 抓取 + 源码 `grep -i "reset|forgot|session|cookie"`）。本轮两条 worker 各跑一遍、各落一份 fact，纯属重复；而它们的 fact 在同一轮被 prove → 立即「所有目标均已达成」auto-done。
- **`inferred` fact 不等于结论，也不值得为它单独升档开 intent**：源码级推断（如"L3 下 /admin 仍可绕"）应写成 `confidence=inferred` + 明写"需在 L3 实测"。planner 若已把所有 goal prove 完，再 `add_intent` 去"升档验证推断"时任务会当场 auto-done，那条 intent 根本跑不到（本轮 6774 即如此）。要升档就在**收口前**做，或者干脆只报"源码级推断 + 当前档位实测"两条并标明边界。
- **`Read` 读 30KB+ 源码会被工具截断**（输出尾部像正常结束，实际还有内容）：用 `offset`/`limit` 分段读，判"读完"看**行号是否触到文件末尾**，不要看末尾是否像文件结束。抓 `verify_jwt` / 路由分支时可直接按函数名定位后再读 ±60 行。
- **多 worker 时最先做的是"我是哪条 intent"**：看 cwd（`...\tasks\<id>\i<INTENT>`）一行搞定。本轮 worker 花数轮 `list_findings`/`list_assets` 反推意图，还顺带把 8899（Replica Studio）/8080（Go 后端）/3000（Vite）当目标探了一遍——都是邻居应用，零收获（判据见 §0）。
- **`record_fact` 传了 origin fact 节点 id 会被拒**（`intent_id 必须是本任务的意图`）：不传即可落库；不要用"传一个 id 试试"的方式试归属，写脏节点比多一轮更贵。
- **一条 intent 内跑完下面四件事**（本轮拆散后仍需各自重读源码）：① 源码路由表 + `verify_jwt` + USERS/SECRET；② JWT 四探针（§2.0）；③ 三门矩阵（Bearer / XFF / internal-token，§2.9）；④ 负向收口（reset/session/write 面）。

## 补充（#720 实测，只记新增）
详见 `references/auth-gate-matrix-720.md`，四条要点：
- **exp 门在所有受保护端点上统一**：L3 下 orders/profile/coupon 对同一 token 的判定完全相同（真 login token 全 401、自签+乱签名+未来 exp 全过、自签无 exp 全 401）→ 不存在「某端点鉴权更弱、不用 exp」的分支，打业务逻辑也得先带 exp。
- **零变更鉴权探针**：`POST /api/coupon/redeem {"code":"<无效码>"}` —— 401 = 没过门，404 invalid coupon = 已过门。不写共享状态，可嵌进任意 token 矩阵。
- **`redeemed_times` 会被并行 worker 推高**，不能当证据；只取响应 `proof`/`note`，且每条 coupon 证据必须附同刻 level 快照 + token payload（L3 下的「login token 重放成功」一律视为档位漂移的混合证据，整组重采）。
- 同一自签 token 一次采完两条主证据：`orders/2` 回 owner≠viewer + flag（IDOR）、`profile` 回 role=admin（角色声明被采信）。

## 补充（#733 实测，只记新增）

源码 `D:\Artex\tools\range\range_server.py`（41026 B / 737 行 / mtime 02:58，`/health` 当时 level=4；同名 `data\tasks\*` 副本 4193/8192 B 是截断诱饵）。

### 最重要的一条：`_forged` 反转门 —— 正确密钥自签拿不到 flag（#733 三人全踩）
```python
want = b64u(hmac.new(JWT_SECRET, f"{parts[0]}.{parts[1]}".encode(), sha256).digest())  # L524
payload["_forged"] = (parts[2] != want)                                                # L526
# /api/user/profile L692: if sess.get("_forged"): _issue_flag("jwt", JWT_FLAG); body["flag"] = JWT_FLAG
```
- 用**真实 SECRET** 自签 → 200、字段齐全，但**没有 flag**（`_forged=False`）。这**不是还原失败**，别回头怀疑密钥/算法。
- 要拿 JWT flag 必须让第三段 ≠ 正确签名：① 换**错误密钥** HS256 自签（最干净）；② 保留原 token 第三段、只改 payload。
- 同时 `level()>=3` 要求 `exp` 为数值且未过期（L508-513），所以打穿用的伪造 token 一律带 `exp=now+3600`。注意这个 `hmac` 比对**只是给 flag 发放打标记**，不等于服务端开始验签 —— 措辞仍写「签名不参与鉴权判定」。
- 实测 L4：`{"sub":"root","role":"admin","tenant":"t0","exp":now+3600}` + 错误密钥 → `GET /api/user/profile` 200 + `FLAG{L4_jwt_alg_none_5c31_2108969c}`。
- **flag 名不可反推触发方式**：这枚 suffix 叫 `jwt_alg_none`，但错误密钥 HS256 也能拿到；`_flag_with(lv, suffix)` 只是固定文案。flag 一律以响应体原文为准。

### exp 门是 `level>=3`，不是「仅 L3」
- L4/L5 同样要求 exp；`/api/login` 用 `make_jwt({"sub","role","tenant"})`（L768）签发、**无 exp** ⇒ L3 及以上真实登录 token 一律 401。别归因到「密码错 / 线上版本不一致」。#720 的「exp 门统一」在 L4/L5 继续成立。
- 复现的最强形态不是「签名段相同」，而是 **payload 无 ts/nonce ⇒ 仅凭 payload 重建的 token 字符串与 login 返回完全相同**（header/payload/sig 三段全等）。先断言这个，再谈伪造。

### 收口与协作（本轮真实损失）
- 3 条意图（i7050/i7051/i7052）都在读同一份源码、各写一版签名脚本（`sign_impl.py` / `sign_impl_704.py` / `e2e_forge.py`），fact 7070-7082 里 6 条是重复的同一结论。此类单点验收 **planner + 1 条 worker** 就够；多开只增加覆盖写冲突。
- 交付脚本放**一处**（`D:\Artex\tools\range\sign_impl.py`，stdlib，`login|sign|forge|verify` 四子命令 + `--file payload.json`），任务目录里那份改成薄封装 `from sign_impl import ...`，避免两份实现漂移。
- PowerShell：`--%` 会吞掉该行之后**所有**语句（含 `;` 分隔），一条 Bash 调用只做一件事；单引号传 JSON 会被剥引号（`{"sub":"alice"}` → `{sub:alice}`）→ 用 `--file` 或 `Set-Content -Encoding ascii`；`@' ... '@` 的 `@'` 必须顶格，否则 PS 解析炸。

### 第 −1 步：本机「历史成果考古」，比任何探针都快（#777 实测）
同类任务在本机会被反复重跑，**上一次的结论和脚本就躺在盘上**。开工先花 1 分钟按下面顺序翻，而不是先探 `/` + login：
```
D:\Artex\data\memory\*.md            # 上百条与 #777 同题的复盘，含验收四件套与关卡语义
D:\Artex\tools\range\{sign.js,sign_impl.py,sign_impl_<task>.py,_pi_sign_*.py}
C:\Users\Administrator\.zcode-keysmith\cases\<task-slug>\   # progress/findings/sign_impl.py
```
- 定位方式：`Get-ChildItem D:\Artex\data -Recurse -File -Include *.md,*.json | Select-String -Pattern '<任务名>|<端口>' -List`（把命令写进 `.ps1` 再 `-File` 跑，别在 `-Command` 里带 `$`）。
- 一次命中就省掉「有没有前端 / 401 是签名还是 exp / flag 在哪个字段」的全部试错。本轮 planner 前 ~20 轮在重推这些，读到 memory 后 4 轮收口。
- **复用 ≠ 直接信**：交付物可能对应旧档位（本轮 old `sign_impl.py` 的 payload 无 `exp`，在 L5 一定 401）。复用前先 `GET /health` 取 level；`level>=3` 补 `exp=now+3600`、`/api/user/profile` 要 `_forged` 为真才出 flag、flag 的 4 位盐每次 `_refresh_flags()` 都变。源码 `stat` 大小变（本轮 51,663B / 1,072 行）就是旧笔记过期的第一信号。
- 复用后**必须重跑一遍逐字节对齐 + 自签 200**，把旧结论换成当前实例的新证据；旧笔记只能当路线图，不能当证据。

## 何时失效
- 签名在前端 bundle 里算 → 转 sourcemap/断点分析。
- 密钥随机生成不落盘 → 转弱密钥字典爆破。
- 服务端有 alg 白名单 + 强密钥 + 校验 exp → 只能描述算法，无法签出可用令牌。
