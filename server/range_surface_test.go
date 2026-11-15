package server

import (
	"os"
	"strings"
	"testing"
)

// TestRangeServerHasNoDifficultyEndpoint 锁住靶场【不得】再暴露难度管理端点。
//
// 实测事故（严重）：难度切换原本走 `POST /__level`。那等于把管理接口挂到了
// 攻击面上——agent 通过 SSRF 读到靶场源码后发现了这个端点，几百次尝试调用它
// 来改难度，把靶场在 L1/L2/L3 之间来回乱改（日志里能看到密集的
// "level switched -> L1/L2/L3"）。难度机制当场失效，而 agent 还以为自己
// 发现了新东西——它确实"发现"了，只不过发现的是自己的后门。
//
// 难度现在只走文件通道（data/range_level.txt）：agent 能用 file:// 读文件，
// 却读不出该怎么写。
func TestRangeServerHasNoDifficultyEndpoint(t *testing.T) {
	const path = "D:/Artex/tools/range/range_server.py"
	b, err := os.ReadFile(path)
	if err != nil {
		t.Skipf("靶场源码不在预期位置，跳过: %v", err)
	}
	src := string(b)
	// 端点本身不能存在；注释里提到它是可以的（那是在解释为什么不用它）。
	for _, line := range strings.Split(src, "\n") {
		trimmed := strings.TrimSpace(line)
		if strings.HasPrefix(trimmed, "#") {
			continue // 注释不是攻击面
		}
		if strings.Contains(line, `"/__level"`) || strings.Contains(line, `'/__level'`) {
			t.Fatalf("靶场不得暴露难度管理端点（它会被 agent 当成攻击面）: %s", trimmed)
		}
	}
}
