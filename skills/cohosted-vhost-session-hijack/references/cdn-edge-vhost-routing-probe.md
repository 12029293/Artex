# 云 CDN 边缘 vhost 路由探测（SNI 固定、Host 遍历）

> 用途：主 SKILL 讲「同源多 vhost 拿会话」，本文件补它的**前置步骤**——先在 CDN 边缘上搞清楚
> 「哪些源站 vhost 真实存在、业务 API 域名被封后还能不能到」，再决定从哪个兄弟站下手。
> 两者互补：本文件只做可达性判定，不涉及任何漏洞利用。

## 适用场景
- 目标在云 CDN 后（华为云 `ce*.cdnhw*`、阿里 `*.kunlun*`、腾讯 `*.cdn.dnsv1.com`）。
- 业务 API 域名 **502 / 403 / 连接重置**，或 DNS 已死（NXDOMAIN/SOA），而同品牌**静态资源域名正常**。
- 要回答：被封的业务后端现在还能不能到？绕过的是 WAF 还是仅仅 vhost 路由？

## 前置条件
- 一个能正常访问的同 CDN 域名（通常 `static.*` / `img.*`，必定有合法 vhost + 证书）。
- 能解析其边缘 IP（Windows 用 `nslookup` / `Resolve-DnsName`，本机无 dig）。

## 步骤

### 1. 确认共享边缘
```
nslookup static.example.com 8.8.8.8
nslookup api.example.com 8.8.8.8
nslookup static.otherbrand.com 8.8.8.8
```
取 IP 交集 + 比对 CNAME。**同 CNAME = 同一份 CDN 配置 = 边缘共用一套 vhost**，这是技法成立的前提。
不同 CNAME 的域名通常落在不同配置集，Host 复用会直接 403。

### 2. 基线：先证明能通，再铺矩阵
```
curl.exe -sS -k --max-time 14 --resolve static.example.com:443:<EDGE_IP> ^
  -H "Host: api.example.com" -o b.tmp -w "HTTP=%{http_code} SIZE=%{size_download}\n" ^
  https://static.example.com/v1/ping
```
- `200` + 业务 JSON（哪怕 `{"code":0,...}`）→ **WAF 已旁路**，请求由后端直接应答。
- `403` + 354/355B openresty → 该边缘没有这个 vhost（是 CDN 拒，不是 WAF 拦）。

### 3. Host 候选矩阵
固定 `SNI = 静态域名`（它一定有证书），遍历 Host：
已确认业务域名 → 同 CNAME 的兄弟品牌域名 → CT/DNS 历史里出现过的旧域名 → 平台内部别名
（`app.` `h5.` `ka.` `admin.` `sifangtest.` 这类）。

### 4. 响应分类（核心判读）
| 形态 | 含义 |
|---|---|
| `403` + 354/355B + `openresty` 默认页 | 边缘无此 vhost，**路由不存在** |
| `404` + 18B `404 page not found`（gin） | 命中 Go 后端，**vhost 存在**，仅路径不存在 |
| `200` + JSON | 命中业务接口，可用 |
| `502` | 回源失败 / 源站拒绝，**不能**据此判不存在 |
| 连接超时 | 该边缘 IP 不通，换节点重试 |

**别按状态码一刀切**：18B 的 gin 404 是最强的「路由存在」证据；354/355B 的 openresty 403 才是「没有这个站」。

### 5. 证书 SAN 反推候选域（无 openssl 时的捷径）
边缘按 SNI 返回不同证书，SAN 直接暴露该 CDN 配置支持的域名族：
```python
import ssl, socket
from cryptography import x509
ctx = ssl.create_default_context(); ctx.check_hostname = False; ctx.verify_mode = ssl.CERT_NONE
s = ctx.wrap_socket(socket.create_connection((ip, 443), timeout=10), server_hostname="static.example.com")
der = s.getpeercert(binary_form=True)
ext = x509.load_der_x509_certificate(der).extensions.get_extension_for_class(x509.SubjectAlternativeName)
print([n.value for n in ext.value])
```
通配证书（`*.a.com`、`*.b.com`）= 该边缘为这些域族都配了 vhost，可直接塞进 Host 矩阵。
注意：Windows Schannel 版 `curl -v` **不打印 subject/issuer**，只能走这条 Python 路径。

### 6. 取证与措辞
- 在命中的 `(edge_ip, SNI, Host)` 三元组上带真实凭据打业务接口，保存完整状态行 + 响应体。
- 定位 **WAF 旁路 / 云 CDN 边缘 Host 复用**（一般 medium）：影响是 WAF 保护面失效、后端可直接访问。
  只有同时拿到越权/数据泄露，才升级为数据面问题。
- 注明局限：边缘 IP 与 vhost 配置属运营方配置，会变；复现必须重做 1~4 步。

## 常见失败与处理
| 现象 | 处理 |
|---|---|
| 全部候选 403 openresty | 换同 CNAME 的另一边缘 IP，或换 SNI（用兄弟域名证书）重跑 |
| 证书不匹配 / Schannel 报错 | `-k` / `verify=False`，Host 复用不依赖证书可验证 |
| 无 dig / openssl | `nslookup` / `Resolve-DnsName`；证书解析用 Python，别在命令行拼 OpenSSL 管道 |
| 挑战页 / 限速 | 每次间隔 ≥5s，单轮 ≤40 请求，结果写日志后离线分类 |

## 何时失效
- 各域名使用不同 CDN 配置集或不同源站 → Host 复用不通。
- 边缘强制 SNI 必须等于 Host（白名单强绑定）→ 整条失效。
- 源站只允许 CDN 回源网段 → 直连源站那条路断，但本条仍成立（流量确实从 CDN 边缘进入）。
