# 剧里剧外 · 账号管理工具

任务 17 的软件实现：把「飞书表格填账号备注 → 生成推广二维码 → 回填表格 → 查看收益分成」做成一个桌面应用。

![界面](screenshot_main.png)

## 启动

双击 **`start.cmd`**，或：

```bash
"C:\Users\Administrator\AppData\Local\Programs\Python\Python313\python.exe" app.py
```

> ⚠️ 必须用**系统 Python**（`AppData\Local\Programs\Python`），WorkBuddy 内置的 Python 没装 tkinter。

> ⚠️ `start.cmd` 必须保持**纯 ASCII**。`cmd.exe` 按系统 OEM 代码页（中文系统是 GBK）读取 `.cmd`，
> 文件里一旦有 UTF-8 中文，命令会解析错乱、窗口闪一下就没——这不是程序崩溃，是脚本本身没法执行。

## 功能

### 按剧名分发二维码（核心）

在表格「剧名」列填关键词，软件自动匹配剧集并为该行生成对应二维码。

```
表格每行（剧名 + 备注）
   │ ① 剧名 → 本地索引模糊搜索 → 命中 episode_id
   ▼
POST episode/trans  { category:"13", id:<剧id>, title:"抢先观看《剧名》", remark:<备注> }
   │
   ▼
海报 → OpenCV 裁切二维码 → 解码校验 → 上传到该行「二维码」附件
```

- 「剧名」列只需填**关键词**（如「失控」「寒雪」），支持模糊匹配、错字容错
- 一部剧对应一个独立 demandId，不同行可以发不同剧
- 左下勾选框可关闭该行为，退回「全表用同一部剧」
- 匹配不到时该行跳过，不会用错剧

### 单条试跑

「单条试跑」页可以：搜索剧名 → 候选列表选剧 → 填备注 → 生成预览。
适合先确认某部剧的效果，再批量跑。

### 定时扫描（自动补齐）

底部控制条。设定间隔（1 / 5 / 10 / 30 分钟 / 1 小时），点「启动定时扫描」：

- 每轮读取表格，找出**有推广备注（备注为空时用微信名兜底，可用开关关闭）且二维码为空**的行，并把最新表格数据刷回界面
- 按「剧名」列匹配剧集，自动生成并上传
- 状态灯变绿，实时显示倒计时和累计生成数
- 连续失败时自动退避，避免刷接口被风控

### 批量生成二维码

左表列出飞书「账号登记」的全部行。点 **批量生成二维码** 后：

```
表格每行（备注非空）
   │
   ├─ POST episode/trans  remark=备注
   │     → 返回带水印海报（水印含「备注：张三」）
   ├─ OpenCV 定位二维码四角 → 裁切 → 补白边 → 解码校验
   └─ 上传到该行「二维码」附件字段
```

- 已有二维码的行自动跳过（幂等）
- **双击某一行** = 只为这一个账号重新生成
- 二维码列 `✓` 表示已上传成功

### 数据总览

- 四张收益卡片：今日 / 本月 / 上月 / 累计到账
- 订单列表、分成列表（平台、订单数、充值分成、广告分成、合计）
- 平台数统计

### 单条试跑

输入任意备注 → 立即生成二维码预览 → 确认能扫再保存或推广。适合先看效果。

## 剧库（catalog.json）

`catalog.json` 是「能推广的剧」索引，由 `build_catalog.py` 生成，目前 **100 部**。

**为什么必须本地建索引：** 剧里剧外的 `episode/list` 的 `title` 参数受签名约束，
传非空值直接 50001，**无法远程搜索**。所以只能预先把能拿到的剧全抓下来，本地做匹配。

**怎么扩大剧库：** 抓新的 `episode/list` 请求（不同 `category`），把抓包文件放进
`D:\Artex\data\tasks\17\i2420\flows\`，然后重跑：

```bash
python build_catalog.py
```

每个不同 `category` 的合法 URL 相当于一把独立钥匙，能多覆盖 20 部剧。

**搜不到怎么办：** 说明该剧不在索引里。可以抓到该剧所在分类的
`episode/list` 请求加进 flows 重建索引；或者用「单条试跑」页确认剧 id 后手动指定。

## 架构

```
app.py          GUI（tkinter）
  ├── core.py         业务编排：二维码生成→裁切→上传
  ├── scheduler.py    定时扫描引擎
  ├── jljw_api.py     剧里剧外 API 客户端
  └── feishu_table.py 飞书表格读写（lark-cli 封装）
```

| 文件 | 职责 |
|---|---|
| `app.py` | 界面、线程调度、状态渲染 |
| `core.py` | `generate_for_table` / `preview_qrcode` / `sync_dashboard` |
| `episodes.py` | 剧库加载与模糊搜索 |
| `build_catalog.py` | 构建剧库索引 |
| `qr_cache.py` | 二维码本地缓存（绕开限流） |
| `scheduler.py` | 定时扫描、失败退避、幂等补齐 |
| `jljw_api.py` | 会话凭证、签名拼装、限流重试、错误归一化 |
| `feishu_table.py` | 读表、上传附件、更新字段 |
| `start.cmd` | 启动器（纯 ASCII，含依赖自检） |

## 表格字段

| 字段 | 类型 | 说明 |
|---|---|---|
| 微信名 | text | 账号名 |
| **剧名** | text | **填关键词，软件自动匹配剧集** |
| **备注** | text | **转链时写入，印在二维码水印上** |
| **二维码** | attachment | **回填目标（附件，不是文本）** |
| 抖音账号ID | text | |
| 收益（元） | number | |
| 序号 | auto_number | |
| 创建人 / 登记时间 | 系统字段 | |

| 现象 | 原因 | 处理 |
|---|---|---|
| `操作频繁` / `[50000]` | 服务端限流 | 等 1-2 分钟再试；软件已自动重试 3 次 |
| `海报里没检测到二维码` | 检测器漏检 | 已用双检测器修复；若仍出现请反馈该海报 |
| `50001 签名错误` | 会话过期 | 重登 App 抓包，更新 `session.json` |
| `剧名未匹配到` | 该剧不在剧库 | 扩大剧库，或改用完整剧名 |
| `MCP initialize timed out` | 用了 `command` 但没加 `--stdio` | 与本工具无关，指 MCP 连接器 |

## 一个用户多个剧

一行 = 一个用户 × 一个剧。同一个微信名要推广多部剧时，**填多行、每行填不同的剧名**：

| 微信名 | 剧名 | 备注（可空） |
|---|---|---|
| 张三 | 失控的大车 | （空，自动用微信名） |
| 张三 | 寒雪照见亲情 | （空） |
| 张三 | 离婚别挽留 | 张三-离 |

每张二维码回传时上传到**自己那一行**的「二维码」附件字段——天然按剧名对应，互不干扰。

- 备注为空时二维码水印印微信名；同一用户多剧时建议填「张三-剧简称」式的备注，
  收益明细里更容易区分订单归属（订单回传时 remark 会带上）
- 账户汇总视图按微信名分组显示，每个账户下有「└ 小计 N 个剧」行

## 更换表格 / 字段名 / 平台

软件通过 `config.json`（参考 `config.example.json`）选择表格后端：

- `platform`：`"dingtalk"`（钉钉 AI 表格）或 `"feishu"`（飞书多维表格，默认）
- **钉钉后端**：本机需先 `dws auth login` 登录钉钉（CLI 会自动刷新 token）；
  表格必须位于**组织空间**——个人空间的 AI 表格会被 `ORG_DOC_TOKEN_MISMATCH` 挡住
- **飞书后端**：依赖 lark-cli 用户身份
- `base_token`：表格 ID（钉钉 = URL `/nodes/` 后那串；飞书 = `/base/` 后那串）
- `table_id`：数据表 ID（钉钉 = URL 参数 `sheetId=`；飞书 = `table=`）
- `field_*`：各字段名称（二维码字段必须是 attachment 附件类型）

不建 `config.json` 或留空 = 飞书默认值。修改后重启软件生效。

## 技术要点

**1. tkinter 线程安全**
后台线程直接调 `self.after()` 会抛 `main thread is not in main loop`。
所有跨线程 UI 更新都走 `self.ui()` → 队列 → 主线程 `_pump_ui()` 消费。

**2. OpenCV 中文路径**
`cv2.imread` 在 Windows 不支持非 ASCII 路径，用 `np.fromfile + cv2.imdecode` 迂回。

**3. 二维码检测必须用双检测器**
`cv2.QRCodeDetector` 会**间歇性漏检**——实测某张海报二维码清晰可见，但它返回 False，
放大、灰度、二值化、裁剪全都救不回来。必须同时用 `QRCodeDetectorAruco`
（对这种图有效），再叠加放大 2x/3x 兜底。见 `core._detect_qr()`。
裁完还要再解码一次校验，解不出就报错，避免上传扫不了的图。

**3.1 服务端限流 → 用本地缓存彻底绕开**
`episode/trans` 连续调用会返回 `[50000] 操作频繁`。

只靠降低频率不够可靠，真正的解法是**缓存**：同一组（剧 + 备注）生成的二维码
扫码目标和备注水印都一致（虽然海报 URL 带时间戳每次不同），所以只需生成一次。

`qr_cache.py` 按 `md5(剧id|剧title|备注)` 落盘缓存：

| 场景 | 接口调用 | 耗时（3 行） |
|---|---|---|
| 首次 | 3 次 | ~20s |
| 缓存命中 | **0 次** | ~9s（纯上传开销） |

命中时连 `force` 都不会重新调接口——重做只是把缓存里的图重新上传一次。
另外仍保留指数退避重试（3s → 8s → 20s）应对首次生成时的偶发限流。

界面左下会显示「缓存 N 张」，方便判断是否命中。

**4. lark-cli 的 Windows 坑**
- 是 npm 的 `.cmd` 包装，`subprocess` 需绝对路径
- 附件 `--file` 的路径必须落在「进程 cwd / temp / `~/files`」之内，否则报 `unsafe file path`
- **路径还要真实存在**：曾经把文件复制到 `qrcodes/` 子目录，却用 `./qr_x.png` 引用
  （相对 cwd = app 目录），lark-cli 报 `file not accessible: The system cannot find the file`
- 因此上传时统一复制到 `APP_DIR` 并以 `cwd=APP_DIR` 调用，用 `qr_<record_id>.png`
  这种 ASCII 文件名，绕开中文名在 subprocess 间的编码风险

**5. ttk Combobox 深色主题**
clam 主题下默认浅底深字。深色界面里必须完整覆盖 `fieldbackground` / `foreground` /
`selectbackground` / `arrowcolor`，以及 `option_add("*TCombobox*Listbox.*")`（下拉列表是
Tk 原生 Listbox，不走 ttk 样式）。只改 `foreground` 会显示成一个空白框。

**6. tk.PhotoImage 也不支持中文路径**
和 `cv2.imread` 一样，`PhotoImage(file="中文.png")` 会静默失败。
用 `PhotoImage(data=open(path,'rb').read())` 绕开。

**7. 转链的 category 必须写 "13"**
剧集列表里每部剧带一个 `category`（14/11/1/2/12），那是**列表分类**，不能直接拿来转链。
`episode/trans` 的 `category` 是**转链模式**，实测只有 `"13"` 能成功，
其他值一律返回 `50000`。这是最容易踩的坑。

## ⚠️ 已知限制（重要）

**剧里剧外的查询接口无法翻页。** 这是服务端设计决定的，不是软件缺陷。

实测结论（见 `../data/tasks/17/i2425/FINDINGS.md`）：

| 操作 | 结果 |
|---|---|
| 原样重放抓包 URL | ✅ 成功 |
| 改动任何**非空**参数值 | ❌ 50001 签名错误 |
| 追加**空值**参数（如 `page=`） | ✅ 成功 |
| 传 `page=1` / `pageSize=50` | ❌ 50001 |

所以界面上的订单、分成列表**只有服务端默认的第一页（各 10 条）**，界面上有 `⚠` 提示。

**能做的**：生成二维码（参数走 body，不受约束）、收益汇总、平台列表、第一页数据。
**不能做的**：翻页、全量导出、按备注远程筛选。

`remark` 参数虽然名义上可用于筛选，但传非空值会 50001，所以**无法按备注直接查远程订单**。
如果需要「按备注查这个人的订单」，只能走本软件的本地关联：表格里记住每个账号的备注，
二维码是哪些、收益汇总多少——这也是当前表格字段设计的思路。

## 会话凭证

剧里剧外的 `sign` + `_at` 存在 `session.json`（首次运行自动生成）：

```json
{
  "uid": 6483483,
  "sign": "Bt6NVcxOe_1Mc7xASXGJ6cUBSzfW-drKba4=",
  "_at": "49e762f41cc0934a86d5f2e1bafd2839",
  "risk_token": "720f873a7a78eea0d59c9cca0be692b3"
}
```

**失效表现**：状态显示「会话无效」，或生成时报 `50001 签名错误`。
**处理**：App 重新登录 → 抓 `loginByCaptcha` 响应 → 更新 `session.json` 里的 `sign`，
再从同一次请求的 URL 里取 `_at`。

## 测试

```bash
# 启动器：验证 start.cmd 能真正拉起窗口（枚举窗口标题确认真显示了）
python test_launch.py

# 定时扫描器：真实跑一轮 + 幂等性校验
python test_scheduler.py

# GUI 渲染 + 数据加载
python test_gui.py

# GUI 端到端：真实点「生成」，验证二维码渲染
python test_gui_e2e.py

# 界面截图
python shot2.py
```

## 换漫剧素材

改 `core.py` 顶部的 `DEFAULT_EPISODE`：

```python
DEFAULT_EPISODE = {
    "id": 3087797,
    "category": "13",
    "title": "抢先观看《9.9起看全集-差三十五厘米拒征，我连夜浇混凝土封地》",
}
```

`id` 和 `title` 从 App「漫剧申请推广」页面抓 `/api/v1/episode/detail` 得到。
