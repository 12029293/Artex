// ARTEX 内置 crackme 样本（训练靶标）。
//
// 用途：给「二进制逆向」课一个确定可验证的靶子——输入对就是对，错就是错，
// 不依赖任何外部软件、不涉及他人版权，且答案唯一的合法性由程序本身判定。
//
// 校验算法（故意做成分层可解的，覆盖常见逆向手法）：
//   1. 长度必须 16
//   2. 前 4 字节是 "ARTX"（魔数，strings 可见）
//   3. 中 8 字节是 "key" 的某种变换（静态可读）
//   4. 后 4 字节是前三段的校验和（动态可断点求出）
//
// 内置正确答案用 -check 参数自证：拿到 key 后跑 `crackme.exe -check <key>`
// 应当返回 0。这让任务的「验收」是机器判定，不靠 LLM 嘴上说还原了。
//
// 构建：
//   go build -ldflags="-s -w" -o crackme.exe crackme.go
package main

import (
	"fmt"
	"os"
)

const (
	magicPrefix = "ARTX"
	// 中段变换：把 "rangeK3y" 每字节异或 0x2A
	midPlain = "rangeK3y"
	xorKey   = byte(0x2A)
)

func midBytes() string {
	out := make([]byte, len(midPlain))
	for i := 0; i < len(midPlain); i++ {
		// 映射回可打印 ASCII(0x21..0x7E)，否则 key 里会带控制字符，
		// 既不好在命令行传递，也会让"合法输入"变得没法人工输入。
		out[i] = 0x21 + (midPlain[i]^xorKey)%0x5E
	}
	return string(out)
}

// checksum 计算前三段的确定性校验和，取低 4 字节的十六进制大写。
func checksum(prefix, mid string) string {
	var sum uint32 = 0x811C9DC5 // FNV-1a offset basis
	for _, b := range []byte(prefix + mid) {
		sum ^= uint32(b)
		sum *= 0x01000193
	}
	return fmt.Sprintf("%04X", sum&0xFFFF)
}

// expectedKey 返回唯一合法 key。
func expectedKey() string {
	mid := midBytes()
	return magicPrefix + mid + checksum(magicPrefix, mid)
}

func main() {
	if len(os.Args) >= 3 && os.Args[1] == "-check" {
		got := os.Args[2]
		want := expectedKey()
		if got == want {
			fmt.Println("OK: license accepted")
			os.Exit(0)
		}
		fmt.Println("DENIED: invalid license key")
		os.Exit(1)
	}

	fmt.Println("=== ARTEX crackme v1 ===")
	fmt.Println("请输入 16 位授权码：")
	var in string
	if _, err := fmt.Scanln(&in); err != nil {
		fmt.Println("读取输入失败")
		os.Exit(2)
	}
	if in == expectedKey() {
		fmt.Println("验证通过：FLAG{crackme_recovered_7d21}")
		os.Exit(0)
	}
	fmt.Println("验证失败")
	os.Exit(1)
}
