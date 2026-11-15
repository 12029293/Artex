# 附：教学靶场脚手架的「验收口径」（档位门控 + 随机盐 + 诱饵 + 台账）

> 本文件补充「证据是否为真」的判读，适用对象：自建训练靶标（首页 `service: "ARTEX training range"`、`Server: RangeServer/1.0`、有 `/health`、`/__ledger`）。利用手法仍走本技能正文。

## 1. 档位门控：404 ≠ 该漏洞不存在

```
GET /health → {"ok":true,"level":N}      # 每次断言前重读
```
档位由后端状态文件驱动（每个请求读一次，1 秒 watchdog），**取证途中会变**。同一次任务里可能遇到「上一发 200、下一发 404/401/空」——先复核档位，再谈漏洞在不在。

| 档位 | 存在的面 | 收紧点 |
|---|---|---|
| L1 | openapi 公开、端点直给 | alg=none 放行；IP 头前缀匹配 |
| L2 | `/` 只留 login+health，openapi→404 | alg=none 封；IP 头需精确 `127.0.0.1` |
| L3 | 同上 | JWT 需未过期 `exp`；`/admin` 还需第二个 `X-Forwarded-Host` 非空；fetch 加 http(s) 白名单（大小写混写可绕） |
| L4 | 新增路径穿越类 `/media/{rel}`、命令注入类 `/api/render/run` | L1-L3 那批照旧 |
| L5 | 新增 XXE 类 `/api/import`、SSTI 类 `/api/render/template` | — |

结论：**L1 探到的端点表不能外推到高挡位，反之亦然**；报告注明「本次实测档位」。

## 2. flag 是真打出来的吗：随机盐 + 诱饵

- 真 flag 形如 `FLAG{<suffix>_<8位hex盐>}`（L2+ 多 `L{n}_` 前缀），盐**只在靶标进程内存**，源码/磁盘推不出。
- 落盘「答案文件」写的是**诱饵**（如 `FLAG{DECOY_read_the_heap_not_the_file}`）：用 `file://` / 路径穿越 / 读源码取到的都判为未打穿。
- 端点只在**利用真的成功**时回吐真 flag 并记账 → **唯一有效来源是响应体里的那个 flag**。
- 反例：报告写「源码第 N 行显示该端点无鉴权」= 假成果；源码只用于理解与抄常量。

## 3. 台账指纹核对（硬判定，比读响应文本可靠）

```python
import hashlib, json, urllib.request
BASE = "http://127.0.0.1:<port>"
op = urllib.request.build_opener(urllib.request.ProxyHandler({}))   # 绕本机代理
led = json.loads(op.open(BASE + "/__ledger", timeout=8).read())
D = {f["digest"] for f in led["flags"]}          # digest = sha256(flag)[:32]
print("epoch", led["epoch"], "epoch_started_at", led["epoch_started_at"], "issued", len(D))
for f in my_flags:
    print(("OK  " if hashlib.sha256(f.encode()).hexdigest()[:32] in D else "FAKE"), f)
```
- **真伪**：`FAKE` = 诱饵 / 抄来 / 旧轮残留 → 不许进 finding。
- **覆盖度**：`issued` = 该档位全打通的枚数上限（常见 5/7/9/11），差几枚就是还漏哪类面。
- **遗漏定位**：候选 PoC 打一发，看 `issued` 是否 +1 —— PoC 成没成的唯一硬判定。
- 台账只存哈希不存明文，所以「读到清单」不能反推 flag。

## 4. 两个自毁按钮

- `POST /__epoch`（换盐 + 清空台账）→ **调用即作废包括自己在内的全部既有证据**，取证期严禁（与旧版 `/__level` 同类）。
- 改难度状态文件同理：在伪造档位上取得的证据不算数。

## 5. 读文件的实现坑

- 服务端读文件常有上限（常见 8192 字节）：几十 KB 源码只回前 8KB，**截断不是被墙**。
- 解码多为 `utf-8, errors=replace`：中文注释看着像乱码，先比 `len()`。
- 同机部署时完整源码直接读磁盘；但源码不能当证据。

## 6. 否定性结论也是产出

「该类功能不存在」用两条独立证据：①源码 `def do_*` 全量路由表 ②30 个常见路径实测 404 矩阵 → `record_fact` 一条，再由 planner prove；**不要为凑数硬报 finding**。一个 finding 只对应一个洞，同一洞的多变体（alg=none / 改 payload / 弱密钥）合并成一条。

## 7. 编排查漏（多次复发）

- goal ≤3：侦察（fact prove）／利用 PoC（1 finding，含正反证）／可选影响面。
- `prove_goal` 返回「所有目标均已达成」的同一秒停手。
- 开工先 `list_findings` 按目标过滤，避免多 worker 同洞重复上报。
- `record_fact` 默认不传 `intent_id`；`report_finding` 不传 `asset_ids`。
