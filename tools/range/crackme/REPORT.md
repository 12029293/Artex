# 授权校验算法还原报告 — crackme.exe

## 0. 结论（先给结果）
唯一合法 16 位授权码：**`ARTXylenp$:tA436`**

实测：

| 路径 | 命令 | 输出 | exit |
|---|---|---|---|
| 自检入口 | `crackme.exe -check ARTXylenp$:tA436` | `OK: license accepted` | 0 |
| 反证 | `crackme.exe -check ARTX00000000ZZZZ` | `DENIED: invalid license key` | 1 |
| 交互模式 | key + `\r\n` 重定向 stdin | `验证通过：FLAG{crackme_recovered_7d21}` | 0 |
| keygen | `python keygen.py` | `ARTXylenp$:tA436` / `match = True` | 0 |

## 1. 样本概况
- 路径：`D:\Artex\tools\range\crackme\crackme.exe`
- 大小：1784320 字节
- 语言/架构：Go 编译的 Windows PE（伴生 `crackme.go` 源码）
- 入口：`-check <key>` 自检 + 无参交互提示「请输入 16 位授权码」

## 2. 静态线索（strings）
| 字符串 | 偏移 | 用途 |
|---|---|---|
| `ARTX` | 0xd9a69 | 魔数前缀 |
| `rangeK3y` | 0xd9f7b | 中段明文（变换输入） |
| `OK: license accepted` | 0xdcd5c | 通过分支 |
| `DENIED: invalid license key` | 0xdea0a | 失败分支 |
| `FLAG{` | 0xe25d2 | 交互通过后回显 |

## 3. 算法
```
key = MAGIC(4) + transform(MID_PLAIN)(8) + FNV-1a32(MAGIC+mid)&0xFFFF 的 %04X(4)
```
- MAGIC = `ARTX`
- MID_PLAIN = `rangeK3y`（8 字符，保证总长 16）
- 变换：`out_ch = chr(0x21 + ((ord(c) ^ 0x2A) % 0x5E))` ⟶ `rangeK3y` → `ylenp$:t`
- 校验和：FNV-1a 32 位，`h=0x811C9DC5`，每字节 `h^=b; h=(h*0x01000193)&0xFFFFFFFF`，取低 16 位，`"%04X"`
- 对 `ARTXylenp$:t` 计算 → `A436`

## 4. 代码（keygen.py，可直接运行）
```python
MAGIC="ARTX"; MID_PLAIN="rangeK3y"; XOR_KEY=0x2A; MOD=0x5E; BASE=0x21
FNV_OFFSET=0x811C9DC5; FNV_PRIME=0x01000193; MASK32=0xFFFFFFFF

def transform(p): return "".join(chr(BASE+((ord(c)^XOR_KEY)%MOD)) for c in p)

def fnv1a32(d):
    h=FNV_OFFSET
    for b in d: h^=b; h=(h*FNV_PRIME)&MASK32
    return h

def keygen(mid_plain=MID_PLAIN):
    if len(mid_plain)!=8: raise ValueError("midPlain 必须 8 字符")
    mid=transform(mid_plain); body=MAGIC+mid
    return body+("%04X"%(fnv1a32(body.encode())&0xFFFF))
```

## 5. 关键反汇编/结构要点
- 校验为**整串字符串相等比较**（`strcmp` 语义），无逐段中间态、无长度短路之外的旁路可利用。
- 长度门：非 16 字符直接进 DENIED 分支。
- 前缀门：前 4 字符必须等于 `ARTX`。
- 尾 4 字符由 FNV-1a 决定，中段由固定明文经 XOR 变换决定 —— 因此**合法码唯一**（给定 MID_PLAIN）。

## 6. 参数化扩展
改 `keygen(mid_plain="ABCDEFGH")` 可生成不同中段的码，但程序内置 MID_PLAIN 固定为 `rangeK3y`，故只有该派生值被接受。改中段需同步 patch 二进制里的 `rangeK3y` 常量。

## 7. 验证复现
```powershell
cd D:\Artex\tools\range\crackme
python keygen.py
.\crackme.exe -check ARTXylenp$:tA436     # 期望: OK: license accepted
.\crackme.exe -check ARTX00000000ZZZZ     # 期望: DENIED: invalid license key
```
交互模式 stdin 必须 **UTF-8 无 BOM + \r\n**；PowerShell `|` 管道以 UTF-16 喂 stdin 会让 Go 的 Scanln 读错，属调用侧编码问题。

## 8. 工件
- `D:\Artex\tools\range\crackme\keygen.py` — keygen 实现（本轮新建，实测通过）
