# 增量补充：档位化目标的端点台账与鉴权矩阵（与差分取证互不替代）

> 本文只补 SKILL.md 未覆盖的一层：**当端点暴露量与鉴权结果本身随运行时状态变化时，怎样让"完整清单 + 鉴权标注"这个交付物站得住**。
> SSRF 差分取证（直连 vs 经 fetch）仍以 SKILL.md 正文为准，本文不重复。

## 触发条件（30 秒判定）
```python
GET /health   -> {"ok":true,"level":1}      # 出现 level 字段 = 档位化目标
GET /        -> {"service":"...","endpoints":[...]}
```
没有 level、也没有可匿名调用的开关型 meta 接口 ⇒ 本文不适用，按一次性清单做即可。

## 纪律 1：每批探测前后各读一次 /health
两次档位不同 ⇒ 整批证据作废重跑。异常现象的第一诊断顺序固定为：
`档位被改` > `凭据过期` > `口令猜错` > `来源头/UA 嗅探`。

实测教训：同一目标同期产出了两条互相矛盾的事实——一条说"文档端点 200、7 条路径"，一条说"文档端点 404、无文档"。真实原因是采样时档位不同（宽松档开文档、高难度档关文档），不是服务改了。

## 纪律 2：清单按档位取并集
- 先降到最宽松档取"存量全集"，再逐档记录"哪些端点在该档消失/降级"，两件事分开写。
- 文档端点 404 ≠ 没有文档端点；`/` 自述表也会随档缩水（实测 7 条 → 2 条）。
- 三源并集：`/` 自述 ∪ 文档端点（`/api/openapi.json`、`/openapi.json`、`/swagger.json`、`/api/docs`、`/v2/api-docs`） ∪ 猜路径（`/health`、`/admin`、`/__level`、`/api/internal/*`、`/actuator`、`/debug`）。
- 收尾差集必须为 0：三源并集 == 资产库 endpoint 数，否则不许写"完整"。

## 纪律 3：鉴权矩阵 = 端点 × 档位 × 4 变体
变体固定：无凭据 / `X-Forwarded-For: 127.0.0.1`（附 `X-Real-IP`、`Client-IP` 对照）/ `alg=none` 空签名 / 弱或静态密钥自签（高难度档补未过期 `exp`）。

实测同一份代码跨档差异（必须逐档验，禁止跨档照抄）：
| 面 | 低档 | 中档 | 高档 |
|---|---|---|---|
| 管理面板 + XFF | 403 | 200 | 403（还需另一个来源头非空） |
| 令牌 alg=none | 放行 | 拒 | 拒 |
| 令牌弱/静态密钥 | 放行 | 放行 | 需 `exp` 未过期 |
| 匿名 meta 接口 | 200 | 200 | 200 |

每条结论后面必须挂「实测档位」，否则读者会以为是普适结论。

## 纪律 4：同一目标只留一个执行者报 finding
实测：两个执行者各自把同样的 6 个洞报了一遍，产生 12 条 finding 记录、6 个真洞，后续复核与 prove 全被噪音干扰。
- 报前先 `list_findings {}`；已有 confirmed 就直接引用节点 id。
- 资产 `insert_assets` 按 url+method **upsert**（同 URL 返回同一 id），可往 `params[{location:"note", name:"auth_status_<date>", value:"..."}]` 补档位化鉴权结论，不会造重复端点。
- `record_fact` 支持批量 `{"facts":[{summary,detail},...]}`，一次落多条；`intent_id` 默认不传。
- 台账五列：`路径 | 方法 | 鉴权要求 | 实测码 | 成立档位`。

## 工具层面（PowerShell 后端，本轮再次踩满）
只用 `python -c` / python here-string / Write 落盘 `.py` 再 `python C:\abs\x.py`。
禁用：`export`、`ls -la`、`head`、`printf`、`for x in a b; do ...; done`、`python - <<'EOF'`（`<` 是 PowerShell 保留字）。
JSON body 一律 `json.dumps`；回环请求带 `ProxyHandler({})` / `--noproxy "*"`。
