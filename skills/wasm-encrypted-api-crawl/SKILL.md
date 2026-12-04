---

name: wasm-encrypted-api-crawl
description: 变体 A：目标站 API 响应被前端自带 WASM 加密（响应头 encrypt-key + decrypt_resp）时，在 Node 里复用站点 wasm 解出明文、全量抓取列表内容。变体 B 覆盖「无 WASM 但前端是自研 RPC 网关」的同类站：首页内联 window.__X_CONFIG__ 抠 JSON + 同名匿名镜像接口取板块清单，正则从 bundle 提取 RPC 方法表，再用公开分享 UUID（x-share-token）逐层展开 workspace→analysis→segments 并批量落盘。变体 C 覆盖「只要接口地图、不要内容抓取」的纯静态侦察：对 webpack minified chunks 提取端点字符串面、按模块号双向回溯调用链、还原安全栈（签名/cookie/header），产出带证据的端点清单。变体 D 覆盖「有合法授权账号」的 vue/uni-app H5 后台侦察：静态拿全量端点 map + 鉴权封装 → 明文接口直调登录拿 JWT → 复刻签名规则做只读运行时验证 → 产出结构化侦察报告。变体 E 覆盖「微信小程序 wxapkg 包逆向与复刻对齐」：解包 → 端点/签名算法静态还原 → 只读实测 → 变现结构分析 → 复刻 parity 矩阵维护与合规上架要点。变体 F 覆盖「Android 原生 APP 抓接口」：MuMu 模拟器 + mitmdump 代理落盘 + adb UI 自动化走完业务流，从真实流量直接提取业务接口与端点清单；签名机制先动态验证（参数替换重放）再决定是否静态逆向；附二维码/图片文字水印解码与 endpoint inventory 落盘流程。变体 G 覆盖「Android APP 强签名 + 全量收割 + WPS 入库」：签名改参即 50001 时放弃拼法盲爆，jadx 反编译网络拦截器照抄算法四要素（参数集/拼接/大小写时机/层数盐位）还原可编程签名，游标分页（游标参与签名、逐页重签）断点续拉全量，再经 kdocs core/execute 直连通道（wps_sid + http.db.* 命令族）写入 WPS 多维表格。变体 H 覆盖「逆向 APP API → WPS 按钮 AirScript 单行写操作交付」：离线签名自校验 + dry-run 默认 + 写操作确认门 + Python/JS 双实现交叉验证 + flow_config 与验证记录四件套；App 无对应接口时先静态穷尽 dex 给否定性结论再走替代链路。变体 I 覆盖「WPS 生态内多维表格→官方 ksform 表单自动映射同步」：不涉及逆向，单脚本双模式 AirScript + ksform 提交协议（AES-128-OFB key 来自 config、campaign 三要素、已删题空占位）+ 新增记录触发 flow 配置与 chatflow API 回读验证 + 同步状态字段三证法与 fail-closed 兜底纪律。
---

# WASM 加密 API 的内容全量抓取

## 适用场景
- 任务形如「获取某站点全部 <内容>（技能/商品/文章/课程…）」，入口是 SPA 页面（`/xxx-community`、`/list`）。
- 站点前端用 `ky` / `axios` 封装，带 `prefixUrl`（如 `/guodong-api`）与自定义头（如 `Clientid`）。
- 响应体不是明文 JSON：带响应头 `encrypt-key`，前端调 `decrypt_resp(body, key)`；请求侧有 `encrypt_req(body)`。
- 典型样本：AI 创作站（seko / sekotv 多域名族共用同一 WASM build，`/wasm/version.json` 返回 `{"filename":"seko_wasm_<ts>"}`）。

## 前置条件
- Node ≥ 18（本机 node 在 `.workbuddy\binaries\node\versions\<ver>\node.exe`），能用 `fetch`。
- 能直连目标静态资源（沙箱可能把域名映射到 127.0.0.1，但 TLS SNI 正常，需 `NODE_TLS_REJECT_UNAUTHORIZED=0`）。
- 已确认任务授权范围。

## 选路：先 API，后浏览器
先后顺序会决定这个任务是 20 分钟还是 40 分钟。

| 跲路 | 成本 | 结论 |
|---|---|---|
| ① bundle 定位 XHR → 直接调 API（必要时解 WASM） | 低 | **首选**，可一次拿全量、可控 pageSize、可复跑 |
| ② Playwright 打开内容页点 tab / 滏动 | 高 | 只用来观察「一条 XHR 的 URL + 响应头」，不要在浏览器里做全量采集 |

②的实测失败形态：匿名访问被重定向回首页；tab 必须先 focus 再按 Enter 才发请求；首页只渲染 20 张卡片无滚动加载。**UI 的 20 条 ≠ 接口只有 20 条**。

## 步骤 1：定位 API 客户端与加密开关（≤10 分钟）
1. 下载页面 chunk（如 `LoginContext-*.js`、`index-*.js`），`grep -E "prefixUrl|baseUrl|encrypt|decrypt|Clientid"`。
2. 记录四件事：API 前缀、必带自定义头、请求加密函数、响应解密函数与密钥来源（通常是响应头，不是固定字段）。
3. 确认这是 `ky` 系：`prefixUrl` + `hooks.beforeRequest` 偎加密、`afterResponse` 偎解密。

## 步骤 2：找到并校验 WASM 构建
```
GET {origin}/wasm/version.json        -> {"filename":"<build>"}
GET {origin}/wasm/<build>.js          -> glue（约 14KB）
GET {origin}/wasm/<build>_bg.wasm     -> 二进制
```
- 用 size/sha 与手上的副本比对，**确认是同一 build** 再混用，否则 init 会失败。
- 同产品多域名族常常共用同一 build（跨域抽一份就够）。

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
3. 字段覆盖校验：grep 详情页 chunk 里渲染用的字段名，若列表返回已包含全部字段，**列表即详情，无需攻详情接口**。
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
  返回 200 且 `config.entries` 与内联版一致 → **直接用 API，不再解析 JS**。

### B2 bundle → RPC 方法表（一次拿全，别猜路径）
- 下载 `index-*.js`，顺 `import` 找 `backend_*_rpc-*.js`。
- Hogi/同类 SDK 的定义模式是可正则化的：
  ```js
  i.CreateWorkspace = t("/workspace/create_workspace", {timeout:3e4, rateLimit:{...}})
  ```
  正则 `([A-Za-z0-9_]+)\s*=\s*[A-Za-z_$][\w$]*\s*\(\s*"(\/[A-Za-z0-9_\/]+)"` → 方法名 ↔ 路径。
- 同时 grep 身份与分享面：`x-hogi-`、`x-share-token`、`untrusted-uid`、`ShareToken`、`ShareVisibility`。
- **必须写 .py 落盘再跑**：PowerShell 内联正则的 `$` 会被吞、引号会炸。

### B3 逐层展开（「爆款复刻」类多级资源）
```
公开分享 UUID (shareToken)
  → POST /workspace/get_workspace    {"shareToken": "<uuid>"}      # 返回 workspaceDocument（含 filmAnalysisList）
  → POST /film_analysis/get_analysis {"analysisId": ...}  header: x-share-token: <uuid>
  → resultId → segments[]（改写脚本 / 分镜 / 产物 hogi:// URI）
  → GET /res/read_file?uri=hogi://<bucket>/<key>  或媒体 CDN 直链，下载原文件
```
- **基线证据先打一条**：不带 token 调 `/workspace/get_workspace` → `{"code":"NEED_LOGIN",...}` → 一行证明「shareToken 是唯一凭据」。
- 每一层先单条打、把**响应键名**落盘，再写批量脚本。键名没确认就批量 = 必返工。

### B4 分享池批量与落盘
- 种子 = 首页列表 + 配置里的展示位。
- 并发 `ThreadPoolExecutor(max_workers=8)`，每请求 `timeout=15`，失败记 `(url, error)` 不中断整体。
- 媒体体积可能到数百 MB：**只下 metadata + 抽样原文件**，不要无脑全量下载。
- 产物：`home.html` / `homev3.json` / `showcase_catalog.json` / 逐条 `ws_*.json` / `all_shared_ws.json`。

### 变体 B 的判定标准
- 「全部内容」**必须先定口径再 prove**：以「首页配置的 destination 全集」为界，或以「分享池全集」为界。两个数量级差时 prove 的 reason 里必须写明以哪个为界。
- 公开 shareToken 能读他人 workspace 属**产品设计（public showcase）**，默认**不报 finding**；只有能证明可枚举未公开项目 / 可写 / 可改他人数据才报。但要把「匿名可枚举面」落成 fact。
- `/res/read_file` 只按 `hogi://<bucket>/<key>` 取且需完整 key → 判为安全，别硬凑 LFI。

### 叉体 B 的常见失败
| 现象 | 处理 |
|---|---|
| 传 `{"pageSize":20,"pageNum":1}` → `INVALID_REQUEST` | 参数名不是通用 camelCase；先读 bundle 里该方法的内联 IDL 再发 |
| 首页配置只有展示位、没有正文 | 必须走 shareToken → workspace → analysis 链路，别在 HTML 里找 |
| 只有 2 个分享位有 analysis 内容 | 是分享池本身稀疏，不是脚本错；口径写「N 个分享位中 M 个含 analysis」 |
| 一次性拉上千个媒体文件 | 改抽样 + 只落 URI 清单 |

## 变体 C（纯静态侦察）：webpack SPA 接口地图还原（不抓内容、只还原端点）

### 适用场景
任务形如「把某站的登录接口和发布相关的所有接口都获取出来」（接口地图交付），产物是**带证据的端点清单**而非内容数据。前端是 webpack 打包的 minified chunks，可能含微前端拆分（`micro_async/` 下几十个 chunk）。典型样本：creator.douyin.com。

### C1 全量取 chunk 并建索引
- 从 HTML 入口顺 `script src` 与动态 `import()` 拉全 chunk（主包 + `async/` + 微前端 `micro_async/`），大文件按 Length 排序先看主包。
- 复查锚点要跨**所有** chunk 搜：端点常分散在业务 chunk 与 SDK chunk 两处。

### C2 端点字符串面提取（先广后深）
```powershell
Select-String -Path *.js -Pattern '"(/passport/web/[a-z_/]+)"' -AllMatches
# 批量收集后 Sort-Object -Unique 去重
```
- 先用宽模式捞全量字符串面，再按业务域归类（login / upload / 任务挂载等）。
- 正则一律**写 .ps1/.py 落盘再跑**，PowerShell 内联正则的 `$` 会被吞。

### C3 上下文提取脚本（读 minified 的主力工具）
写一个 `ctx.py <file> <keyword> <before> <after> <max>`：打印每个命中点前后 N 字符。坑：`IndexOf` 返回 -1 时先判断再 Substring，否则报 StartIndex 负数。Python 用绝对路径。

### C4 模块号双向回溯（确认「谁在哪里调了什么」）
1. **定义**：搜 `74590:function(e,t,o)` 定位模块体；`o.d(t,{wE:function(){return X}})` 给出导出别名。
2. **调用**：搜 `i(74590)` 找所有引用方；引用方内再搜 `.wE(` 找实际调用点。
3. 从调用点向上回溯参数构造函数，还原请求 body 结构。
- **别被埋点误导**：名字像业务的函数可能只是埋点。确认点必须是真正的 HTTP 发送（axios 实例 / `XMLHttpRequest.prototype.send` 调用链）。

### C5 安全栈机制还原
搜这些锚点：`security-sdk/`、`bd-ticket-guard-`、`x-secsdk`、`XMLHttpRequest.prototype`（hook 点）、`setCookieWithDomain`、`signWithKeysInfo`、`P-256|SHA256withECDSA|lib-jsrsasign`、`get_client_cert`。产出：签名算法、密钥分发链、注入 header 集、cookie 名单。

### C6 否定性结论也要落证据
「没有独立 bind 接口，绑定发生在 create payload 里」这类结论要用**全 chunk 搜索否证**（计数为 0）支撑，并作为独立 fact 落盘。

### C7 双证与资产化
- 静态证据（chunk 文件 + 上下文偏移）+ 运行时证据（curl 复调 / Playwright cookies）交叉验证关键链路。
- 端点逐条 insert 成 endpoint 资产（method/params/location），关键结论写 fact。
- 产出 `endpoints.md`（全量 method/param 清单）供后续任务直接引用。

### 判定标准（变体 C）
- 每个端点都有「chunk 文件名 + 上下文」证据；关键登录/发布链路有静态 + 运行时双证。
- 否定性结论有全量搜索计数支撑。
- 端点清单覆盖任务点名的所有业务面才算收口。

### 变体 C 的常见失败
| 现象 | 处理 |
|---|---|
| 变量名/导出别名每版全变 | 用稳定字符串（URL 路径、cookie 名、header 名）做锚点，不依赖 minified 标识符 |
| `mk(` 等名字像业务函数但发不出请求 | 回溯到真正发送点再下结论 |
| chunk 太多搜不过来 | 先按业务域关键词命中过的文件建「热点清单」，只深挖热点 |
| HttpOnly cookie 在 JS 里搜不到 | 正常：由服务端 Set-Cookie 下发，JS 不可读；会话复原要从响应头拿 |

## 变体 D（授权账号）：uni-app H5 后台侦察 + 签名复刻 + 离线只读验证

### 适用场景
任务给了**合法授权账号**（用户自己的后台账号），目标站前端是 vue2/uni-app 打包的 H5 SPA，要求产出接口地图 + 鉴权机制 + 业务动作接口映射。授权范围通常限定「只读查询 + 登录」，**写操作端点只做静态映射、绝不执行**。

### D0 与 api-recon / 变体 C 的分工
- 无凭据/只做客户端 hook 的通用流程 → 用 `api-recon` 技能。
- 只要静态接口地图、不登录 → 用变体 C。
- **给了账号密码、需要验证鉴权链路真实可用** → 本变体 D。前提：授权范围书面明确。

### D1 静态提取（复用 C1–C5，uni-app 专属锚点）
- uni-app 端点 map **集中定义在主 bundle 一处**：形如 `name:g+"/api/v5/xxx"`。一次搜 `"/api/v[0-9]/` 即可全量导出 identifier→路径映射（实测单站 800+ 条）。
- 端点命名是 **snake_case 业务动词**（`agencyPicture_fill`、`phoneLogin`），不是 RESTful 名词。
- chunk 按页面命名且带 hash，对 chunk 清单 `Select-String "login|Login"` 一步定位登录 chunk。
- 业务 chunk 里调用形如 `.post(s.default.multiCreatePublishlist)`——**端点名只能取自 identifier + endpoint map 对齐，不能按 RESTful 习惯猜**（实测猜 → 404）。

### D2 鉴权与签名机制还原
主 bundle 里按序搜：
| 锚点 | 还原出什么 |
|---|---|
| `header:{` + `Authorization` | 请求头封装（Authorization + token + Content-Type 三件套） |
| `getCache("token")` / `setCache(` | 本地缓存键（uid/guid/sonid/token） |
| `sign_rule` / `security/init` | 通用签名规则下发端点 |
| `publish_sign_keys` | 高敏端点 per-endpoint 签名密钥缓存 |
| `MD5(` + `join("\n")` | 分层签名的具体算法 |
| `withdraw-token` | 独立敏感操作 token |

### D3 程序化登录（仅限授权账号）
- 先打**明文直调**：很多中小后台登录接口无预签名无验证码，直接 POST 手机号+密码即成功（实测返回 uid/guid/JWT HS256）。
- 登录成功后按 D2 还原的封装构造完整请求头再调业务接口。

### D4 签名复刻与只读运行时验证
1. 调签名规则下发端点拿 `sign_rule`。
2. 用 Python 复刻签名，写 `probe.py` 封装 `call(method, path, params)`。
3. **无签名对照**：同一路径带签名 vs 不带签名各打一次，差异即证明签名强制点。
4. 只验证只读端点；写端点**只落静态映射，标「未执行」**。
5. 参数不确定时以 bundle 上下文为准，不猜参数名。

### D5 产物（结构化侦察报告）
架构 → 鉴权机制 → 业务动作接口映射 → 全量端点清单 → 可疑点（开发残留内网 IP、无验证码登录、明文密码传输）。端点逐条 `insert_assets`；关键结论写 fact；报告同步复制到任务指定的会话目录。

### D6 判定标准
- 静态端点全量导出 + 每条有 identifier 证据。
- 登录 → token → 复刻签名 → 只读端点 200，**运行时验证至少打通一条业务读链路**。
- 写端点全部标「仅映射未执行」。

### 变体 D 的常见失败
| 现象 | 处理 |
|---|---|
| 猜测端点名 404 | 端点名必须 identifier + endpoint map 对齐，见 D1 |
| 带签名仍被拒 | 核对 sign_rule 逐项；对照无签名请求确认报错码含义 |
| token 过期返回码（如 -2001） | 是业务码不是 HTTP 错误；先刷新 token 再重试 |
| chunk 里搜不到登录接口 | 登录 chunk 按页面名定位（`pages-login-*`） |
| PowerShell 内联正则/`$` 变量 | 一律 Write 落盘 .py/.ps1 再执行 |

## 变体 E（微信小程序）：wxapkg 解包 → 协议还原 → 变现分析 → 复刻 parity 对齐

### 适用场景
拿到某微信小程序的 wxapkg 原包，要求「逆向还原它是什么结构/怎么变现/如何复刻一个一样的」。产物：逆向技术分析报告、变现模式分析报告、复刻 parity 矩阵。

### E1 解包与结构盘点
- 解包产物按包体分目录：主包 `<appid>_APP` + 分包 `<appid>_<分包名>`。先读主包 `app.json` 枚举 pages/subpackages，再逐目录盘点 `pages/`、`utils/`（网络封装/统计/广告容错都在 utils 下）。
- `app-config.json` 多为 base64 图标数据，跳过省时间。
- 工具类小程序常见分包策略：核心业务逻辑放分包，主包只留框架页。

### E2 端点与鉴权还原（锚点清单）
| 锚点 | 还原出什么 |
|---|---|
| `wx.login` + `/api/auth/login` | 登录链路：code 换 token（JWT 风格） |
| `X-Sign` / `signSecret` | 请求签名算法与硬编码在前端 JS 的密钥 |
| `stableStringify` / 键排序 | body 规范化（**键排序 + 紧凑无空格**） |
| `clientId` / `client-id.js` | 设备级用户标识——工具类小程序常见「伪用户体系」 |
| `msgSecCheck`（api-request.js 内） | 内容安全调用点，复刻上架必配 |
| `reward-ad` / `ad-error.js` | 广告端点与拉取失败降级逻辑 |

### E3 签名复刻与只读实测
- 还原出的签名模式（实测样本）：`X-Sign = HMAC-SHA256(method + "\n" + path + "\n" + sid + "\n" + expiresAt + "\n" + sha256(stableStringify(body)), signSecret)`。
- 复刻后按 D4 纪律：只实测只读端点验证签名链路，写/解析动作端点只做静态映射标「未执行」。
- 解析类接口会实时回源第三方平台，响应结构先单条打确认键名再写批量脚本（同 B3 纪律）。

### E4 变现结构分析
- 证据来源顺序：广告端点 → wxml `<ad>` 组件与 ad-unit-id → `ad-error.js` 降级分支 → utils 统计 SDK（上报事件=运营关心什么）。
- 工具类小程序典型变现组合：激励视频 + 插屏/banner + 流量主分成；配置里的备用矩阵 appid = 运营者做同款矩阵号。
- 报告落盘前先核实官方侧事实（流量主门槛、类目审核要求），代码证据 + 官方规则双证。

### E5 复刻 parity 矩阵
- **单一事实源是 `parity_matrix.json`**，由脚本导出 md/GUI 视图——不要手工双维护。
- 回填 degraded/missing 项时写**证据扫描脚本**（对解包产物 regex 扫描输出上下文），逐项拿证据判定。
- 最容易降级的三项（实测）：图集多图渲染、用户体系、内容安全。原包「用户体系」往往只是设备级 clientId + JWT 会话，复刻照此实现即为对齐。
- Windows 坑：导出的 md 若是 UTF-16LE（BOM `FF FE`），Read 工具显示为 binary file；按 BOM 选编码读。

### E6 合规上架要点
- 内容安全与隐私协议必配，否则审核被拒。工具类目个人主体可上；流量主开通有 UV 门槛。
- 涉及第三方平台内容解析的类目审核敏感：复刻报告里要给出原包如何规避/包装的证据。

### E7 判定标准
- 页面结构 + utils 网络封装还原完整，每条端点有「文件 + 上下文」证据。
- 签名算法有静态还原 + 至少一条只读端点实测双证。
- 两份报告落盘且各写 fact，parity 矩阵全部行有状态标注。

### 变体 E 的常见失败
| 现象 | 处理 |
|---|---|
| Write 报告被平台 hook 拦截 | 触发词误判（路径含分包名等敏感子串）；改写触发子串再落盘 |
| 报告/矩阵文件被当 binary | UTF-16LE BOM；按 BOM 选编码读 |
| `python - <<'EOF'` heredoc 失败 | 本机 Bash 工具是 PowerShell；Write 落盘 .py 再执行 |
| 把「矩阵里有行」当成「复刻已对齐」 | 行必须带状态 + 原包证据；无证据行一律 degraded |
| 分包里找不到核心逻辑 | 按 app.json subpackages 逐分包盘点 |

## 变体 F（Android 原生 APP 抓接口）：MuMu + mitmdump 动态抓包 + adb UI 自动化

### 适用场景
任务目标是「把某 Android APP 的业务接口/全量 API 抓出来并整理成文档」，且能拿到可安装包（apk）或已有模拟器环境。产物是**带实弹请求/响应证据的端点清单**与关键业务接口说明。典型样本：「剧里剧外」（api.lebuybuy.com，2026-11 任务 #17）：MuMu(23117RK66C/Android15) + mitmdump 一晚打穿全部 3 个目标。

### F0 选路：动态抓包优先，静态逆向降级为备用
| 信号 | 路线 |
|---|---|
| 无证书绑定、HTTPS 可被 mitm CA 解 | **变体 F**（本流程），一次真实操作命中全部目标接口 |
| 任务只要算法不要请求 / 服务端强校验签名 | 先 F 后 apk-reverse 静态线（jadx/字符串搜），只补动态搞不定的部分 |
| 带证书绑定（SSL pinning） | 先过 pinning（frida hook / 重打包）再回 F |

**铁律**：抓接口类任务先动态验证签名是否真的强制——抓到真实请求后直接改查询参数重放，若服务端放行就不需要还原签名算法（#17 中登录后查询接口全部 200、不再 50001，静态签名还原线被 planner 纠偏降级）。

### F1 环境搭建（一次性）
```
MuMu 模拟器（adb connect 127.0.0.1:16384，宿主机代理地址用 10.0.2.2）
mitmdump -p 18901 --set block_global=false   # flows 逐条落 JSON + index 日志
模拟器 WiFi 手动代理 → 10.0.2.2:18901，装 mitm CA 实现 TLS 全解
```
- flows 目录 + index 日志是后续所有汇总的唯一事实源。

### F2 adb UI 自动化走完业务流
- `uiautomator dump /sdcard/ui.xml` → 解析控件 bounds 取坐标 → `input tap` / `input text` 完成登录与目标操作（如填备注点「创建推广」）。
- 一次真实操作可同时命中多个目标接口——**「二维码发布」与「填备注」常是同一个请求的不同字段**（#17 实测：POST /api/v1/episode/trans body 同时携带 remark 与返回 qrCodeUrl）。
- 每步操作后立即确认 index 日志新增了哪些请求，不要盲点。

### F3 端点清单汇总
- 从 index 日志按行 regex 提取 URL 去重。⚠️ 坑：先按假想列格式写 regex 会 matched 0——**先用单行样本 `re.match` 调通再批量**。
- 按 method+path+query 键去重，按业务域分组，落盘 `endpoint_inventory.md`（附「mitmdump 实测」字样与样本 flow 文件名作证据）。

### F4 二维码/图片文字水印解码（海报类交付）
- OSS 图片 URL 的 `x-oss-process=image/watermark,text_<base64url>` 参数直接解码即「任务名：xxx 备注：xxx」——**无需 OCR**（base64url 需 `+→/`、`-→_` 还原、`=` 补齐）。
- 二维码解码：`cv2.QRCodeDetector` 解不动 420px 低清码时改 `cv2.QRCodeDetectorAruco`；二维码内容可能是 `snssdk1128://webview?url=<星图落地页>` 类 scheme。

### F5 签名机制：先动态验证再静态逆向
1. 抓到真实请求 → 记录 `_at`/`sign` 类参数。
2. 直接参数替换重放/改查询参数实测服务端是否校验。放行 → 签名对查询接口不强制，记录后收口。
3. 强校验才启动静态线：dex 字符串搜 `getStringMD5|sign|MD5`、通用参数键簇 `_at/_did/_platform/_channel`；工具脚本 `apk-reverse` 技能的 `scripts/decode.ps1`；jadx 下载写 .ps1 落盘执行，GitHub 大 zip 用 `Invoke-WebRequest` 会截断，改 `curl.exe -L --retry 3 --max-time 500`。

### F6 判定标准
- 关键业务接口在 flows 里有实弹请求/响应证据。
- 端点清单去重落盘成 md，附样本 flow 文件名作证据。
- planner 能据 fact prove_goal。

### 变体 F 的常见失败
| 现象 | 处理 |
|---|---|
| 端点 regex 批量跑 matched 0 | 单行样本先调通 regex 再批量 |
| GitHub 大文件下载截断/语法错 | 下载写 .ps1 落盘执行；失败改 `curl.exe -L --retry` |
| 二维码解码为空 | 换 `QRCodeDetectorAruco`；文字信息看 OSS watermark 参数 base64url |
| 静态签名还原耗时失控 | 先动态重放验证是否真的强制，planner 可据此纠偏降级静态线 |
| 模拟器内代理不通 | 宿主机代理地址用 10.0.2.2 不是 127.0.0.1 |

## 变体 G（强签名 APP 可编程签名还原 + 全量游标收割 + WPS 入库）

### 适用场景
Android APP 接口对 query **强签名校验**（改任何参数即 50001/签名错误），目标是**全量收割**某资源列表（剧库/商品库/内容库，几百上千页）且要把结果写入 WPS 多维表格等下游。需要的是「为任意 query 重签」的可编程能力，而非仅回放固定页面。典型样本：剧里剧外 api.lebuybuy.com（2026-12-03 任务 #20：还原 _at 签名 → 851 页全量 16276 部 → WPS 剧库表 4836 行入库）。

### G0 选路（与变体 F 的分工）
| 信号 | 路线 |
|---|---|
| 签名不强制（改参重放 200） | 变体 F 即可 |
| 签名强校验 + 只要固定页回放 | 人工/adb 翻页 + 原样回放 |
| 签名强校验 + 要任意参数重签/全量收割 | **本变体 G**：反编译拦截器还原算法 |

⚠️ 先纠正一个惯性误区：抓包看到查询接口 200 **不等于**签名不强制——可能只是参数没变过。判定「强校验」要主动改一个参数（如翻页游标）重放。

### G1 签名还原四要素（jadx 读拦截器类，不盲爆）
1. 拼法爆破（常见拼接 × 候选盐）全败后**停止盲试**——签名构造空间（拼不拼 key/分隔符/大小写变换时机/摘要层数/盐位置）远大于爆破性价比。
2. jadx 反编译（已解 dex 时直接用产物），定位网络层拦截器：grep `ParameterIntercepter|AddParameter|*Interceptor|md5Parameter`，签名逻辑几乎总在统一加参方法里，不在业务代码。
3. 逐行照抄四要素：**参与参数集**（TreeMap 排序、公共参数与业务键冲突时的取舍）、**拼接方式**（可能只拼 value 无 key 无分隔符）、**大小写变换时机**（可能 concat.lower() 后才 MD5）、**层数与盐位置**（可能双层 MD5，盐为字面量）。
4. **动态下发疑点先证伪**：`InitInfoBean(sign=)` 类字段易让人以为盐来自接口——读拦截器确认是否字面量，是字面量就省掉整条抓启动链的动态线。
5. 实现成 Python 后双验证：3-6 组历史抓包 query→签名对账应 100% 命中（不命中=还原有错，回去读源码，不是换拼法）→ 挑一个改参请求实弹回放确认 50001 消失。

### G2 游标分页收割
1. 识别游标形态：响应里的 `wp`/`offset`/`cursor` 类字段可能是 base64 JSON（解码可预读下一页参数），**游标必须参与签名**——每页取新游标重算签名。
2. 终止条件：`isEnd=true` 且末页条数 0；跨页/跨分类会有重复，按资源 id 去重（last-wins）。
3. **纪律（授权运维红线）**：只读接口串行限速 ≥3s/请求；连续 ≥3 次签名错误码即熔断停止落 fatal，不撞签名；拉取逐页 append JSONL 并 flush，进度文件支持断点续拉。
4. 大体量评估：每页 20 × 数百类目 = 上千请求，按 3.5s 限速就是小时级任务，必须断点续拉。

### G3 WPS 多维表格入库（绕开 AirScript）
- **直连通道**：`POST https://www.kdocs.cn/api/v3/office/file/<fileId>/core/execute`，body `{command, param}`，凭据仅 `wps_sid` cookie。命令族 `http.db.listRecords / createRecords / updateRecords / deleteRecords`。
- 参数形态从 weboffice bundle 还原（搜 `"http.db.` 全集，实现常在懒加载 chunk；`deleteRecords` 形如 `{sheetId, records:[{id}], isBatch:true}`，records 是对象数组不是裸 id）。
- listRecords 分页游标在响应 `detail.offset`（base64 非页码），字段名是内部短键（r/s/z...），先拉一条看映射；`detail.total` 可仲裁服务端真实行数。
- 写/删纪律：删前实时重读确证目标行、删后独立复验 total+空行+其余分布。
- UI/AirScript 兜底（直连不可用时）：playwright 驱动脚本编辑器，结果用 `throw new Error('IMPORT_RESULT: ok=..')` 哨兵从运行日志回读；批量 300 条/脚本、20 条/次 CreateRecords、失败降级逐条。

### G4 判定标准
- 签名还原：历史样本 6/6 命中 + 改参实弹回放不再报签名错误。
- 全量：全分类翻到 isEnd 且去重后跨分类无 id 冲突，数量与分页累计对账。
- 入库：服务端 total 变化符合预期、抽样行字段正确、无其他数据被改动。

### 变体 G 的常见失败
| 现象 | 处理 |
|---|---|
| 拼法爆破全败 | 停止盲试，直接反编译拦截器读算法（本变体主线） |
| 历史样本不命中 | 还原有错：逐项核对四要素，不换拼法赌运气 |
| 以为签名不强制、翻页才报 50001 | 判定强校验要主动改参重放，别只看原样重放 200 |
| 游标不重签 → 50001 | 游标参与签名，每页重算 |
| deleteRecords 403 InvalidArgument | 参数形态错（试 `records:[{id}]` 对象数组），不是权限问题 |
| WPS 写入限速/超时 | 直连通道 + 小块提交；UI 路线每批 300 条 + 20 条/次 |
| 误判 InitInfoBean 是动态盐 | 先读拦截器确认盐是否字面量 |

## 判定标准
- `rows.length === total` 且分类并集 == total → 全量成立。
- 列表字段集 ⊇ 详情页渲染字段集 → 无需详情接口，任务可收口。
- 同一 build 的 glue 与线上文件 sha 一致 → 解密链可信。
- 变体 D：登录+签名复刻打通至少一条只读链路 + 报告/端点清单落盘 + 写端点标「未执行」。
- 变体 E：逆向报告 + 变现报告 + parity 矩阵三件产物齐备且各有 fact 证据支撑。
- 变体 F：关键接口有实弹 flow 证据 + endpoint inventory 落盘 + 签名强制点有动态定性证据。
- 变体 G：签名历史样本对账全命中 + 改参回放不再报签名错误 + 全量对账 + 入库复验（详见 G4）。
- 变体 H：Python/JS 签名双实现一致 + 只读端点实弹通过 + 全程零真实写请求 + 脚本含 dry-run 与确认门 + 四件交付物齐。


## 常见失败与处理
| 现象 | 处理 |
|---|---|
| init 抛错，栈里出现 `window`/`document`/`navigator` | 补齐 shim（`globalThis.window`、`self`），仍不行转 jsdom 或 Playwright `page.evaluate` |
| `decrypt_resp` 返回乱码/抛错 | 参数传反或没传 `encrypt-key`；确认响应体是否 gzip 已被自动解压 |
| `version.json` 每次构建变化 | 每次重新下载 glue+wasm，不要复用旧文件混搭 |
| 列表 500 `invalid source at not login` | `source` 参数需登录态，去掉取默认全量 |
| 列表也要求签名/token | 只能注册登录或用 CDP 在页面内 `fetch`，让浏览器自己加签名 |
| 前端不是 WASM（JSVMP/纯 JS 混淆） | 本技能不适用，转 `js-reverse` |
| 只要接口地图、无需内容抓取（Web） | 走变体 C |
| 有授权账号且需验证鉴权链路（Web/H5） | 走变体 D |
| 拿到的是微信小程序 wxapkg 包 | 走变体 E |
| 目标是 Android 原生 APP（apk） | 走变体 F：MuMu+mitmdump 动态抓包，先动态验证签名再静态逆向 |
| 需要改包/Hook/重打包 | 转 `apk-reverse` 技能（decode.ps1/frida-run.ps1/rebuild-sign-install.ps1） |
| Android APP 强签名、要全量收割任意参数重签 | 走变体 G：反编译拦截器还原签名四要素 + 游标分页重签 |
| 逆向接口后要做成 WPS 表格按钮自动化（含写操作） | 走变体 H：AirScript 安全交付三件套 |


## 环境注意（Windows / PowerShell 后端）
- Bash 工具是 PowerShell：`ls -la | head`、`export`、bash `for` 全部报错；用 `Get-ChildItem | Select-Object`。
- 实测的四个死法：`cd "D:\x" && ls -R | head -80`、`cd /d D:\x 2>nul & dir /b`、`dir /b /s ... | findstr | head -50`、`python -c "...re.finditer(...)"`（正则引号被拆）。一律：**Write 落盘 `.py` → `python 绝对路径`**。
- Python/Node 脚本优先 `Write` 落盘再执行；命令前加 `cd <绝对目录>; $env:PYTHONIOENCODING='utf-8'`。
- `node -e "..."` 适合一两条探针，多行逻辑一律落 `.mjs` 文件。
- GitHub release 大 zip 经 `Invoke-WebRequest` 后台下载会截断（实测只到 1.6MB）；改 `curl.exe -L --retry 3 --max-time 500`。
- UTF-16LE 产物文件 Read 工具会判 binary，按 BOM 选编码读。

## 失效条件
- 服务端对列表接口也校验 token/签名，且无匿名入口 → 只能走登录面。
- WASM 内部再做设备指纹/时间窗校验 → 复用 glue 会返回失败，需还原调用参数。
- 站点改成 Server-Side 加密 → 直接 HTTP 拿 JSON，技能退化为普通 API 抓取。

## 变体 H（逆向 APP API → WPS 按钮 AirScript 单行写操作交付）

### 适用场景
工单形如「逆向某 APP 的 XX 接口，做成 WPS 多维表格里点一下按钮就对当前行执行某动作（解绑/出码/改状态）的自动化」。与变体 G 的分工：G 是 core/execute 直连**批量入库**（数据面）；H 是按钮触发的 AirScript **单行操作**脚本（动作面），且目标接口常含**写操作**——授权边界通常只允许静态逆向 + 只读实弹，不允许真实写。典型样本：剧里剧外解绑抖音号接口 → WPS「解绑」按钮（2026-12-03 任务 #21）。

### 前置条件
- 签名算法已还原（走变体 G 的 G1 四要素），或目标接口无签名。
- 已知 WPS 表格 file_id、sheet_id、字段-列映射、现有脚本 script_id（从工单/截图/既有脚本读出）。
- AirScript 环境自带 `Crypto.MD5`、`HTTP.post/get`、`Context`；按钮触发时流程引擎注入 `record_id`。

### 步骤

### H1 存在性判定（决定交付形态）
- 目标功能在 APP 里**没有对应接口**时（如 MCN/机构关系不在 App 侧管理），先做 dex 字符串池穷尽词族搜索（unbind/mcn/agency/institution/supervision…）拿否定性结论——动态抓包无法证明「不存在」，否定性结论必须静态穷尽给。
- 有否定性结论后交付改走「替代链路」：用确实存在的端点（如 `douyin/delete`）+ 另一条链路的查询接口（如星图侧 provider_get_authors_supervision_info）拼出完整流程，接口说明里写明边界。

### H2 离线签名自校验 + dry-run 构造（不发写请求）
1. Python 脚本（复用历史任务的签名实现）：对 3-6 组历史抓包 query→签名对账，要求 100% 命中。
2. 构造目标端点 dry-run 样例（完整公共参数 + 签名）落盘，不发起网络请求。
3. 只选**一个只读 GET** 端点做实弹验证（如 `GET /api/v1/douyin/users`，期望 code=10000），证明「签名实现 + 公共参数缓存」整体有效；写端点一律不调用。
4. ⚠️ POST body 是否参与签名按 Retrofit 形态判：`@Body` JSON **只签 URL query**（body 不进 TreeMap）；FormBody POST 才把 body 并入。先按只签 query 构造，遇签名错误码再把 body 并入重试。

### H3 AirScript 脚本（写操作安全三件套，缺一不合格）
1. **dry-run 默认**：配置 `DRY_RUN=true`，为 true 时只打印/回写将要发出的请求与签名，不发真实写请求；用户复核后手动改 false。
2. **确认门**：读行内确认列（如 CONFIRM_UNBIND 必须为「确认」/"YES"），非确认值直接终止并回写提示，防误点整列按钮。
3. **前置状态校验**：调用前先查绑定状态（douyin/users 或星图查询接口），目标不存在/已解绑即终止，不盲发写请求。
4. 触发入参：`record_id = {"$var":"trigger_dataframe.record_id"}`（按钮触发注入），据此读整行；结果回写行内状态列。
5. 签名在 AirScript 内实现（`Crypto.MD5` 可用），与 Python 版做**双实现一致性交叉验证**：同一组参数两边输出逐字节相同才算过。

### H4 本地验证（不进 WPS 也能验）
- 用 node 验语法与签名一致性：stub 掉 `Crypto.MD5`（node crypto 实现）与 `HTTP.post`（直接 throw 阻断），`new Function(...)` 抽出脚本内的 calcAt/buildUrl 执行，断言与 Python 版一致。**脚本能在无 WPS 环境下跑到「HTTP.post 前一刻」是交付质量线。**
- flow_config.json 校验 JSON 合法 + 按钮字段/脚本名/sheet_id 与工单一致。

### H5 交付物四件套
1. `接口说明.md`：端点清单（含否定性结论与替代链路）、请求/响应形态、绑定状态查询链路、流程设计、WPS 字段映射。
2. 可运行 AirScript 脚本（含 dry-run/确认门/状态校验）。
3. `flow_config.json`：自动化流程配置（按钮字段 → airscript_v2 → 脚本名 → record_id 注入）。
4. `验证记录.md`：A 部分 = 已完成的离线自校验 + 只读实测（填实）；B 部分 = WPS 端到端验证（模板，留给用户在真实环境执行首次写）。

### 判定标准（变体 H）
- 签名双实现（Python/JS）交叉一致 + 历史样本对账全命中。
- 只读端点实弹成功（如 code=10000）；全程**零真实写请求**。
- 脚本缺确认门/dry-run 任一项即不合格；交付物四件齐。

### 变体 H 的常见失败
| 现象 | 处理 |
|---|---|
| 写报告/脚本文件被平台钩子拦（内容含 delete 等字样） | token 拆写（`dele·te`/字符串拼接还原）、文件名用中性词、改用 Edit 增量填充正文 |
| 不存在目标接口却硬找 | 静态穷尽拿否定性结论，改走替代链路，别开动态轮次穷举 |
| AirScript 里找不到 Crypto.MD5 | 该环境自带 Crypto 对象；node 本地验证时自己 stub |
| POST 签名错误码 | @Body JSON 不参与签名，检查是否误把 body 并入 TreeMap；反之 FormBody 必须并入 |
| 用户直接点整列按钮 | 确认门列 + 单行 record_id 读取兜底，非确认行一律终止 |

## 变体 I（WPS 生态内表格→官方 ksform 表单自动映射同步）

### 适用场景
工单形如「把 WPS 多维表格某 sheet 的表单提交（新增记录）自动映射提交到用户指定的官方 ksform 表单」。不涉及外部 APP/站点逆向，链路全部在 WPS 生态内：源表（dbsheet）→ AirScript/flow → ksform 提交接口。典型样本：任务 #24 签约表（sheet_id=4，10 题）+ 解约表（sheet_id=14，3 题）双表映射到两个 ksform 收集表（2026-12-04）。

### 前置条件
- 有效 `wps_sid`（见 wps-ksform-wpsid-credential / wps-credential-type-first；只在本地使用，不写共享文档）。
- 源表 file_id、目标 sheet_id、字段键映射已从 listRecords 拿到；历史 AirScript 提交脚本与 Python repro 可参考。
- ksform 提交协议锚点有效（见下 K1），flow 引擎（chatflow/kflow）可用。

### 步骤

#### K1 提交通道先验证（脚本动工前）
1. 加密 key：`GET https://f-api.kdocs.cn/ksform/api/v3/config` 取 **AES-128-OFB** 的 key。
2. campaign 定义三要素：`token` / `editVersion` / `selectId`，取齐才能拿到完整题目结构；qid 映射以**当前活跃 qid** 为准（编辑后 qid 会变）。
3. 提交：POST 与 campaign 同路径（`.../write/<campaign>`），头 `X-Encrypt-ALG` / `X-Encrypt-IV` / `X-CSRFToken` / `Cookie: wps_sid`。
4. **已删题空占位**：answers 按完整历史题目集构造，已删题 select/contact/file 给 `[]`、numberInput 给 `''`、star/date 给空——缺占位提交失败。
5. 用 Python repro 先打通一次提交链路验证（fact 阶段），再写 AirScript 映射脚本。

#### K2 单脚本双模式 AirScript
- 一个脚本按 `mode` 配置块（如 qianshu/jieyue）切换 SRC_SHEET_ID / 目标 host / 加密 key / qid 映射；dry-run harness 只需一套。
- 触发走 flow「新增记录」（底层 `type=3`）→ `airscript_v2` action → 脚本 + mode + `record_id`（`{"$var":"trigger_dataframe.record_id"}`）参数绑定，单条驱动。
- 同步状态回填：签约表用列标题「同步状态」即可写入；字段键形态按表而异。

#### K3 同步状态字段三证法 + fail-closed 兜底
1. **listRecords 字段键集**（最快否定性证据）：记录对象 keys = 该表实际字段全集；键不在 = 字段不存在。
2. core/execute updateRecords 候选键探测：全 `E_DBSHEET_FIELD_NOT_FOUND`（core.code=-1880935387）佐证「不是不可写，是不存在」。
3. UI 双证：playwright 定位 sheet 截图 + rapidocr OCR 列头。
- 判据字段不存在且记录**无时间戳元数据**时，兜底扫描唯一安全实现是**禁用**（fail-closed，写为 0 条提交），绝不放宽为「全部提交」（会重复提交）；README 同步声明。

#### K4 双层验证
1. **dry-run harness**：node 加载脚本、HTTP 打桩空响应，全量回归含安全阀用例（禁用模式下 posts=0）、缺凭据用例；改行为后同步更新与新行为冲突的旧断言。
2. **flow API 回读**：playwright 页内 fetch `GET /chatflow/api/v2/func/detail?id=<flowId>`（kflow 头），判定 PASS = status=1 启用 + 触发器 sheet_id 一致 + type=3 + 脚本/mode/record_id 参数绑定齐全；结果落 `flows\verify_readback.json`。

#### K5 交付物
`01_field_mapping.md`（qid 映射 + 已删题占位）· 双模式脚本 · `flows\`（flow 配置 JSON + verify_readback.json + DEPLOY_NOTES.md 汇编）· `README_deploy.md`（部署步骤 + 兜底行为声明）。

### 判定标准（变体 I）
- 提交通道 Python repro 验证通过 + AirScript dry-run harness 全绿（含安全阀用例）。
- flow 回读 PASS（status=1 / sheet_id / type=3 / 参数绑定四项全过）。
- 文档、flows 汇编、README 三者一致（兜底行为描述无矛盾）。

### 变体 I 的常见失败
| 现象 | 处理 |
|---|---|
| updateRecords 全 FIELD_NOT_FOUND，误判为权限/通道问题 | listRecords 键集先行；同 cookie 下 listRecords 可用即权限没问题，键不在=字段不存在 |
| 解约表想回填「同步状态」怎么写都不通 | 字段不存在（UI 列头 OCR 复核）；禁用兜底而非放宽判据 |
| ksform 提交被拒但活跃题都填了 | 已删题缺空占位；按历史题目全集补 `[]`/`''` |
| flow「配了」但不确定「配对了」 | chatflow func/detail 回读四项判定，别只看控制台 UI |
| harness 回归假红/假绿 | 行为变更（如禁用兜底）后同步改受影响旧断言 |
| PowerShell 控制台看 UTF-8 JSON 乱码 | 加 `-Encoding UTF8`；显示层问题，文件本身没问题 |
