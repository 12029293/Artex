# ARTEX MCP 连接器

把本地 ARTEX 实例包装成标准 MCP 服务器，让任意 MCP 客户端（WorkBuddy / Claude Desktop / Cursor / ARTEX 自身）用自然语言直接操作 ARTEX 的任务、目标、意图、发现和工作区文件。

## 为什么需要它

ARTEX 已经有完整的 REST API，但 MCP 客户端不会直接说 HTTP。这个连接器做三件事：

1. **协议翻译**：MCP（stdio / Streamable HTTP 双传输）↔ ARTEX REST
2. **鉴权自动化**：读本地 `jwt.key` 自动签发 HS256 令牌，不用手填密码、不用管 7 天过期
3. **语义封装**：把 `POST /api/tasks/17/intents/2416/rerun` 这种路径，封装成 `artex_rerun_intent(task_id=17, intent_id=2416)`

## 两种传输，别选错

| 传输 | 客户端配置形态 | 适用 |
|---|---|---|
| **stdio**（推荐） | `command` + `args` | WorkBuddy / Claude Desktop / Cursor 等以子进程方式拉起 |
| Streamable HTTP | `url` | 需要多客户端共享一个常驻服务时 |

⚠️ **最常见的坑**：配置里写了 `command` + `args`，却让脚本起 HTTP 服务。
这样客户端会通过 stdin 发 `initialize`，但进程在监听端口、从不读 stdin，
结果就是 `MCP initialize timed out`。**用 `command` 就必须带 `--stdio`。**

## 配置

### 方式一：stdio（推荐）

```json
{
  "mcpServers": {
    "artex": {
      "command": "C:\\Users\\Administrator\\.workbuddy\\binaries\\python\\versions\\3.13.12\\python.exe",
      "args": ["D:\\Artex\\tools\\mcp\\artex_mcp_connector.py", "--stdio"],
      "env": {
        "ARTEX_BASE": "http://127.0.0.1:8787",
        "ARTEX_HOME": "D:\\Artex",
        "PYTHONIOENCODING": "utf-8",
        "PYTHONUTF8": "1"
      }
    }
  }
}
```

要点：
- `command` 用 **Python 绝对路径**，别写 `python`——GUI 进程的 PATH 未必解析得到
- `PYTHONUTF8` / `PYTHONIOENCODING` 必加，否则中文任务名在 Windows 下会乱码
- `ARTEX_HOME` 指向 ARTEX 安装目录（找 `jwt.key` 用）；不设则默认 `D:/Artex`

WorkBuddy 用户改 `C:\Users\Administrator\.workbuddy\mcp.json`，然后在连接器管理页点「信任」。

### 方式二：HTTP（多客户端共享）

```bat
cd D:\Artex\tools\mcp
start-mcp.cmd
```

```json
{
  "mcpServers": {
    "artex": { "url": "http://127.0.0.1:8790/mcp" }
  }
}
```

## 自检与测试

```bash
# 不启动服务，只验证「读 jwt.key → 签令牌 → 调 ARTEX」这条链路
python artex_mcp_connector.py --selfcheck

# stdio 传输端到端测试（真实子进程 + stdin/stdout，17 项断言）
python test_stdio.py

# HTTP 传输端到端测试（进程内起服务，40 项断言）
python test_inproc.py

# 验证对 17 号任务的实际操作能力
python verify_task17.py
```

## 工具清单（21 个）

### 任务
| 工具 | 说明 |
|---|---|
| `artex_list_tasks` | 列出全部任务，可按 status 过滤 |
| `artex_get_task` | 任务详情 + 目标 + 意图（一次调用看全貌，推荐首选） |
| `artex_create_task` | 新建任务 |
| `artex_control_task` | start / pause / resume / stop / cancel |

### 意图（执行单元）
| 工具 | 说明 |
|---|---|
| `artex_list_intents` | 列某任务的意图及状态，定位卡点 |
| `artex_rerun_intent` | 重跑单条 blocked/exhausted/stopped 意图 |
| `artex_rerun_blocked` | 批量重跑全部 blocked 意图 |
| `artex_send_message` | 给执行中的意图发人工指令（人在环路） |

### 目标
| 工具 | 说明 |
|---|---|
| `artex_list_goals` | 列出目标及达成状态 |
| `artex_add_goal` | 新增目标（可复活已完成任务） |
| `artex_update_goal` | 改目标文本或状态 |
| `artex_delete_goal` | 硬删除目标（危险） |

### 发现 / 资产
| 工具 | 说明 |
|---|---|
| `artex_list_findings` | 列漏洞发现，按任务/严重级别过滤 |
| `artex_get_finding` | 单个发现完整详情 |
| `artex_list_assets` | 列资产（域名/IP/端口/站点/端点） |

### 工作区 / 运维
| 工具 | 说明 |
|---|---|
| `artex_ws_list` | 列工作区目录 |
| `artex_ws_read` | 读工作区文件 |
| `artex_ws_write` | 写工作区文件 |
| `artex_logs` | 服务端日志 |
| `artex_stats` | 全局统计 |
| `artex_health` | 健康检查（排错第一步） |

## 典型用法

**看某个任务卡在哪：**
> 用 artex_get_task 看 17 号任务的意图清单，哪些是 blocked

**重跑卡住的意图：**
> 把 17 号任务里 blocked 的意图全部重跑

**跨任务找漏洞：**
> 列出所有 high 及以上级别的发现

**纠偏正在跑的任务：**
> 给 17 号任务的 2416 意图发消息，让它改用 fans/list 的 remark 参数

## 实现要点

- **纯标准库**，零依赖（不需要 `pip install`）
- 自动 JWT 续期：401 时强制刷新一次令牌再重试，调用方无感
- 错误信息保留 ARTEX 原始响应体，方便排查
- 支持 JSON-RPC 批量请求、通知（202 无响应）、标准错误码（-32700/-32601/-32602/-32603）

## 测试

```bash
# stdio 传输（客户端实际用的方式）：真实子进程 + stdin/stdout，17 项断言
python test_stdio.py

# HTTP 传输：进程内起真实服务，40 项断言
python test_inproc.py
```

## 环境变量

| 变量 | 默认值 | 说明 |
|---|---|---|
| `ARTEX_BASE` | `http://127.0.0.1:8787` | ARTEX 服务地址 |
| `ARTEX_HOME` | `D:/Artex` | ARTEX 安装目录（用于找 `jwt.key`） |
| `PYTHONUTF8` | — | 建议设 `1`，避免中文乱码 |
| `PYTHONIOENCODING` | — | 建议设 `utf-8` |

## 排错

| 现象 | 原因 | 处理 |
|---|---|---|
| `MCP initialize timed out` | 用 `command` 拉起但没加 `--stdio` | args 里加 `--stdio` |
| 启动即退出、无报错 | `command` 写的 `python` 不在 GUI 的 PATH 里 | 改用 Python 绝对路径 |
| `连不上 ARTEX` | ARTEX 没启动 | 先启动 ARTEX（`start-all.cmd`） |
| `读不到 jwt.key` | 路径不对或文件缺失 | 确认 `D:\Artex\jwt.key` 存在，或设 `ARTEX_HOME` |
| 401 循环 | `jwt.key` 与服务端不匹配 | 重启 ARTEX 让密钥重新生成 |
| 中文任务名乱码 | 未设 UTF-8 环境变量 | env 里加 `PYTHONUTF8=1` |
| 端口占用（HTTP 模式） | 8790 被占 | 换端口：`start-mcp.cmd 8791` |

调试 stdio 问题时，直接手动喂一条报文最直观：

```bash
echo '{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2025-06-18","capabilities":{},"clientInfo":{"name":"t","version":"1"}}}' | python D:\Artex\tools\mcp\artex_mcp_connector.py --stdio
```

有正常 JSON 响应 = 服务端没问题，故障在客户端配置。

## 关于任务 17 的重要结论

本连接器最初是为了「直接对 17 号任务（剧里剧外接口）进行处理」而做的。在接入过程中，通过实测得出了与任务原有文档不同的结论，详见 `D:\Artex\data\tasks\17\i2425\FINDINGS.md`。

核心是：**原文档认为「签名算法待还原」，实际上不存在可还原的客户端签名算法**——`sign` 和 `_at` 都是服务端登录后下发的会话令牌，客户端只是原样回传。具体证据和绕过方案见该文档。
