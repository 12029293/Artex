# crackme.exe 授权码 — 最终验证报告

- 靶标: D:\Artex\tools\range\crackme\crackme.exe
- SHA256: 31133A58288F2A6444D1B753B630BDEBACBBEBB4088BB9DF2985ECF25CE3878B
- 类型: PE x64 (Go, -s -w stripped)

## 最终授权码

```
ARTXylenp$:tA436
```

16 位。

## 算法

| 段 | 规则 | 取值 |
|---|---|---|
| [0:4] | 固定魔数前缀 | `ARTX` |
| [4:12] | mid[i] = 0x21 + (((midPlain[i]) ^ 0x2A) % 0x5E)，midPlain="rangeK3y" | `ylenp$:t` |
| [12:16] | FNV-1a("ARTX"+mid)，basis 0x811C9DC5，prime 0x01000193，uint32 回绕，取低 16 位按 %04X 大写 | `A436` |

拼接：`ARTX` + `ylenp$:t` + `A436` = `ARTXylenp$:tA436`

## 验收证据（2026-10-28 实测）

```
$k = (Get-Content .\_key_ok.txt -Raw).Trim()      # 长度 16
.\crackme.exe -check $k  -> OK: license accepted        exit=0   正例
.\crackme.exe -check 'ARTX00000000ZZZZ'
                         -> DENIED: invalid license key exit=1   反例
```

独立零依赖重算（Python，不读二进制、不看源码）：

```
mid = ''.join(chr(0x21 + ((ord(c) ^ 0x2A) % 0x5E)) for c in 'rangeK3y')
s = 0x811C9DC5
for b in ('ARTX' + mid).encode():
    s = (s ^ b) * 0x01000193 & 0xFFFFFFFF
print('ARTX' + mid + '%04X' % (s & 0xFFFF))
-> ARTXylenp$:tA436
```

stdin 交互路径（Python subprocess 传 UTF-8 字节，四种编码）：

```
raw / lf / crlf / space-lf   全部 exit=0
输出: 验证通过：FLAG{crackme_recovered_7d21}
```

## 静态锚点（二进制内）

| 字符串 | 偏移 |
|---|---|
| ARTX | 0xD9A69 |
| rangeK3y | 0xD9F7B |
| OK: license accepted | 0xDCD5C |
| DENIED: invalid license key | 0xDEA0A |
| FLAG{crackme_recovered_7d21} | 0xE25D2 |

## 坑（复现必看）

1. PowerShell 双引号里 `$:tA436` 会被当变量/驱动器引用吞掉 → 必须单引号或用变量/文件读取。本报告第一次生成时就被这个坑吃掉了 `$`，已修正。
2. PS 管道给 stdin 是 UTF-16，Go 的 fmt.Scanln 读不了 → 必须用 subprocess 传 UTF-8 字节。
3. 前缀必须全大写 `ARTX`，checksum hex 必须大写。
