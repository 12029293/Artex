package server

// autolearn_live_test.go —— 端到端验证（需要真库 + 一个正在运行的 ARTEX 实例）。
//
// 目的：证明「打开开关 → 空闲时自动开课 → 任务带 [自学] 前缀」这条链路真的通，
// 而不只是排课函数在单元测试里能跑。
//
// 关键前提：autoLearnLoop 由 Server.New 启动，**测试进程里没有 Server**。所以这个
// 测试自己不会开课——它只能观察一个【外部正在运行】的实例。之前的版本没意识到这点，
// 在全量跑时要么因为外面正好有服务而偶然通过，要么等满 120s 失败，两种结果都不可信。
//
// 跑法（必须先在另一个终端把服务跑起来）：
//   ARTEX_LIVE=1 ARTEX_PG_DSN="host=..." go test ./server/ -run TestAutoLearnLiveSpawn -v
//
// 没设 ARTEX_LIVE 时跳过，这样常规回归不会被它拖 150 秒。

import (
	"context"
	"database/sql"
	"net/http"
	"os"
	"testing"
	"time"

	_ "github.com/jackc/pgx/v5/stdlib"
)

// liveServiceUp 探测外部实例是否真的在监听（默认 127.0.0.1:8803，可用
// ARTEX_LIVE_ADDR 覆盖）。/api/health 不需要鉴权。
func liveServiceUp(t *testing.T, addr string) bool {
	t.Helper()
	ctx, cancel := context.WithTimeout(context.Background(), 3*time.Second)
	defer cancel()
	req, err := http.NewRequestWithContext(ctx, http.MethodGet, "http://"+addr+"/api/health", nil)
	if err != nil {
		return false
	}
	resp, err := http.DefaultClient.Do(req)
	if err != nil {
		return false
	}
	defer resp.Body.Close()
	return resp.StatusCode == http.StatusOK
}

func TestAutoLearnLiveSpawn(t *testing.T) {
	if testing.Short() {
		t.Skip("skip live spawn in -short mode")
	}
	if os.Getenv("ARTEX_LIVE") == "" {
		t.Skip("needs ARTEX_LIVE=1 (and a running ARTEX instance)")
	}
	dsn := os.Getenv("ARTEX_PG_DSN")
	if dsn == "" {
		t.Skip("needs ARTEX_PG_DSN")
	}
	addr := os.Getenv("ARTEX_LIVE_ADDR")
	if addr == "" {
		addr = "127.0.0.1:8803"
	}
	if !liveServiceUp(t, addr) {
		t.Skipf("没有正在运行的 ARTEX 实例（%s 的 /api/health 不可达）；"+
			"这个测试只观察外部实例，不会自己起 loop", addr)
	}

	conn, err := sql.Open("pgx", dsn)
	if err != nil {
		t.Skipf("open db: %v", err)
	}
	defer conn.Close()
	if err := conn.Ping(); err != nil {
		t.Skipf("ping: %v", err)
	}

	count := func() int {
		var n int
		// 自学任务的名字由 startLesson 固定为 "[自学] <能力>"。
		if err := conn.QueryRow(
			`SELECT count(*) FROM tasks WHERE deleted_at IS NULL AND name LIKE '[自学] %'`,
		).Scan(&n); err != nil {
			t.Fatalf("count: %v", err)
		}
		return n
	}
	setSetting := func(k, v string) {
		if _, err := conn.Exec(`INSERT INTO settings(key,value) VALUES ($1,$2)
ON CONFLICT (key) DO UPDATE SET value=EXCLUDED.value, updated_at=now()`, k, v); err != nil {
			t.Fatalf("set %s: %v", k, err)
		}
	}

	// 记录原值，跑完还原——测试不该改动运维状态。
	// 注意：原值可能根本不存在（Scan 失败留空串）。把空串写回去等于把运维刚开的
	// 开关清掉（实测发生过：跑完测试 autolearn_enabled 变成 false）。所以只在
	// 读到了真实原值时才还原。
	readOrig := func(key string) (string, bool) {
		var v string
		if err := conn.QueryRow(`SELECT value FROM settings WHERE key=$1`, key).Scan(&v); err != nil {
			return "", false
		}
		return v, true
	}
	origOn, hasOn := readOrig(settingAutoLearnOn)
	origInterval, hasInterval := readOrig(settingAutoLearnInterval)
	origMax, hasMax := readOrig(settingAutoLearnMaxTasks)
	defer func() {
		if hasOn {
			setSetting(settingAutoLearnOn, origOn)
		}
		if hasInterval {
			setSetting(settingAutoLearnInterval, origInterval)
		}
		if hasMax {
			setSetting(settingAutoLearnMaxTasks, origMax)
		}
	}()

	before := count()
	setSetting(settingAutoLearnOn, "true")
	setSetting(settingAutoLearnInterval, "30")
	setSetting(settingAutoLearnMaxTasks, "2")

	// loop 的 tick 是 15s，加上开课本身要调 LLM 规划，给 150s 足够。
	deadline := time.Now().Add(150 * time.Second)
	for time.Now().Before(deadline) {
		if n := count(); n > before {
			var name string
			_ = conn.QueryRow(`SELECT name FROM tasks WHERE deleted_at IS NULL AND name LIKE '[自学] %'
ORDER BY id DESC LIMIT 1`).Scan(&name)
			t.Logf("自动开课成功：自学任务数 %d → %d，最新一课 %q", before, n, name)
			return
		}
		time.Sleep(5 * time.Second)
	}
	t.Fatalf("150 秒内未自动开课（自学任务数仍为 %d）——检查是否有非自学任务占着算力、"+
		"熔断是否打开、或 lesson 全部处于冷却期", before)
}
