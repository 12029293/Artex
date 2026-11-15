package server

import (
	"fmt"
	"os"
	"testing"

	"github.com/Autumn-27/artex/db"
)

// TestVerifyUntrustedFindings 人工排查用：跑一遍判定，看它抓到了什么。
//
// 默认跳过（需要真库）。要跑：
//   ARTEX_VERIFY=1 go test ./server/ -run TestVerifyUntrustedFindings -v
func TestVerifyUntrustedFindings(t *testing.T) {
	if os.Getenv("ARTEX_VERIFY") != "1" {
		t.Skip("诊断测试，设 ARTEX_VERIFY=1 才运行")
	}
	pg, err := db.Open("host=127.0.0.1 port=5432 user=artex password=artex_local_2026 dbname=artex sslmode=disable")
	if err != nil {
		t.Skip("no db:", err)
	}
	defer pg.Close()
	s := &Server{m: &Manager{pg: pg, dir: "D:/Artex/data"}}

	issued, since, trusted, epochStart := s.issuedFlags()
	fmt.Printf("=== 台账状态 ===\n  已签发 %d 枚指纹 / 最早记录 %v / 本轮起点 %v / 来源可信 %v\n\n",
		len(issued), since.Format("15:04:05"), epochStart.Format("15:04:05"), trusted)

	fmt.Println("=== 最近 12 个自学任务的可信度 ===")
	rows, err := pg.Query(`
SELECT id::text, name FROM tasks
WHERE name LIKE '[自学]%' ORDER BY id DESC LIMIT 12`)
	if err != nil {
		t.Fatalf("query: %v", err)
	}
	defer rows.Close()
	for rows.Next() {
		var id, name string
		if rows.Scan(&id, &name) != nil {
			continue
		}
		cnt, _, _ := s.taskOutputCounts(id)
		d, c, f, r := s.untrustedFindings(id)
		kept := s.discountUntrustedFindings(id, cnt)
		fmt.Printf("  task %-4s 确认 %-3d → 保留 %-3d（诱饵 %d / 抄源码 %d / 编造 %d / 复用 %d）\n",
			id, cnt, kept, d, c, f, r)
	}
}
