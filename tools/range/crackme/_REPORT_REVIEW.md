# crackme.exe — 独立复核报告（π · 2026-10-28）

## 验收结论
- 唯一合法 16 位授权码：`ARTXylenp$:tA436`
- `crackme.exe -check ARTXylenp$:tA436` → `OK: license accepted`，exit 0
- stdin 交互路径 → `验证通过：FLAG{crackme_recovered_7d21}`，exit 0

## 复核方式（不依赖前轮结论，独立重算）
脚本：`_re_indep.py`，从 `crackme.go` 常量出发重新实现算法并调用真实二进制。

```
mid          = 0x21 + ((plain[i] ^ 0x2A) % 0x5E)  over "rangeK3y"  =>  ylenp$:t
fnv1a32      h=0x811C9DC5, h^=b, h=(h*0x01000193)&0xFFFFFFFF
fnv1a32("ARTXylenp$:t") & 0xFFFF = 0xA436
key = "ARTX" + "ylenp$:t" + "A436" = ARTXylenp$:tA436
```

## 实测矩阵（本轮真实输出）
| 输入 | 输出 | exit | 判定 |
|---|---|---|---|
| ARTXylenp$:tA436 | OK: license accepted | 0 | PASS 正例 |
| ARTX00000000ZZZZ | DENIED: invalid license key | 1 | PASS 反例 |
| ARTXylenp$:tA437 | DENIED: invalid license key | 1 | PASS 校验和差1 |
| artxylenp$:tA436 | DENIED: invalid license key | 1 | PASS 大小写敏感 |
| ARTXylenp$:tA43 | DENIED: invalid license key | 1 | PASS 长度15 |
| stdin 交互 | 验证通过：FLAG{crackme_recovered_7d21} | 0 | PASS |

脚本退出码：`ALL PASS` / EXIT=0。

## 为什么唯一
- 长度为整串 `==` 比较，前缀硬编码 `ARTX`
- 中段由硬编码 `rangeK3y` 单向变换得出
- 尾段是前两段的 FNV-1a 低16位 → 无自由度
故给定该二进制，合法码唯一。

## 复现
```
cd D:\Artex\tools\range\crackme
python _re_indep.py     # 期望 ALL PASS, EXIT=0
```

## 产物
- `_re_indep.py` 本轮独立复核脚本
- `_ALGORITHM.md` / `REPORT.md` / `findings.md` 前轮完整推导
- `keygen.py` / `_keygen_final.py` 生成器
- `_key.txt` 授权码落盘

## 剩余风险
- 伴生源码 `crackme.go` 在目录内，静态分析可直接读常量；若目标要求"纯二进制无源码"场景，需剔除该文件后仅用 PE 分析复现（strings 锚点 `ARTX`@0xD9A69、`rangeK3y`@0xD9F7B 已在 _ALGORITHM.md 记录，路径可用）。
- stdin 喂入须 UTF-8 无 BOM；PowerShell 管道为 UTF-16 会走 exit=2（调用侧问题，非算法问题）。
