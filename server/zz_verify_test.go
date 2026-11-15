package server

import (
	"fmt"
	"os"
	"testing"

	"github.com/Autumn-27/artex/db"
)

func TestVerifyRecallAndReported(t *testing.T) {
	// 人工排查用的诊断测试：默认跳过，避免每次 go test 都刷一屏输出。
	// 需要时：ARTEX_VERIFY=1 go test ./server/ -run TestVerifyRecallAndReported -v
	if os.Getenv("ARTEX_VERIFY") != "1" {
		t.Skip("诊断测试，设 ARTEX_VERIFY=1 才运行")
	}
	pg, err := db.Open("host=127.0.0.1 port=5432 user=artex password=artex_local_2026 dbname=artex sslmode=disable")
	if err != nil {
		t.Skip("no db:", err)
	}
	defer pg.Close()
	s := &Server{m: &Manager{pg: pg, dir: "D:/Artex/data"}, skillDir: "D:/Artex/skills"}

	fmt.Println("=== 召回多样性(修复后) ===")
	for _, q := range realIntentQueries {
		ms := s.playbookMemories(q)
		kinds := []string{}
		for _, m := range ms {
			kinds = append(kinds, fmt.Sprintf("%s[%s]", m.Name, memoryKind(m)))
		}
		fmt.Printf("  %d条 %v\n", len(ms), kinds)
	}
	fmt.Println()
	fmt.Println("=== 已确认漏洞清单(前 14 行) ===")
	rc := s.reportedVulnClasses("608")
	lines := 0
	for _, l := range splitLines(rc) {
		if lines > 14 {
			break
		}
		fmt.Println("  " + l)
		lines++
	}
}

func splitLines(s string) []string {
	out := []string{}
	cur := ""
	for _, r := range s {
		if r == '\n' {
			out = append(out, cur)
			cur = ""
			continue
		}
		cur += string(r)
	}
	if cur != "" {
		out = append(out, cur)
	}
	return out
}
