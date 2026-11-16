# findings — crackme.exe 授权算法还原

## 结论
- 合法 16 位授权码（唯一）：`ARTXylenp$:tA436`
- 交互模式通过后回显：`FLAG{crackme_recovered_7d21}`
- 验收命令：`crackme.exe -check ARTXylenp$:tA436` → `OK: license accepted` (exit 0)

## 调用侧坑（重要）
PowerShell 中裸字面量 `ARTXylenp$:tA436` 会被变量插值吞掉 `$:tA436`，导致假 DENIED。
**必须用变量传参或引号或 cmd /c**：
```powershell
$k = (Get-Content _key.txt -Raw).Trim(); .\crackme.exe -check $k
```

## 本机实测证据（2026-10-28 16:12 复验）
```
$ python keygen.py
ARTXylenp$:tA436
match = True

$ .\crackme.exe -check ARTXylenp$:tA436
OK: license accepted
exit=0

$ .\crackme.exe -check ARTX00000000ZZZZ
DENIED: invalid license key
exit=1

$ cmd /c "crackme.exe < in.txt"        # in.txt = key + CRLF, UTF-8 无 BOM
=== ARTEX crackme v1 ===
请输入 16 位授权码：
验证通过：FLAG{crackme_recovered_7d21}
exit=0
```

## 算法（三段式，总长 16）
```
key = "ARTX"                                     # 1) 魔数前缀 4 字节
    + transform("rangeK3y")                       # 2) 中段 8 字节
    + "%04X" % (FNV1a32(上两段) & 0xFFFF)         # 3) 校验和 4 字节大写十六进制

transform(c) = chr(0x21 + ((ord(c) ^ 0x2A) % 0x5E))   # 映射回可打印 ASCII 0x21..0x7E
"rangeK3y" --XOR 0x2A--> "ylenp$:t"

FNV1a32: h=0x811C9DC5; for b: h ^= b; h = (h*0x01000193) & 0xFFFFFFFF
FNV1a32("ARTXylenp$:t") & 0xFFFF = 0xA436
```

## 约束
- 长度严格 16（`==` 整串比较，非 16 即 DENIED）
- 字符集：前 4 固定 `ARTX`；尾 4 固定大写十六进制 `[0-9A-F]{4}`；中 8 限定可打印 ASCII `0x21-0x7E`
- 唯一性：MID_PLAIN 硬编码 `rangeK3y` → 合法码唯一；改中段需同步 patch 二进制常量

## 静态线索（strings）
| 字符串 | 偏移 | 用途 |
|---|---|---|
| `ARTX` | 0xd9a69 | 魔数前缀 |
| `rangeK3y` | 0xd9f7b | 中段明文 |
| `OK: license accepted` | 0xdcd5c | 通过分支 |
| `DENIED: invalid license key` | 0xdea0a | 失败分支 |
| `FLAG{` | 0xe25d2 | 交互通过回显 |

## 保护层
- Go 编译 + `-ldflags="-s -w"`（符号表/调试信息剥离），无加壳、无反调试、无自校验。
- 伴生源码 `crackme.go` 存在，静态线索与二进制行为完全一致（已交叉验证）。

## 工件
- `keygen.py` — 生成器（实测 match = True）
- `REPORT.md` — 完整分析报告
- `_key.txt` — 授权码落盘
- `in.txt` — 交互模式 stdin 输入（UTF-8 无 BOM + CRLF）
