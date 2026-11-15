# 去激活码 + 全功能验收 + 交付冻结（Android APK）

> 适用：授权测试中任务为「移除 App 激活码/授权门控，同时保证各功能仍可用，交付可安装的修改版 APK」。
> 典型目标：国产短剧推广 / 内容发布 / 营销工具类 App（Java/Kotlin + 加固或加密载荷，DEX 层有授权校验，核心功能依赖服务端签名接口）。
> 不适用：门控只存在于 native 且有完整性自校验（转 Frida / native patch）；纯 Flutter/RN/Unity 包（业务代码不在 DEX）。

## 0. 前置条件

- 已授权设备或模拟器（LDPlayer 等，`adb devices` 可见），root 可用。
- 工具：`jadx`、`apktool`、`androguard`（Python）、`adb`、`zipalign`、`apksigner`（缺工具走本 skill 目录下的自举脚本）。
- **冻结基线**：开工第一件事把原始 APK 复制一份，记 `sha256`，之后所有 diff 以它为准，交付前不得再改。
- **先写验收矩阵（§4 的表头），再动手打补丁**。否则会陷入"补丁—看起来能用—再补丁"的循环。
- 产物按工作目录 / 意图目录隔离，构建脚本、日志、截图、文档各归其位。

## 1. 阶段 0：判形态（30 分钟，不要跳过）

```bash
unzip -l app.apk
apktool d -f -o unpack app.apk
ls -l unpack/smali*/**/*.dex
```

判据：

| 现象 | 形态 | 下一步 |
|---|---|---|
| 外层 `classes.dex` 只有几十 KB，`Application` 里 `loadLibrary`/反射加载 `assets/` 下加密文件 | 加固 / 加密 payload | 先 dump 解密后的业务 DEX（解密产物常见是 zip，内含数 MB 合并 `classes.dex`） |
| 多个 dex 直接可读、类名混淆但方法体完整 | 普通混淆 | 直接进阶段 1 |
| `lib/**.so` 承担核心逻辑，Java 只是 JNI 包装 | native 门控 | 回 `ida-reverse` / `radare2`，本流程的 DEX 台账不适用 |

同时登记：包名、versionCode / versionName、签名证书 sha256、入口 Activity、关键类与网络域名、状态存储（MMKV / SharedPreferences / SQLite）位置。

## 2. 阶段 1：定位门控，产出最小补丁集

1. **从 UI 门控点反查**：激活页 / 首启弹窗 / 按钮的 enable 条件 → 哪个方法的返回值决定功能放开。
   一个包里常有多条校验（激活码、分享链接签名、设备绑定），**只有门控那条值得改**，其余即使报错也不是补丁能解决的（见 §5）。
2. 分类：
   - 本地布尔（`isActivated` 字段 / 全局单例）→ 改分支。
   - 本地算法校验（HMAC / 校验和 / 常量比对）→ 改结果或改常量。
   - 服务端返回布尔 → 客户端只能"跳过 UI"，服务端仍会拒绝；不要在这上面堆补丁。
3. **补丁台账**（每个补丁一行，后面 MANIFEST 直接从它生成）：

   `编号 | 类;->方法 | code_off | 指令 units | 文件字节区间 | 原字节(≥8B) | 新字节 | 语义 | 来源`

4. 用 `androguard` 取 `code_off` / 指令长度，不要靠估算：

   ```python
   import loguru; loguru.logger.remove()          # 抑制 androguard 的日志输出
   from androguard.core.dex import DEX
   d = DEX(open(r"D:\work\classes.dex", "rb").read())
   for m in d.get_methods():
       cls, name = m.get_class_name(), m.get_name()
       if cls.endswith("Ltarget;") and name in ("a", "b"):
           code = m.get_code()
           print(cls, name, hex(code.get_offset()), len(code.get_bc().get_raw()))
   ```

   不同 androguard 版本 API 略有差异；关键是拿到 `code_off` 与指令字节，换算成 DEX 文件内偏移，再对应到 APK 里的 `classes.dex` 字节位置。
5. 编号约定：`A/A2`（激活门控）、`S1/S3`（启动/splash）、`P1..Pn`（功能路径上的二次校验）、`K2`（密钥/常量）、`N1`（窄化替代补丁）。
   **所有补丁的文件区间必须 0 重合**，按 offset 排序核对。
6. **优先最窄补丁**：能只改一个 `if-eqz` 分支就不要整方法替换。宽补丁（整段方法替换）只作调试变体，最终交付用最窄的等价补丁——改动面越小，功能回归越少。

判据：每个补丁都能解释「门控为什么恒真/恒假」，且「原字节 → 新字节」可离线回放。

## 3. 阶段 2：构建变体，逐变体验收

1. **脚本化构建**，不要手工改 zip：`解 payload → 替换 classes.dex → 重打包 → zipalign → apksigner`，每一步打 sha256。
2. 变体命名 `final_B / final_C / final_D`，每个变体只增加**一个变量**（一组补丁），便于二分定位回归。
3. 安装：`adb install -r -d <abs path>`；签名变化时先 `adb uninstall` 再装。
4. 每个变体至少：冷启动 1 次 + 主路径 1 条 + logcat 扫 `VerifyError|FATAL EXCEPTION|invalid arg count`。

判据：变体之间只有预期差异；出现崩溃或校验错误立刻回退上一个变体。

## 4. 阶段 3：整包验收矩阵（"功能正常"的唯一证据）

对最终候选包逐入口实测并落表：

| 入口 | 操作（坐标/路径） | 观察结果 | 阻塞点 | 是否补丁导致 | 证据（截图 sha256 / fact id） |

必测项：

1. **冷启动**：`adb shell am force-stop <pkg>` → `adb shell am start -n <pkg>/.MainActivity`，确认无激活页、无崩溃。
2. **每个底部导航 / 主模块**：点进去 → 截图 → 有内容，或有明确报错。
3. **有状态的功能**：操作后 force-stop + 冷启动，确认状态仍在（MMKV/SQLite），证明不是内存里的假象。
4. **依赖服务端的功能**：记录 host / path / status，供 §5 判定。
5. **崩溃扫描**：`adb shell logcat -d > /sdcard/log.txt` → `adb pull` → 主机统计。

仪器化技巧（对自带 HTTP 埋点的 App 特别有效）：
先找应用自己的日志 tag 与字段（如 `XxxHttp`、`operationId=`、`httpStatus=`），统计「请求数 / 状态码分布 / 耗时」，做**基线 vs 补丁版**对比。
示例量级：基线 587 req / 110 s、429×42；补丁版 13 req / 3.1 s、401×2、200×7。
这既证明功能确实跑通了服务端调用，也量化了补丁的副作用，比"看起来能用"强得多。

判据：每个入口都有明确结论（可用 / 服务端授权边界 / 补丁回归），不允许"没测到"。

## 5. 阶段 4：区分「服务端授权边界」与「补丁回归」

- 失败是 401/403，且固定落在服务端授权接口（签名、激活校验、机构登录）：
  1. 用**未修改的基线包**跑同一入口、同一操作，取同样日志。
  2. 基线同样失败 → **服务端授权边界**。结论写「补丁未引入回归；该功能依赖服务端授权，本地去激活不改变服务端判定」。
  3. 基线正常、补丁版失败 → **回归**，按补丁子集二分定位。
- **不要为了消掉 401 继续加补丁**：客户端补丁无法让服务端放行，继续打只会扩大改动面。
- 没有基线对照的失败，一律不能写成"可用"。

## 6. 阶段 5：交付冻结与自检

1. 基线 sha256：交付前 == 交付后（冻结基线不动）。
2. 交付目录只**新增 + 版本化**：`final_delivery.apk`、`MANIFEST.md`（补丁台账）、`MATRIX.md`（功能矩阵）、`EVIDENCE.md`（原始日志片段 + 截图哈希 + 设备信息）。
3. 自检脚本一次性校验（必须跑）：
   - 文档里每个截图的 sha256 == 实际文件哈希；
   - 文档声明的补丁条数 == 台账条数（手写数字必错，从清单 `count`）；
   - 交付包 sha256 == 文档记录值。
   输出形如 `checked 14 bad []`。
4. **文档在临时/意图目录改完后必须重新复制到交付目录**（常见漏步：MANIFEST 改完没同步，交付的还是旧版）。
5. 交付目录的 APK 不要再覆盖；要改就出新版本号。

判据：任何人拿交付目录里的 md + apk，能按 MATRIX 重放每个入口并得到同样结论。

## 7. 常见失败与处理

| 现象 | 原因 | 处理 |
|---|---|---|
| `adb shell` 里 `grep` 报 `not recognized as a cmdlet` | 宿主 PowerShell 先把 `$(...)` 插值展开 | 外层用**单引号**包整条 adb shell 命令，避免 `$(...)` |
| `grep -E "a|b"` 统计恒为 0 | 内层双引号被 adb shell 拆散 | 一个 pattern 一条 `grep -c`，或日志 pull 回主机用 Python 解析 |
| `2>/dev/null; ...` 复合命令结果异常（返回 0） | 重定向与 `;` 在设备端 shell 行为不可靠 | 不在 device 端做复杂管道，日志回主机分析 |
| Read 工具提示日志是 binary | loguru 写 GBK + ANSI 颜色码 | `open(p,'rb').read().decode('gbk','replace')` → 去 `\x1b\[[0-9;]*m` → 写 UTF-8；或 `$env:PYTHONIOENCODING='utf-8'` 直接 print |
| 点击后页面没变 | 子 tab 停留在上次状态（如"素材"页默认打开"收藏作者"） | 每次操作前先截图确认当前页，不要按固定坐标盲点 |
| 文档与实物不一致 | 改完忘同步 / 手写计数 | 跑 §6 自检脚本；数量从台账 count |
| 补丁后部分功能报错，越补越乱 | 把服务端边界当成回归 | 回 §5 做基线对照，确认是边界就停手，写进 MATRIX |

## 8. 何时失效

- 门控在 native 且带完整性自校验（签名校验 / SafetyNet）→ DEX 补丁会被检出，转 Frida 或 native patch。
- 授权纯服务端强校验且本地无缓存 → 只能交付「无门控 UI + 服务端按权限受限」，验收口径必须提前和任务目标对齐。
- 目标是 Flutter / RN / Unity → 业务代码不在 DEX，按对应引擎产物处理。
- 每个版本重新生成密钥或绑定证书 → 补丁点失效，必须重新静态定位，不要复用旧 offset。
