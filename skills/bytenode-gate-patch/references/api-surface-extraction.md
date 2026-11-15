# Part D：同一套静态面的另一种任务 —— 接口清单梳理（不是门控）

> 适用：任务形如「逆一下这个软件的注册接口 / 某功能的各个接口」，交付 **url + method + 参数 + 字段编码 + 鉴权**。
> 与 Part A 共用「解包 + .jsc 常量池」能力，但**不补字节、不碰门控、不要求客户端可运行**。
> 实测样本：抖音「像塑」Douyin AR 9.8.2：明文 `WebOfflineResources/static/js/` + 87.6 MB `bundle.jsc`（bytenode，字符串常量全局去重）+ `sscronet.dll`。

## D0. 形态判定（≤5 分钟）

```powershell
7z l "<Setup.exe>"
7z x "<Setup.exe>" -o"<work>\unpack"
Get-ChildItem "<work>\unpack" -Recurse -Depth 3 -Directory | Select-Object FullName
```

| 看到什么 | 路线 |
|---|---|
| `static\js\pages\<page>\index.<hash>.js`、`common\vendor.<hash>.js` | 明文优先，D1 |
| `bundle.jsc` / `server.jsc`（几十 MB，无 sourceMap） | bytenode 常量池，D2 |
| 只有 `app.asar` | 先按 Part A §1 解 asar，再回来 |
| `McpTool\resources\skills\*`、`AgentSkills\*` | 本地 AI 能力文档，常直接写明某功能调用哪个本地工具、参数名 |

## D1. 明文前端先出 80% 端点

1. `static\js\pages\` 下每个子目录 = 一个业务页（login-orion / realname-orion / assetdetail-orion …），**目录名就是功能地图**。
2. 全量 grep URL 前缀，结果写文件再读（控制台 GBK 会乱码）：
   正则 `["'](/[a-z0-9_\-]+(?:/v\d+)?/[a-z0-9_\-/]+)`，统计出现次数 + 所在文件。
3. 重点文件：
   - `common\vendor.<hash>.js`：第三方 SDK（passport/登录/埋点）实现 —— `/passport/*` 常量、`aid`、`sdk_version`、`account_sdk_source` 一次拿全。
   - `pages\<page>\index.<hash>.js`：页面自有请求 —— method、body 字段名、校验正则（手机号 `1[3-9]\d{9}`）、倒计时参数。
4. 先产出「page → 端点 → 字段」草表，**别急着反编译 jsc**。

## D2. `.jsc` 常量池补全（不反编译）

V8 字节码的字符串常量仍是明文 ASCII，三张表成段出现且**路径串后紧跟 key 名**：
`API_CONFIG` / `URL_CONFIG` / `WEB_PAGE`；也可按前缀 grep：`/platform/v1`、`/passport/`、`/creator_api/`、`/aigc/v1/`。

```powershell
python scripts\dump_jsc_consts.py "<unpack>\...\bundle.jsc" API_CONFIG URL_CONFIG WEB_PAGE --window 2048 > jsc_windows.txt
python scripts\dump_jsc_consts.py "<unpack>\...\bundle.jsc" --grep "/platform/v1" "/passport/" "/creator_api/" > jsc_grep.txt
```

读法：

- 窗口里可打印串之间的 `.` 是分隔符/长度前缀，**不要还原完整 JS**，只抽「路径 + 邻近 key/字段名」。
- 同一路径多次出现是 module 边界造成的，正常。
- 业务在 jsc、UI 在页面 chunk → **两侧都出现才算确证**，只在一侧的标注「单侧证据」。
- 字节码里标识符已丢失：不要浪费时间找 `function u(e,t,r)`，找不到是正常的。

## D3. 交叉核对，补 method / query / 鉴权

- method：看页面 chunk 调用点；GET 拼 query，POST 走 JSON body。
- 必带 query 抄 SDK 默认对象（`aid`、`account_sdk_source`、`sdk_version`、`device_platform`），不猜。
- 鉴权分别记录：`Authorization: Bearer <token>` / cookie / 自定义头（如 `X-Api-Sign-Data`）。
- 会话判定端点（如 `/platform/v1/is_login`）单独标出，它不是业务接口。
- 同 URL 不同 method 是两个端点：`insert_assets` 各插一条，不要覆盖历史里早期误记的 GET+query 版本。

## D4. 字段编码用「样例反推」

看到 `e_phone=`、`C(...)`、`sign=` 时：拿已知明文输入与样本输出逐字节比对，试 XOR / hex / base64 组合，
写成可正反跑的 codec 脚本，用两组样例自校验通过再交付。本族实测（scripts/codec_passport.py）：

```powershell
python scripts\codec_passport.py c 13800138000       # -> 34363d353534363d353535
python scripts\codec_passport.py phone 13800138000   # -> 1bLVsNW71bPVs9Wy1bDVu9Wz1bPVsw==
```

- `C(x)` = 每字符 `hex(ord(c) ^ 5)`，普通 form 字段。
- `e_phone` = base64( UTF-16BE(ord(c) ^ 0xd583) )，phone 专用；key 随 SDK build 变，**换版本必须用新样本反推**。
- 密钥/常量就在同段常量池或 vendor chunk 里，不要爆破。

## D5. 动态补充（仅当需要真实报文 / 运行时签名）

1. 先判 TLS 栈：`(Get-Process -Id <pid>).Modules | Select ModuleName`。有 `sscronet.dll` → 业务走 BoringSSL；只有 `schannel/winhttp` → 系统栈。
2. **不要默认 Frida hook `EncryptMessage`（sspicli/secur32/schannel）**：只覆盖系统 Schannel，本族实测只抓到 `pc-mon.zijieapi.com` 监控流量，业务 API 完全不经过；`sscronet.dll` 仅约 5 个 C++ 导出，按符号 hook 不可行。
3. 正解：系统代理 + mitmproxy。`content-encoding: br` 必须 `pip install brotli`，否则 `.content` 不解码，极易误判「自研加密」；zstd 装 `zstandard`。批量离线解析用 `mitmproxy.io.FlowReader` 写脚本，比在 UI 里点省时。
4. 客户端日志 `%LOCALAPPDATA%\<product>\logs\` 可交叉验证，但多为缓存资源 URL，不能当接口清单。
5. 只让客户端执行目标功能（发短信、点图生视频）抓那几条请求，别让它空跑。

## D6. 落账结案

- `insert_assets`：一条 endpoint 一个 asset（url + method + domain + port），来源写进 note/metadata。
- `record_fact`：一条 fact 覆盖一个功能的全部端点（url、method、body 字段、鉴权、编码算法、代码位置+偏移）。默认不传 `intent_id`。
- `prove_goal`：evidence_id 用 `record_fact` 返回的 id，reason 写清覆盖了哪些端点与证据面。
- **纯逆向无漏洞不 report_finding**（硬凑会污染漏洞库）；goal 1–3 条。
- `prove_goal` 返回「所有目标均已达成」后立即停手，不再给动态 worker 派活。

## D7. 判定标准

- [ ] 每端点有 url + method + 参数名 + 来源（js 文件 / jsc 偏移）
- [ ] 明文 chunk 与 jsc 串表交叉过，单侧证据已标注
- [ ] 编码脚本正反跑与实测样例一致
- [ ] 写清「有无自建注册 / 会话判定端点 / 需登录才能访问的端点」
- [ ] 抓包只用于补样本，未替代静态清单

## D8. 常见失败

| 现象 | 原因 | 处理 |
|---|---|---|
| `File "<string>", line 1` / `At line:1 char:N` | PowerShell 把多行 `python -c @"..."@` 拆坏 | 脚本 Write 落盘 `.py` 再 `python <绝对路径>` |
| 中文 grep 全乱码 | 控制台 GBK | 结果写 UTF-8 文件，用 Read 工具看 |
| 找 `function u(...)` 找不到 | 字节码标识符已丢失 | 只搜字符串常量与表名 |
| mitmproxy body 乱码 | `br`/`zstd` 未装 | `pip install brotli zstandard` 后重解 flows |
| 钩 `EncryptMessage` 无业务流量 | 业务走 sscronet/BoringSSL | 系统代理 + mitmproxy，或按模块基址+偏移 hook SSL_write |
| 日志 URL 全 404 | 本地缓存资源 URL | 回静态清单取真实 API 前缀 |
| 动态 worker 几十轮零产出 | 静态已拿全证据 | 目标 met 即停 |

## D9. 何时失效

- 接口/域名由服务端登录后动态下发 → 首次请求只能抓包。
- 请求含运行时签名（native HMAC / 白盒 / 设备指纹）→ 静态只能到参数名，需 hook 或复算 native。
- 前端为 WASM 自研网关或响应加密 → 转 `wasm-encrypted-api-crawl`。
- 加壳（VMProtect/Themida）→ 常量池不可直接读，转内存 dump。
- 大版本升级 → 目录 hash、`aid`、编码 key 都会变，先重新确认资源树与一个样本。
