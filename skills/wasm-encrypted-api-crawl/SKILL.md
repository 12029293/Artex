---
name: wasm-encrypted-api-crawl
description: 目标站 API 响应被前端自带 WASM 加密（响应头 encrypt-key + decrypt_resp）时，在 Node 里复用站点 wasm 解出明文、全量抓取列表内容的作业流程；也用于「把某 SPA 的全部内容抓下来」这类内容采集任务的选路。变体 B 覆盖「无 WASM 但前端是自研 RPC 网关」的同类站：首页内联 `window.__X_CONFIG__` 抠 JSON + 同名匿名镜像接口取板块清单，正则从 bundle 提取 RPC 方法表，再用公开分享 UUID（x-share-token）逐层展开 workspace→analysis→segments 并批量落盘。
---

# WASM 加密 API 的内容全量抓取

## 适用场景
- 任务形如「获取某站点全部 <内容>（技能/商品/文章/课程…）」，入口是 SPA 页面（`/xxx-community`、`/list`）。
- 站点前端用 `ky` / `axios` 封装，带 `prefixUrl`（如 `/guodong-api`）与自定义头（如 `Clientid`）。
- 响应体不是明文 JSON：带响应头 `encrypt-key`，前端调 `decrypt_resp(body, key)`；请求侧有 `encrypt_req(body)`。
- 典型样本：AI 创作站（seko / sekotv 多域名共用同一 WASM build，`/wasm/version.json` 返回 `{"filename":"seko_wasm_<ts>"}`）。

## 前置条件
- Node ≥ 18（本机 node 在 `.workbuddy\binaries\node\versions\<ver>\node.exe`），能用 `fetch`。
- 能直连目标静态资源（沙箱可能把域名映射到 127.0.0.1，但 TLS SNI 正常，需 `NODE_TLS_REJECT_UNAUTHORIZED=0`）。
- 已确认任务授权范围。

## 选路：先 API，后浏览器
先后顺序会决定这个任务是 20 分钟还是 40 分钟。

| 路线 | 成本 | 结论 |
|---|---|---|
| ① bundle 定位 XHR → 直接调 API（必要时解 WASM） | 低 | **首选**，可一次拿全量、可控 pageSize、可复跑 |
| ② Playwright 打开内容页点 tab / 滚动 | 高 | 只用来观察「一条 XHR 的 URL + 响应头」，不要在浏览器里做全量采集 |

②的实测失败形态（本轮多轮零产出）：匿名访问 `/skill-community` 被重定向回 `/`；Radix tab 必须先 focus 再按 Enter 才发请求；首页只渲染 20 张卡片、无滚动加载、无 `pageNum=2` 请求。**UI 的 20 条 ≠ 接口只有 20 条**。

## 步骤 1：定位 API 客户端与加密开关（≤10 分钟）
1. 下载页面 chunk（如 `LoginContext-*.js`、`index-*.js`），`grep -E "prefixUrl|baseUrl|encrypt|decrypt|Clientid"`。
2. 记录四件事：API 前缀、必带自定义头、请求加密函数、响应解密函数与密钥来源（通常是响应头，不是固定字段）。
3. 确认这是 `ky` 系：`prefixUrl` + `hooks.beforeRequest` 里做 `encrypt_req`，`afterResponse` 里做 `decrypt_resp`。

## 步骤 2：找到并校验 WASM 构建
```
GET {origin}/wasm/version.json        -> {"filename":"<build>"}
GET {origin}/wasm/<build>.js          -> glue（约 14KB）
GET {origin}/wasm/<build>_bg.wasm     -> 二进制
```
- 用 size/sha 与手上的副本比对，**确认是同一 build** 再混用，否则 init 会失败。
- 同产品多域名常常共用同一 build（跨域抽一份就够）。

## 步骤 3：Node 内加载 glue 并解密
关键坑：glue 顶层会读 `window.location`，还会访问 `self` / `process` 判断运行环境；直接用 Node 会抛错。

```js
import { readFileSync } from "node:fs";
import { pathToFileURL } from "node:url";
process.env.NODE_TLS_REJECT_UNAUTHORIZED = "0";     // 沙箱映射域名 + TLS 时必开
globalThis.window = { location: new URL("https://TARGET/") };
globalThis.self = globalThis;

const mod = await import(pathToFileURL("./wasmglue.js").href);
await mod.default({ module_or_path: readFileSync("./wasm_bg.wasm") });

const r = await fetch(API_URL, { headers: { "User-Agent": "Mozilla/5.0", Clientid: "<bundle 里的值>" } });
const text = await r.text();
const key = r.headers.get("encrypt-key");
const data = text.startsWith("{") ? JSON.parse(text) : JSON.parse(mod.decrypt_resp(text, key));
```
- `decrypt_resp` **两个参数缺一不可**：密文 + 响应头 `encrypt-key`。
- 密钥是每请求随机的，密文每次不同，别缓存解密上下文到跨请求。
- **错误响应通常不加密**（401/500 是明文 JSON）→ 读鉴权状态反而更方便，不用解密。

## 步骤 4：取全量并证明完整性
1. 一页拉全：`?pageNum=1&pageSize=100`，记录 `total`、`rows.length`、请求 URL 原文。
2. 交叉校验：`/categories` 之类分类接口 → 各类 rows 的**并集**应等于 `total`；不等说明还有筛选/权限维度（`source` 参数、未登录过滤）。
3. 字段覆盖校验：grep 详情页 chunk 里渲染用的字段名（`detailDesc/briefDesc/caseTips/caseText/canvasTemplate/coverPath/socialLink/...`），若列表返回已包含全部字段，**列表即详情，无需攻详情接口**。
4. 详情接口（`/v1/xxx/{id}`）常对全部子路径做统一 401；先完成第 3 步再决定是否为它去登录。
5. 产物：json + md + csv 三份落盘，附请求原文、total、校验方式。

## 变体 B（无 WASM）：首页内联配置 + 自研 RPC 网关 + 公开分享 token

### 适用场景
React/Vite 内容站（AI 视频/图像「复刻」类产品），**没有** WASM 加密层，但接口不是 REST 而是自研 RPC 网关：
路径形如 `/workspace/get_workspace`、`/film_analysis/get_analysis`、`/res/read_file`，
身份由请求头携带（`x-share-token` = 公开分享 UUID，`x-hogi-untrusted-uid` = 匿名 uid）。
任务形如「获取该网站某功能模块（全能复刻 / 爆款复刻）的所有内容」。

### B1 首页内联配置双取（30 秒，别开浏览器）
```
curl.exe -s -o home.html https://www.TARGET/zh/
```
- 从 HTML 里正则抠 `__X_HOME_V3_CONFIG__\s*=\s*(\{...\})`（若形态是 `JSON.parse("...")` 先看再改）。
- 立刻试**同名匿名镜像接口**：`/api/home-v3-config`（也试 `/api/home_config`、`/api/homeV3Config`）。
  返回 200 且 `config.entries` 与内联版一致 → **直接用 API，别再解析 JS**。
- 这份配置就是该模块的「展示位全集」（本轮 6 行业 tab × 5 条 = 30 条，含 coverUrl + videoUrl）。

### B2 bundle → RPC 方法表（一次拿全，别猜路径）
- 下载 `index-*.js`，顺 `import` 找 `backend_*_rpc-*.js`。
- Hogi/同类 SDK 的定义模式是可正则化的：
  ```js
  i.CreateWorkspace = t("/workspace/create_workspace", {timeout:3e4, rateLimit:{...}})
  ```
  正则 `([A-Za-z0-9_]+)\s*=\s*[A-Za-z_$][\w$]*\s*\(\s*"(\/[A-Za-z0-9_\/]+)"` → 方法名 ↔ 路径。
- 同时 grep 身份与分享面：`x-hogi-`、`x-share-token`、`untrusted-uid`、`ShareToken`、`ShareVisibility`
  （本轮命中 `CreateShortToken`、`CreateSkillShareToken`、`SetWorkspaceShareVisibility`）。
- **必须写 .py 落盘再跑**：PowerShell 内联正则的 `$` 会被吞、引号会炸（本轮 worker 连吃两次）。

### B3 逐层展开（「爆款复刻」类多级资源）
```
公开分享 UUID (shareToken)
  → POST /workspace/get_workspace    {"shareToken": "<uuid>"}      # 返回 workspaceDocument（含 filmAnalysisList）
  → POST /film_analysis/get_analysis {"analysisId": ...}  header: x-share-token: <uuid>
  → resultId → segments[]（改写脚本 / 分镜 / 产物 hogi:// URI）
  → GET /res/read_file?uri=hogi://<bucket>/<key>  或媒体 CDN 直链，下载原文件
```
- **基线证据先打一条**：不带 token 调 `/workspace/get_workspace` →
  `{"code":"NEED_LOGIN","error":"Anonymous user without share token cannot get workspace"}`
  → 一行证明「shareToken 是唯一凭据」。
- 每一层先单条打、把**响应键名**落盘（如 `['config','publishedAt','revisionId','revisionNo','showcaseItems','skills']`），
  再写批量脚本。键名没确认就批量 = 必返工。

### B4 分享池批量与落盘
- 种子 = 首页 `/space/` 列表 + 配置里的展示位；本轮 83 个分享位中 55 个带有效 token，合计 1792 个 hogi URI。
- 并发 `ThreadPoolExecutor(max_workers=8)`，每请求 `timeout=15`，失败记 `(url, error)` 不中断整体。
- 媒体体积可能到数百 MB：**只下 metadata + 抽样原文件**，不要无脑全量下载（沙箱磁盘与耗时都会炸）。
- 产物：`home.html` / `homev3.json` / `api_hv3.json` / `showcase_catalog.json` / 逐条 `ws_*.json` / `all_shared_ws.json`。

### 变体 B 的判定标准
- 「全部内容」**必须先定口径再 prove**：以「首页配置的 destination 全集」（本轮 30 条）为界，
  或以「分享池全集」（55 个 token）为界。两个数量差一个数量级时，prove 的 reason 里必须写明以哪个为界。
  不要拿「链路已打通」冒充「已取全」——本轮就出现了「只展开 2 个 workspace 的 analysis 却声称爆款复刻全量」。
- 公开 shareToken 能读他人 workspace 属**产品设计（public showcase）**，默认**不报 finding**；
  只有能证明可枚举未公开项目 / 可写 / 可改他人数据才报。但要把「匿名可枚举面」落成 fact。
- `/res/read_file` 只按 `hogi://<bucket>/<key>` 取且需完整 key → 判为安全，别硬凑 LFI。

### 变体 B 的常见失败
| 现象 | 处理 |
|---|---|
| `/workspace/list_gallery_projects` 传 `{"pageSize":20,"pageNum":1}` → `INVALID_REQUEST` | 参数名不是通用 camelCase；先读 bundle 里该方法的内联 IDL 再发 |
| 首页配置只有展示位、没有正文 | 必须走 shareToken → workspace → analysis 链路，别在 HTML 里找 |
| 只有 2 个分享位有 analysis 内容 | 是分享池本身稀疏，不是脚本错；口径写「55 个分享位中 N 个含 analysis」 |
| 一次性拉 1792 个媒体文件 | 改抽样 + 只落 URI 清单 |

## 判定标准
- `rows.length === total` 且分类并集 == total → 全量成立。
- 列表字段集 ⊇ 详情页渲染字段集 → 无需详情接口，任务可收口。
- 同一 build 的 glue 与线上文件 sha 一致 → 解密链可信。

## 常见失败与处理
| 现象 | 处理 |
|---|---|
| init 抛错，栈里出现 `window`/`document`/`navigator` | 补齐 shim（`globalThis.window`、`self`），仍不行转 jsdom 或 Playwright `page.evaluate` 内调用 `decrypt_resp` |
| `decrypt_resp` 返回乱码 / 抛错 | 参数传反或没传 `encrypt-key`；确认响应体是否 gzip 已被自动解压 |
| `version.json` 每次构建变化 | 每次重新下载 glue+wasm，不要复用旧文件混搭 |
| 列表 500 `invalid source at not login` | `source` 参数需要登录态，去掉该参数取默认全量 |
| 列表也要求签名/token | 只能注册登录或用 CDP 在页面内 `fetch`，让浏览器自己加签名 |
| 前端不是 WASM（JSVMP/纯 JS 混淆） | 本技能不适用，转 `js-reverse` |

## 环境注意（Windows / PowerShell 后端）
- Bash 工具是 PowerShell：`ls -la | head`、`export`、bash `for` 全部报错；用 `Get-ChildItem | Select-Object`。
- 变体 B 本轮实测的四个死法（planner 与 worker 各踩）：`cd "D:\x" && ls -R | head -80`（`&&` + head）、
  `cd /d D:\x 2>nul & dir /b`（cmd 语法）、`dir /b /s ... | findstr /i "..." | head -50`（head + `2>nul` 被当设备）、
  `python -c "...re.finditer(r'(/workspace/...)')..."`（正则里的 `/` 与引号被 PowerShell 拆）。
  一律改成：**Write 落盘 `.py` → `python 绝对路径`**；目录列表用 `Get-ChildItem -Force ... | Select-Object Name,Length`。
- Python/Node 脚本优先 `Write` 落盘再执行（ESM 不能走 stdin），命令前加 `cd <绝对目录>; $env:PYTHONIOENCODING='utf-8'`。
- `node -e "..."` 适合一两条探针，多行逻辑一律落 `.mjs` 文件。

## 失效条件
- 服务端对列表接口也校验 token/签名，且无匿名入口 → 只能走登录面。
- WASM 内部再做设备指纹/时间窗校验 → 复用 glue 会返回失败，需还原调用参数。
- 站点改成 Server-Side 加密（返回明文但前端另存字段）→ 直接 HTTP 拿 JSON，技能退化为普通 API 抓取。
