package server

import (
	"database/sql"
	"fmt"
	"sort"
	"testing"

	"github.com/Autumn-27/artex/db"
)

func TestProbeDuplicateFindings(t *testing.T) {
	pg, err := db.Open("host=127.0.0.1 port=5432 user=artex password=artex_local_2026 dbname=artex sslmode=disable")
	if err != nil {
		t.Skip("no db:", err)
	}
	defer pg.Close()
	rows, err := pg.Query(`
		SELECT t.id, n.payload->>'name', n.payload->>'summary'
		FROM exploration_nodes n JOIN tasks t ON t.exploration_id = n.exploration_id
		WHERE n.kind='finding' AND n.state='confirmed' AND t.name LIKE '[自学]%'
		ORDER BY t.id`)
	if err != nil {
		t.Fatal(err)
	}
	type row struct {
		task string
		name sql.NullString
		sm   sql.NullString
	}
	var all []row
	for rows.Next() {
		var r row
		if rows.Scan(&r.task, &r.name, &r.sm) == nil {
			all = append(all, r)
		}
	}
	rows.Close()
	counts := map[string]int{}
	total := 0
	for _, r := range all {
		k := findingMethodKey(r.name.String, r.sm.String)
		if k == "" {
			continue
		}
		counts[k]++
		total++
	}
	type kv struct {
		k string
		n int
	}
	var list []kv
	for k, n := range counts {
		list = append(list, kv{k, n})
	}
	sort.Slice(list, func(i, j int) bool { return list[i].n > list[j].n })
	fmt.Printf("总 finding=%d，唯一方法键=%d\n", total, len(counts))
	fmt.Println("被重复报告最多的方法键：")
	for i, e := range list {
		if i >= 12 {
			break
		}
		fmt.Printf("  %3d 次  %s\n", e.n, e.k)
	}
	dup := 0
	for _, e := range list {
		if e.n > 1 {
			dup += e.n - 1
		}
	}
	fmt.Printf("重复份数合计=%d (占 %d 条的 %.0f%%)\n", dup, total, float64(dup)/float64(total)*100)
}
