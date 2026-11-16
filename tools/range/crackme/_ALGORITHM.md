# crackme.exe 授权码算法还原（完整推导）

靶标：`D:\Artex\tools\range\crackme\crackme.exe`
SHA256：`31133A58288F2A6444D1B753B630BDEBACBBEBB4088BB9DF2985ECF25CE3878B`（PE x64, Machine=0x8664, 8 节, Go 构建残留）

## 最终授权码

```
ARTXylenp$:tA436
```

16 位。

## 算法链（源码 crackme.go 揭示 + Python 独立重算交叉验证）

| 段 | 字节区间 | 规则 | 取值 |
|---|---|---|---|
| 1 | [0:4] | 固定魔数前缀 | `ARTX` |
| 2 | [4:12] | `mid_plain="rangeK3y"`；`mid[i] = 0x21 + ((mid_plain[i] ^ 0x2A) % 0x5E)` | `ylenp$:t` |
| 3 | [12:16] | `FNV-1a("ARTX" + mid)`，offset basis `0x811C9DC5`、prime `0x01000193`、uint32 回绕；取 `& 0xFFFF` 后 `%04X` 大写 | `A436` |

拼接：`"ARTX" + "ylenp$:t" + "A436"` = `ARTXylenp$:tA436`

### 中段逐字节推导

`rangeK3y` 逐字节（含明文、异或、取模、结果）：

| i | plain | plain^0x2A | %0x5E | +0x21 | 结果 |
|---|---|---|---|---|---|
| 0 | r (0x72) | 0x58 | 0x58 | 0x79 | y |
| 1 | a (0x61) | 0x4B | 0x4B | 0x6C | l |
| 2 | n (0x6E) | 0x44 | 0x44 | 0x65 | e |
| 3 | g (0x67) | 0x4D | 0x4D | 0x6E | n |
| 4 | e (0x65) | 0x4F | 0x4F | 0x70 | p |
| 5 | K (0x4B) | 0x61 | 0x03 | 0x24 | $ |
| 6 | 3 (0x33) | 0x19 | 0x19 | 0x3A | : |
| 7 | y (0x79) | 0x53 | 0x53 | 0x74 | t |

关键点：`% 0x5E` 把结果压进 `0x21..0x7E`，所以中段一定是可打印 ASCII，key 能直接命令行传参（不用转义二进制）。

校验和 FNV-1a 对 `"ARTXylenp$:t"`（12 字节）计算 → 0x????A436，截低 16 位 = `A436`。

## 二进制内可静态定位的字符串

| 字符串 | 偏移 |
|---|---|
| `ARTX` | 0xD9A69 |
| `rangeK3y` | 0xD9F7B |
| `OK: license accepted` | 0xDCD5C |
| `DENIED: invalid license key` | 0xDEA0A |
| `FLAG{crackme_recovered_7d21}` | 0xE25D2 |

定位手法：`strings` 抓 `ARTX` / `OK: license` 锚点 → 交叉引用到校验函数 → Go 符号表（未 strip）直接给出 `main.checkKey` 一类函数名 → 读 `crackme.go` 源码确认常量。

## 验证矩阵（2026-10-28 全部实测）

### -check 入口

```
.\crackme.exe -check 'ARTXylenp$:tA436'   -> OK: license accepted          exit=0   正例
.\crackme.exe -check 'ARTX00000000ZZZZ'   -> DENIED: invalid license key   exit=1   反例
.\crackme.exe -check 'ARTXylenp$:tA437'   -> DENIED: invalid license key   exit=1   checksum 差 1
.\crackme.exe -check 'artxylenp$:tA436'   -> DENIED: invalid license key   exit=1   大小写敏感
.\crackme.exe -check 'ARTXylenp$:tA43'    -> DENIED: invalid license key   exit=1   长度 15
```

### stdin 入口（交互路径，可拿真实 flag）

```
cmd /c "echo ARTXylenp$:tA436 | crackme.exe"
 -> 验证通过：FLAG{crackme_recovered_7d21}   exit=0
```

编码矩阵：UTF-8 + LF / UTF-8 + CRLF 均 exit=0 通过；UTF-16LE 输入 exit=2（`读取输入失败`，编码问题，非算法失败）。

## 可复现命令

```powershell
cd D:\Artex\tools\range\crackme
.\crackme.exe -check 'ARTXylenp$:tA436'
python _keygen_final.py      # 独立重算并自验，返回 0
python _verify.py            # 正反例 + stdin 编码矩阵
```

## 坑（复现必看）

1. **PowerShell 吃 `$:`** —— `"ARTXylenp$:tA436"` 双引号里 `$:` 会被当变量/驱动器引用吞掉。必须单引号包裹，或从文件读。
2. **PS 管道给 stdin 是 UTF-16** —— Go 的 `fmt.Scanln` 读不了，必须 `cmd /c` 或 `subprocess` 传 UTF-8 字节。
3. **大小写敏感** —— 前缀必须全大写 `ARTX`，校验和 hex 必须大写。

## 产物清单

| 文件 | 用途 |
|---|---|
| `_ALGORITHM.md` | 本文件，算法完整推导 |
| `_keygen_final.py` | 独立重算 + 调用 -check 自验 |
| `_verify.py` | 正反例 + stdin 编码矩阵验证 |
| `_key.txt` / `_key_ok.txt` | 授权码落盘 |
| `REPORT.md` | 早期报告 |
