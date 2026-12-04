---
name: login-endpoint-credential-channel-decision
description: 把需登录的第三方 SaaS（表单/文档/推广后台等）接口化时，先从 bundle 静态还原 login 调用的 body 语义判定「凭据类型」（账密 / 会话 cookie / token），再用差分实测关闭死路通道，转向「浏览器导出会话 cookie + 低成本探针验证」路线。解决「在纯 HTTP 账密复现上白烧多轮」的浪费。
---

# login 端点语义 → 凭据通道决策法

## 适用场景
- 目标是「把某需登录站点/表单的操作接口化」（数据同步、自动提交、批量读取）。
- 尚未拿到任何凭据，正在评估「能否纯 HTTP 账密登录」还是「必须走浏览器会话导出」。
- 反面信号：已经在 account/login 域名上反复试 400/403、找验证码绕过 —— 说明跳过了本决策步骤。

相关技能：`api-recon`（bundle 端点枚举本身）、`hmac-token-signing-reproduction`（确认为 token 型凭据后的签名复现）。

## 步骤

### 1. 静态还原：看 login 端点的调用 body（决定性证据）
在业务前端 bundle（主 chunk 或登录 chunk）里搜 `loginUrl`、`request.post(loginUrl`、
`"login"` 等关键词，定位登录类的实际调用：

```js
// 形态 A —— 会话确认型（凭据 = cookie）：
this.login = function(){ return request.post(loginUrl, {}) }   // 空 body！
// 形态 B —— 账密型（凭据 = 账密登录响应）：
this.login = function(p){ return request.post(loginUrl, {account:p.account, password:encrypt(p.password)}) }
// 形态 C —— token/签名型：登录仅换取 token，后续每请求带头（参考 hmac-token-signing-reproduction）
```

**判据：A 形态（空 body）⇒ 该端点不是账密接口，凭据必是会话 cookie —— 立即停止寻找/复刻账密接口。**
这一步零请求成本，且是最强的否定证据（bundle 原文即源码级真值）。

### 2. 差分实测关闭死路（一次即可，别爆破）
对疑似账密端点发任意 body（空 / `{account:"x",password:"y"}`），若满足：
- 固定返回同一响应（如恒 `200 {"code":0,"result":""}`），且**无 Set-Cookie**；
- 换 Content-Type（json ↔ form）只改变 400/403 而非业务响应；

⇒ 双证关闭「纯 HTTP 账密通道」，把结论落成 fact/记忆（写明证据：bundle 原文 + 差分响应）。
**不要**继续换字段名/加密方式重试——形态 A 下这是纯浪费。

### 3. 攻坚前评估独立账密域的防护等级
即使业务域 login 是 A 形态，独立账号域（如 `account.<厂商>.cn`）可能有真账密链。先看登录页 HTML：
- 出现 `AliyunCaptcha`/`captchaType`/`geetest` + `jsencrypt` 等锚点 ⇒ 防护 = 前端加密 + 验证码 + 运行时一次性参数（如一次性 ssid，静态抓取不可见）。
- 实测验证一次即可关闭：JSON body → 400、form body → 403（WPS account.wps.cn 实测）。
- **结论模板**：「账密链 = 加密+验证码+一次性运行时参数，纯 HTTP 复刻关闭；除非允许浏览器自动化登录，否则凭据改从浏览器会话导出。」

### 4. 转主路线：浏览器导出会话凭据 + 低成本探针
1. 从已登录浏览器会话导出会话 cookie（如 wps_sid），不硬复刻登录。
2. 找一个**读身份类端点**作探针，用错误凭据先标定「未登录」响应形态：
   `GET .../users/identity` → `403 {"code":10002,"result":"用户未登录"}`；
   带有效 cookie → 200。之后每次用探针验证凭据有效性，比打业务端点便宜且无副作用。
3. 顺带标定**失效端点**：bundle 里引用但目标域不部署的路径（如 `f-api.kdocs.cn/p/logout` → 404），记下避免重复验证。

### 5. 匿名对照样本
表单类目标常允许匿名提交。无凭据阶段先做一次匿名提交/回读对照样本，
既能验证「提交→读回」闭环，又为后续登录态差分提供基线。

## 判定汇总

| 证据组合 | 结论 |
|---|---|
| bundle 中 login 调用为空 body | 非账密端点，凭据 = 会话 cookie，走浏览器导出 |
| 任意 body 恒定响应 + 无 Set-Cookie | 纯 HTTP 账密通道关闭（落 fact） |
| 账号域登录页含 captcha+jsencrypt 锚点 | 账密链静态复刻基本死路 |
| identity/identity 类探针 403 code=10002 | 会话无效，重导 cookie；200 = 可继续 |

## 常见失败与处理
- **在未判凭据类型前先打账号域**（任务 #18 实证）：对 `/api/v3/passkey`、`/api/v3/account/safe_verify` 连发请求吃 400/403，多轮后才回看 bundle。先做第 1 步。
- **把 `{"code":0}` 当登录成功**：会话确认端点对任意 body 都回 code 0，判据必须是「响应是否带 Set-Cookie / 后续鉴权端点是否通过」。
- **logoutUrl 配置指向的路径 404**：bundle 常量≠部署事实，先实测再引用。
- 混淆 bundle 搜不到明文 `loginUrl`：改搜业务关键词（`formLoginUsers`、`getLoginUsers`、`identity`）从数据结构反查调用点。
