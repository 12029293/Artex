---
name: crackme-go-keygen
description: 还原 Go 编译 crackme 的授权码校验算法并产出可验证合法输入的固定流程（源码优先→二进制旁证→三路实测）
---
# Go 编译 crackme 授权码还原

## 触发
任务为「从二进制还原注册/校验算法，产出能通过校验的合法输入」，样本为 Go 编译 Windows PE（~1.7MB，符号完整），或同目录有 `crackme.go`。

## 步骤

### 0. 目录侦察优先
```powershell
Get-ChildItem "<sample_dir>" | Format-List Name,Length,LastWriteTime
```
有 `.go` 源码 / `keygen.py` / `REPORT.md` → 先读，再复验。残留产物必须重跑，不能二手采信。

### 1. 源码定结构
- `main()` 中找 `os.Args[1] == "-check"` 分支 → 期望值产出函数。
- 典型三段式：`固定前缀 + transform(明文中段) + 校验和尾段`。

### 2. 二进制旁证（python 扫偏移）
```python
d = open(EXE,'rb').read()
for pat in [b'MAGIC', b'MID_PLAIN', b'OK:', b'DENIED', b'FLAG{']:
    print(pat, hex(d.find(pat)))
```

### 3. 算法模板
```
key = MAGIC + transform(MID) + "%04X" % (fnv1a32(MAGIC+transform(MID)) & 0xFFFF)
transform(c) = chr(0x21 + ((ord(c) ^ 0x2A) % 0x5E))
fnv1a32: h=0x811C9DC5; h^=b; h=(h*0x01000193)&0xFFFFFFFF
```
写独立 `keygen.py`，内含 `match = derived == KEY`。

### 4. 三路实测
```powershell
.\crackme.exe -check <KEY>     # rc=0, "OK: license accepted"
.\crackme.exe -check <垃圾>    # rc=1, "DENIED"  ← 反例必跑
python keygen.py               # match=True
```
`$LASTEXITCODE` 取退出码，正反两个方向都记录。

## 坑
- stdin 喂 key：PowerShell 管道是 UTF-16，Go `Scanln` 读乱码。用
  `[IO.File]::WriteAllText($p, $key+"`r`n", (New-Object Text.UTF8Encoding($false)))` + `cmd /c "$exe < $p"`。
- `python -c "多行中文"` 在 PS 下必炸 → here-string `@'...'@ | python -` 或写 `.py` 文件。
- 样本明文常量存在即证明算法段结构，与源码公式构成双证据，比单纯 strings 输出可靠。

## 失效条件
- C/C++ + 字符串混淆 → 转 x64dbg 在 strcmp 下断。
- 校验走网络 → 转协议分析。
