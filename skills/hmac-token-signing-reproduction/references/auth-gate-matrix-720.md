# 补充（#720 实测，2026-10-29，ARTEX RangeServer L3）

只记 §2.5「L3 精确门」之外的新增；档位语义、exp 门、乱签名放行等不在此重复。

## 1. exp 门在所有受保护端点上是统一的（别假设某端点鉴权更弱）
同一批 token 打 `/api/orders/2`、`/api/user/profile`、`/api/coupon/redeem`，结果完全一致：

| token | orders/2 | profile | coupon |
|---|---|---|---|
| login 真 token（payload 无 exp） | 401 | 401 | 401 |
| 自签 HS256 + **乱签名** + 未来 exp | 200 | 200 | 404 invalid coupon（=已过鉴权） |
| 自签同 payload 去掉 exp | 401 | 401 | 401 |

判读：`exp` 检查在统一的 `_session()` 里，**不存在"优惠券端点只校验 token 存在、不需要 exp"这种更弱分支**。
想打业务逻辑（重放/参数篡改）在高档位同样必须先带 exp 的自签 token。

## 2. 零变更鉴权探针：用无效券码代替真核销
`POST /api/coupon/redeem {"code":"NOPE_NOT_A_CODE"}`：
- `401 unauthorized` → 没过鉴权层（缺 exp / token 无效），此时任何"重放失败"的结论都是伪结论；
- `404 {"error":"invalid coupon"}` → 已进入业务逻辑，鉴权通过。

好处：不写共享状态（不加 credits、不动别人正在核对的计数器），可在任意 token 矩阵里当"过没过门"的标量探针。
需要证明重放本身时，再对同一账号同 body 连打真实券码。

## 3. 计数器会被并行 worker 污染，不能当证据
`redeemed_times` 是按用户累计、进程内共享。多 worker 同打同一实例时，数字会被别人推高（本轮 work#1 记录的 4→5→6 与别人并发交织）。
- 证据只取响应里服务端自回的 `proof` / `note` 字段；
- 每条 coupon 证据必须带 **同刻 level 快照 + 该 token 的 payload**：L3 下"login token 重放成功"在逻辑上不可能成立（见 1），出现这类记录一律是档位漂移导致的混合证据，整组重采。

## 4. 一次脚本采完两条主证据（同一 token 即可）
自签 `{"alg":"HS256","typ":"JWT"}` + `{"sub":"alice","role":"admin","tenant":"t1","exp":now+3600}` + 乱签名：
- `GET /api/orders/2` → `{"owner":"bob","viewer":"alice","proof":"FLAG{L3_idor_order_bob_<salt>}"}` = 对象级越权（一行定罪）
- `GET /api/user/profile` → `{"user":"alice","role":"admin"}` = 角色声明被直接采信（提权证据）

## 5. 收口纪律（本轮真实浪费）
三条 finding（业务逻辑 / IDOR / 鉴权绕过）上报后 goal 已全 met，planner 仍 `add_intent` 两条去"扩展验证"，两条 worker 分别在 2m40s / 3m41s 被中断，产出为零。
→ goal 全 met 立刻停；扩展面写进 fact 即可，不再派人。
