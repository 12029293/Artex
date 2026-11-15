---
name: re-triage
description: 逆向分析、恶意样本研判、二进制分析、脱壳判断、授权/激活校验定位与分流、函数反编译时使用。提供本机已装工具链的调用方式与固定作业流程。
---

# 逆向研判（RE Triage）

本机工具链**已安装并逐一实测通过**，路径固定，直接调用即可。不要重新安装、不要联网下载。

## 工具链清单（全部已验证）

| 用途 | 命令 |
| --- | --- |
| **快速测绘（第一步）** | `python D:\Artex\skills\re-triage\scripts\re_triage.py <样本>` |
| **函数反编译（伪代码）** | `python D:\Artex\skills\re-triage\scripts\gh_decompile.py <样本> <关键词> [--max N] [--list]` |
| Ghidra 批量分析 | `D:\Artex\tools\ghidra-headless.cmd <项目目录> <项目名> -import <样本> -overwrite` |
| 文件类型/节/导入 | `D:\Artex\tools\radare2-6.2.4-w64\bin\rabin2.exe -I/-S/-i/-z <样本>` |
| 反汇编/交叉引用 | `D:\Artex\tools\radare2-6.2.4-w64\bin\radare2.exe -A -q -c "axt @ str.xxx" <样本>` |
| 二进制 diff | `D:\Artex\tools\radare2-6.2.4-w64\bin\radiff2.exe -c <a> <b>` |
| 哈希留证 | `D:\Artex\tools\radare2-6.2.4-w64\bin\rahash2.exe -a sha256 <样本>` |
| 打补丁（改副本） | `D:\Artex\tools\radare2-6.2.4-w64\bin\rapatch2.exe <样本.work> <补丁>` |
| 字符串解混淆 | `D:\Artex\tools\floss\floss.exe -q <样本>` |
| 能力识别/ATT&CK | `D:\Artex\tools\capa\capa.exe -q <样本>` |
| 符号执行 | `python` + `angr 10.0.5` |
| 动态插桩 | `frida 17.24.3` |
| **APK 授权面扫描** | `python D:\Artex\skills\re-triage\scripts\apk_license_scan.py <app.apk>` |

Python 库：`pefile` `pyelftools` `capstone` `lief` `angr` `frida` `r2pipe` `yara-python` `pyghidra 3.2.0`

## 已踩过的坑（务必遵守，否则会浪费大量时间）

1. **路径必须是纯 ASCII**。radare2 对非 ASCII 路径直接 `Cannot open file`，与编码无关。项目已迁到 `D:\Artex`，样本若在中文目录，先复制到 `D:\Artex\work\` 再分析。
2. **Ghidra 需要 JDK 25+**，JDK 21 会被拒绝（报 `JDK 25+ could not be found`）。`ghidra-headless.cmd` 已内置正确的 `JAVA_HOME`。
3. **调用 Ghidra 必须用参数数组**，不要用 `cmd /c "路径 参数"` 字符串拼接——引号嵌套会让 `%*` 丢失，表现是打印用法说明或 `> was unexpected`。用 `Start-Process ... -ArgumentList @(...)`。
4. **Ghidra 的 .py 脚本需要 PyGhidra 模式**，默认 Jython 会报 `Python is not available`。直接用 `gh_decompile.py`（PyGhidra），不要写 Ghidra 内置 .py 脚本。
5. **capa 的体积门槛**：25KB 样本约 24 秒；38MB 的 Go 程序跑 10 分钟以上仍未完成。**> 3MB 不要直接跑 capa**，先看 `re_triage.py` 判断是否 Go/Rust 静态链接（`.symtab` 节 + `Go build ID`），这类样本看导入表和热字符串更快。

## 固定作业流程

1. **测绘**：先跑 `re_triage.py`，拿到格式/架构/缓解/节熵/导入/热字符串。**不要**一上来全量 `strings`，那是几十 MB 噪音。
2. **定位**：按测绘结果分流——
   - `packer_hints` 非空（节熵 > 7.2、导入极小、`.text` 不可读）→ 先判壳
   - 授权/卡密 → `rabin2 -z` 搜 `license|serial|trial|activ|expir` → `radare2 -A -c "axt @ str.<addr>"`
   - 加解密 → 搜 `aes|rsa|xor|base64|md5|sha` + 查导入表
3. **读懂**：`gh_decompile.py <样本> <函数名或关键词>` 拿伪代码，比读汇编快一个数量级。
4. **验证**：结论必须有证据。反汇编贴地址+指令，字符串贴偏移，伪代码贴函数名。不要凭文件名或猜测下结论。
5. **改动**：先 `copy 样本 样本.work`，所有 patch 只落后副本，用 `rahash2` 记录前后哈希。

## 铁律

- **只读优先**：不修改原样本；改行为一律在 `*.work` 副本上做，并留回滚方式。
- **不许臆造**：地址、偏移、哈希、函数名必须是工具真实输出。没跑的步骤写「未运行」+ 下一条该跑的命令。
- **省 token**：不要 `cat` 整个二进制；大输出只取头部或 `grep` 过滤。伪代码一次不超过 2–3 个函数。

## 任务对应动作

| 任务 | 动作 |
| --- | --- |
| 这是什么 / 加壳没 | `re_triage.py` → 看 `packer_hints` 与节熵 |
| 找授权校验 | `rabin2 -z` 搜关键词 → `r2 axt` 找交叉引用 → `gh_decompile.py` 读伪代码 |
| 还原算法 | 定位函数 → 伪代码 → 必要时 `angr` 求解 |
| 判断恶意行为 | `capa -q`（< 3MB）→ ATT&CK 归类 → 导入表交叉验证 |
| 解混淆字符串 | `floss.exe -q` |
| 版本差异 | `radiff2 -c a b` |

---

# 授权/激活校验专项：先定门控，再判校验类型

## 适用场景

任务 = 「无需激活码使用全部功能 / 逆向激活码 / 解除会员门控」，样本是 Android APK（可带 `.so`、可能加壳），
可选配套桌面 engine 与在线授权接口（`/api/License/*` 一类）。**不要在没定位门控前就开始攻击密钥。**

## 流程（顺序不可倒）

### 1. 找到「真正门控」
- APK：`jadx -d out app.apk` + `apktool d app.apk`，grep
  `activate|license|激活|授权|serial|trial|vip|member|coreBlob|craftSign|verifyLicenseSign|device`。
- 从 UI 判断点（Activity/Fragment/gate）往上追：哪个函数的结果决定功能放开 → Java 实现还是 JNI → 哪个 `.so`。
- 同时取：`META-INF/*.RSA|DSA|EC` 的 DER 与 `sha256`（派生密钥常用）、包名/版本、`.so` 清单与 ABI。
- **判据**：能画出「UI 判断点 → 授权函数 → 实现位置」这条链，链上第一个决定放行的节点即门控。

### 2. 分类这条校验
| 代码特征 | 类型 | 打法 |
| --- | --- | --- |
| `HMAC-SHA256`/`SHA256`/`MD5` + 常量或证书哈希 | **对称** | 还原派生链 → 离线开码（优先） |
| `RSA/ECDSA verify` + 内嵌公钥 | **非对称** | 先确认是否门控 → 时间盒攻击 → 不行就补丁 |
| 客户端只比对服务端返回布尔 | **纯服务端** | 转协议/重放/本地短路 |

**警戒信号**：JNI 入口有硬前置（如 `byte[]` 必须恰 `0x100` 字节）但正常流程从不满足 → 这条路径很可能不是门。
实测反例：一条 HMAC 派生密钥就能离线开码；另一条 RSA-2048 验签被白打 8+ 轮，因为它是附加校验。

### 3. 对称路径（最短）
1. 还原派生：常见 `key = SHA256(cert_sha256 || const)`；**必须逐字节复现某个已知合法样本**，否则派生链错了。
2. 按代码字段顺序/编码/填充构造授权明文 → 算签名 → 产出激活码。
3. 三路验证：正例解锁 / 改 1 字节拒绝 / 独立脚本复算逐字节一致。
4. 证据：派生公式 + 材料来源 + 正反例原始输出。

### 4. 非对称路径（时间盒 5–10 分钟，后台跑）
1. 便宜检查（秒级）：factordb `status=C/FF`、小因子试除到 2e7、完全幂、同族样本所有 N 的 pairwise `gcd`。
2. badkeys 默认检查：`fermat, roca, rsainvalid, rsapoly, sharedprimes, smalld, smallfactors, blocklist, rsawarnings, rsabias, pattern`。
3. Pollard p-1 / Brent rho / Williams p+1，各种子 1–2 分钟。
4. **全部未命中立即停**，写「公钥为真，数论面不可行」，转补丁/Hook。不要在同一个 N 上重开意图。
- `.rodata` 里的 N 可能是 **little-endian**：`int.from_bytes(b, 'little')`。
- `badkeys --update-bl` 更新数据（落 `~/.cache/badkeys/`）；**`python -m badkeys` 不存在**；检查表用 `badkeys.allchecks`（`badkeys.checks` 是模块）。

### 5. 兜底
- **门控补丁**：等长改条件跳转/返回值；只改副本，交付 diff + 前后 hash。
- **运行时 Hook**：Frida 让 verify 返回 true；先确认门控在 Java 层还是 native 层——native 返回 true 不代表 Java 放行。
- **授权 oracle 复用**：若服务端签发的 `data.Data` 被客户端直接消费，可用合法试用/任意码换签后改字段（注意 AES 容器完整性）。

### 6. 仿真的正向对照（下否定结论前必须做）
用 Unicorn/自写解释器复现 Montage/RSA/HMAC 例程时：
1. 原样本输入跑一遍，与 Python `pow(x,e,N)` / `hmac.compare_digest` 逐步对齐（记录步数、比较字节数）。
2. **换上自己生成的密钥对再跑**，结果仍与参考实现一致 → 证明引擎用的是传入参数，不是硬编码。
3. 对照不通过先修 harness（重定位/GOT/全局变量），别把「没命中」写成「校验不成立」。

### 7. 授权接口（`/api/License/*`）的 oracle 判读
- 动作名优先从代码取；无代码时用小字典，**路由通常大小写不敏感**（实测 143 个候选只命中 9 个真动作，别铺大写变体）。
- 响应常为 `{code,msg,timestamp,data:{Data:"<AES密文>"}}`：**失败/空查询也回 AES 包**（内层 `Success=false`、无 `coreBlob`）；
  外层 `code=500` + 中文 msg 多是业务失败，不是接口不可用；中文 msg 按 **GBK** 解。
- 参数矩阵（appType、设备指纹、码长度、空 body、未知动作）一轮脚本跑完，找出哪个分支吐 `coreBlob`。

## 输出与验收
- 一份可复现脚本 + 正反例日志 + 派生公式/样本 sha256 + 补丁 diff 与 hash 台账。
- 结论分三类写明：**算法还原** / **可离线伪造（密钥可派生）** / **仅可绕过（补丁/Hook）**，不要混写。

## 何时失效
- 授权每次联网强校验且客户端不缓存判定 → 本地伪造无效，转协议/业务面。
- 密钥/公钥每安装随机或绑 TEE 私钥 → 对称伪造与数论攻击都不可行。
- 客户端对补丁做完整性自校验 → 补丁路线需同时处理完整性。
- 加固/加壳导致字符串不可读 → 先脱壳，再看本专项。
