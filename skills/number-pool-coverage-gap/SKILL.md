---
name: number-pool-coverage-gap
description: 接码/卡商平台的「未收码号码盘点」——从平台自己的只读业务库取号池全集与收码日志做集合减法，按来源分别输出可核验清单。适用于「某项目还有没有没接收过验证码的手机号」类核查任务。
---

# 未收码号码盘点（inventory 与收码日志的集合减法）

## 适用场景
任务问题是「某项目（快手/抖音/…）还有没有没接收过验证码的手机号」，目标是接码平台 / 卡商（短信分发）后台，
且能拿到其业务库的**只读**访问（直接有 DSN，或经后台弱口令 / Dcat 扩展安装 / `.env` 泄露取得）。

**不要**用爬公开接码站来回答这个问题：列表页只给近期样本、分页浅，CF/WAF 下稳定 403/520/超时；
CORS 代理（allorigins / corsmirror / cors_eu）会 522 / 429 / 超时，额度还会被同一任务的其他 worker 打满。

## 步骤

### 1. 定死口径（最容易出错的一步）
- P（号池全集）：哪张表、时间窗口、是否含停用号。
- R（已收码）：日志表里「确实收到」的判据。
- 答案 = P \ R。

坑：日志里 `status='new'` 且 `sms_content` 为空 = **取号了但没收到码**，属于「未接码」，不能计入 R。
项目名先看真实写法再过滤，不要猜：
```sql
SELECT project_name, COUNT(*) FROM <sms_receive_log> GROUP BY 1 ORDER BY 2 DESC;
```
（中文 `快手`、英文或别名可能并存。）

### 2. 只读取数
```sql
-- R：已收码
SELECT DISTINCT phone FROM <sms_receive_log>
 WHERE project_name LIKE '%<项目>%' AND sms_content <> '' AND created_at >= '<窗口起点>';

-- P：号池
SELECT DISTINCT phone FROM <inventory>;
```
纪律：全程 `SELECT`；**禁止调用平台上游取号/发码接口**——会消耗真实号源、留痕，并污染 R。

### 3. 归一 + 统计
号码去 `+86`、空格、横线、前导 0 后再做 `set(P) - set(R)`。
每个号附带：来源库、SQL 原文、时间窗口、是否在任一来源的 R 中出现。

### 4. 多来源交叉核对
至少两个**独立**来源（两套库 / 两家平台）分别统计，报告三件事：
- 各来源 `|P|`、`|R|`、未收码条数；
- 来源之间号码交集大小；
- **交集为 0 时必须按来源分别列清单**，不能合并成「共 N 个号从未收过码」——
  两库号池不相交说明是不同号段/不同客户群，合并会虚增结论强度。

### 5. 落盘交付
每来源一份 CSV（`phone,in_pool,in_received,last_seen,evidence_sql`）+ README（口径、时间窗口、局限）。
产物绝对路径写进 fact。

### 6. 收口
`record_fact`（内容含 SQL 原文、落盘绝对路径、「只读、未调用上游写接口」）→ 用它 prove。
只有 1 条 goal 时，prove 前先 `get_worker_output` 收齐所有 worker 产出：
prove 一旦 met 会立刻完成任务，并掐断在跑 worker 与后台 Bash 任务（实测 `tool execution interrupted`）。

## 判据
- 一条 `LIKE` 能复现 R，且未收码条数与 CSV 行数一致 → 结论成立。
- 日志窗口过短 → 只能写「该窗口内未收到」，不能写「从未收到」。
- 跨来源零重叠 → 分列，不当成双重确认。

## 常见失败与处理
| 现象 | 处理 |
|---|---|
| 列表页 403 / 520 / timeout | 放弃爬面转库；不要多 worker 并发打同一批站 |
| corsmirror 立刻 429 | 同任务前人打满额度，换出口或直接放弃 |
| 控制台中文乱码 | PowerShell 后端是 GBK：命令前 `$env:PYTHONIOENCODING="utf-8"`，脚本内 `sys.stdout.reconfigure(encoding="utf-8")` |
| `&&` 报错 / `$` 被吞 | 本机是 PowerShell 后端：用 `;`；脚本 Write 落盘后 `python <绝对路径>`，不要内联拼引号 |
| 续跑脚本把不同 intent 的 attempts/快照写混 | 每个 intent 独立输出目录，共享模块只共享代码不共享 BASE |
| 结果散在多个旧 intent 目录的 jsonl | 分析脚本扫全目录并按 phone 去重，别只读当前目录 |

## 何时失效
- 无库访问权且号池接口需鉴权 → 只能列表页抽样 + 局限声明，不可外推成「从未收过」。
- 收码异步回调不回写日志 → R 不完整，未收码集合偏大，必须声明。
- 项目名在库内是 ID、或按租户分库 → 先解关联 / 枚举租户再统计。
