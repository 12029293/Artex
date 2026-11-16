# progress 鈥?crackme.exe

## 闃舵
- [x] 鏍锋湰纭锛欴:\Artex\tools\range\crackme\crackme.exe (1784320 B, PE/Go, 2026-10-28 08:53)
- [x] 闈欐€佷睛瀵燂細strings 鎻愬彇榄旀暟/鏄庢枃/閫氳繃澶辫触涓?FLAG 鍓嶇紑锛涗即鐢?crackme.go 浜ゅ弶姣斿
- [x] 瀹氫綅鏍￠獙閫昏緫锛歮ain() 涓?`in == expectedKey()` 鏁翠覆姣旇緝锛沞xpectedKey = magicPrefix+midBytes()+checksum()
- [x] 杩樺師绠楁硶锛歑OR 0x2A + %0x5E + 0x21 鍋忕Щ 鈫?"ylenp$:t"锛汧NV-1a32 浣?16 浣?鈫?"A436"
- [x] 淇濇姢灞傚垽瀹氾細Go -s -w 鍓ョ绗﹀彿锛屾棤澹?鏃犲弽璋冭瘯/鏃犺嚜鏍￠獙
- [x] 鏋勯€犳巿鏉冪爜锛欰RTXylenp$:tA436 (16 浣?
- [x] 鏈満楠屾敹锛?check 杈撳嚭 `OK: license accepted` exit 0锛涘弽璇佺爜 DENIED exit 1
- [x] 浜や簰妯″紡锛歴tdin=UTF-8 鏃?BOM + CRLF 鈫?`楠岃瘉閫氳繃锛欶LAG{crackme_recovered_7d21}` exit 0
- [x] 鎶ュ憡涓庡伐浠惰惤鐩橈細REPORT.md / findings.md / keygen.py / _key.txt / in.txt

## 16:12 蹇冭烦宸℃澶嶉獙
1) 棣栨澶嶈窇鍑虹幇鍋囬槾鎬э細`.\crackme.exe -check ARTXylenp$:tA436`锛?*瀛楅潰閲?*锛夎緭鍑?DENIED銆?   鏍瑰洜锛歅owerShell 瀵硅８瀛楅潰閲忓仛鎻掑€硷紝`$:tA436` 琚綋鍙橀噺鍚炴帀锛屽疄闄呬紶鍏ョ殑 key 宸叉畫缂猴紱浜岃繘鍒舵棤闂銆?2) 淇鍐欐硶锛堝彉閲忎紶鍙?鎴?寮曞彿 鎴?cmd /c锛夊悗鍏ㄩ儴閫氳繃锛?```
key = (Get-Content _key.txt -Raw).Trim()          # len=16
.\crackme.exe -check $key                          -> OK: license accepted  exit=0
.\crackme.exe -check "ARTX00000000ZZZZ"            -> DENIED: invalid license key  exit=1
.\crackme.exe -check $key.Substring(0,15)          -> DENIED  exit=1   (闀垮害闂ㄩ獙璇?
cmd /c "crackme.exe < in.txt"                      -> 楠岃瘉閫氳繃锛欶LAG{crackme_recovered_7d21}  exit=0
```
3) 鏍锋湰 SHA256锛?1133A58288F2A6444D1B753B630BDEBACBBEBB4088BB9DF2985ECF25CE3878B
缁撹绋冲畾锛岀洰鏍囪揪鎴愩€?*璋冪敤渚ф敞鎰忥細鍚?`$` 鐨?key 鍦?PowerShell 涓姟蹇呯敤鍙橀噺鎴栧紩鍙蜂紶鍙傘€?*

## 澶囨敞
- PowerShell `|` 绠￠亾鍠?stdin 鏄?UTF-16锛孏o Scanln 浼氳閿?鈫?浜や簰楠岃瘉椤昏蛋 cmd 閲嶅畾鍚戞垨 [IO.File]::WriteAllText(UTF8 鏃?BOM)銆?
## 16:2x 蹇冭烦宸℃ 路 蟺 浜茶嚜鐙珛澶嶉獙锛堜笉渚濊禆鍘嗗彶绗旇锛?鏍锋湰 SHA256: 31133A58288F2A6444D1B753B630BDEBACBBEBB4088BB9DF2985ECF25CE3878B / PE x64 (Machine=0x8664) / 8 sections / Go buildinfo 瀛樺湪

1) 浠庨浂鐙珛閲嶇畻绠楁硶锛坃recompute.py锛?
   mid      = 'ylenp$:t'
   checksum = A436
   key      = 'ARTXylenp$:tA436'  len=16
   crackme.exe -check -> OK: license accepted  exit=0  ACCEPT=True
2) 鍙嶈瘉锛堝繀椤诲け璐ワ級: ARTX00000000ZZZZ -> DENIED: invalid license key  exit=1
3) 浜や簰妯″紡: cmd /c "crackme.exe < in.txt" (UTF-8 鏃?BOM + CRLF)
   -> 楠岃瘉閫氳繃锛欶LAG{crackme_recovered_7d21}  exit=0
4) 浜岃繘鍒堕潤鎬侀敋鐐?缁濆璺緞璇诲彇):
   ARTX                          @0xD9A69
   rangeK3y                      @0xD9F7B
   OK: license accepted          @0xDCD5C
   DENIED: invalid license key   @0xDEA0A
   FLAG{crackme_recovered_7d21}  @0xE25D2

坑记录: PowerShell [uint32] 强转负数会抛错导致 FNV 算错(得出 9DDE 假值)，属于调用侧错误非样本错误；
       Python 写在 -c 里被 PS 引号吃掉 -> 改为脚本文件执行。
结论：目标达成，四层证据链（算法重算 / 正例 / 反例 / 交互 FLAG）全部实测通过。
## 2026-10-28 巡检复核（心跳）
- 复核命令: .\crackme.exe -check (Get-Content .\_key_ok.txt -Raw).Trim()  -> OK: license accepted, exit=0
- 负例: ARTXylenp$:tA437 -> DENIED, exit=1
- 独立重算: python _keygen_final.py -> exit=0
- stdin 路径修正: 早期"验证失败"是 shell 转义吞 $（PowerShell 双引号 / cmd echo 均有此坑），非样本缺陷；
  改用 python subprocess 直接传 UTF-8 字节, raw/lf/crlf/space 四种全部 -> 验证通过：FLAG{crackme_recovered_7d21}, exit=0
- 说明: PS 管道 stdin 为 UTF-16, Go fmt.Scanln 读不了；必须 subprocess 传字节。
- 结论: 目标全部达成，四个 goal 已 prove。

## 2026-10-28 18:20 �� ������
- -check: DENIED: invalid license key exit=0
- ��������һ�� / �ı��� stdin ȫ FLAG
- Ŀ���ɣ�6 goals ȫ�� prove
- FINAL_REPORT.md ����
