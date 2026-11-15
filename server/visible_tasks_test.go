package server

import (
	"os"
	"testing"

	"github.com/Autumn-27/artex/db"
)

// TestVisibleTaskIDsExcludesDeleted 锁住「列表不能显示已删除任务」。
//
// 真实 bug（实测踩过）：任务列表 `s.m.List()` 读的是**内存** map，而内存里的
// 任务只在进程启动时从 PG 加载一次，此后不会因为库里 deleted_at 变化而收缩。
// 于是归档/删除一个任务后，界面照旧显示它，直到进程重启。
//
// 实测现象：归档 261 个已结束的自学任务，库里 deleted_at 已置位，但界面上
// 仍然原样显示。当时正有任务在跑，重启会打断它，所以不能靠重启解决。
//
// 修法：listTasks 输出时与 VisibleTaskIDs() 取交集。本测试锁住那个集合的语义。
func TestVisibleTaskIDsExcludesDeleted(t *testing.T) {
	if os.Getenv("ARTEX_VERIFY") != "1" {
		t.Skip("需要真库，设 ARTEX_VERIFY=1 运行")
	}
	pg, err := db.Open("host=127.0.0.1 port=5432 user=artex password=artex_local_2026 dbname=artex sslmode=disable")
	if err != nil {
		t.Skip("no db:", err)
	}
	defer pg.Close()

	visible, err := pg.VisibleTaskIDs()
	if err != nil {
		t.Fatalf("VisibleTaskIDs: %v", err)
	}
	if len(visible) == 0 {
		t.Fatal("可见任务集合为空——查询或过滤条件有问题")
	}

	// 库里所有 deleted_at 非空的任务，都不该出现在集合里。
	rows, err := pg.Query(`SELECT id FROM tasks WHERE deleted_at IS NOT NULL`)
	if err != nil {
		t.Fatalf("query deleted: %v", err)
	}
	defer rows.Close()
	deleted := 0
	for rows.Next() {
		var id int64
		if rows.Scan(&id) == nil {
			deleted++
			if visible[itoa(int(id))] {
				t.Fatalf("任务 %d 的 deleted_at 非空，却出现在可见集合里", id)
			}
		}
	}
	if deleted == 0 {
		t.Skip("库里没有被删除的任务，无法验证排除逻辑")
	}
	t.Logf("可见 %d 个，已排除 %d 个已删除任务", len(visible), deleted)
}
