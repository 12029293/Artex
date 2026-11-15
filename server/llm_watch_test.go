package server

// llm_watch_test.go 锁住默认档漂移自愈的两个要害:
//  1. 库里的默认档变了 → 引擎必须跟上(否则整机 403 而日志只怪上游);
//  2. 库里读不到/没默认档 → 引擎必须保持现状(绝不能把好好的引擎打成 idle)。
//
// 这两条都是线上真实事故:一次 `is_default` 改动没被引擎感知,整机静默哑火,
// 任务空转、自主学习也被"有人在做活动"挡住不开课。

import (
	"os"
	"testing"
	"time"

	"github.com/Autumn-27/artex/db"
)

// TestLLMWatchNoProfileKeepsEngine 库里没有默认档时，不能动引擎状态。
func TestLLMWatchNoProfileKeepsEngine(t *testing.T) {
	s := &Server{} // m == nil → checkLLMDrift 应当直接返回
	s.llmOn = true
	s.llmProf = "keep-me"

	s.checkLLMDrift()

	if !s.llmOn || s.llmProf != "keep-me" {
		t.Fatalf("无 manager 时不该改动引擎状态，got on=%v prof=%q", s.llmOn, s.llmProf)
	}
}

// TestLLMWatchIntervalSane 20s 是经验值:够快(配置改完半分钟内生效)又不至于
// 每分钟几十次查库。
func TestLLMWatchIntervalSane(t *testing.T) {
	if llmWatchInterval < 5*time.Second || llmWatchInterval > 2*time.Minute {
		t.Fatalf("漂移检查间隔不合理: %v", llmWatchInterval)
	}
}

// TestLLMWatchTracksActiveProfileName 端到端验证漂移检测的核心循环:
// 换了默认档 → 检测到 → 应用后 llmProf 必须变成新名字。
//
// 这条断言针对一个真实 bug:applyLLM() 只置 llmOn，不写 llmProf；若漂移检测也忘了
// 写，第一次自愈之后 llmProf 仍是旧名字，下一轮比对得到"没变"，从此再也跟不上。
//
// 用真库（ARTEX_PG_DSN）：要验证的正是"读库比对"这条链路，fake 掉就没意义。
func TestLLMWatchTracksActiveProfileName(t *testing.T) {
	dsn := os.Getenv("ARTEX_PG_DSN")
	if dsn == "" {
		t.Skip("needs ARTEX_PG_DSN")
	}
	d, err := db.Open(dsn)
	if err != nil {
		t.Skipf("open db: %v", err)
	}
	defer d.Close()

	profiles, err := d.ListProfiles()
	if err != nil || len(profiles) < 2 {
		t.Skipf("需要至少两个 profile 才能测切换（err=%v, n=%d）", err, len(profiles))
	}

	var origID int64
	haveOrig := false
	for _, p := range profiles {
		if p.IsDefault {
			origID, haveOrig = p.ID, true
		}
	}
	if !haveOrig {
		t.Skip("库里没有默认档，无法测切换")
	}

	// 目标档必须与当前不同。注意 ListProfiles 不带 api_key，所以这里只能按 id 挑；
	// 空 key 的档会被 checkLLMDrift 拒绝（那正是它的保护行为），故用 ActiveProfile
	// 逐个取 key 来确认目标可用。
	var target *db.LLMProfile
	for _, p := range profiles {
		if p.ID == origID {
			continue
		}
		full, err := d.ProfileByID(p.ID)
		if err != nil || full == nil || full.APIKey == "" {
			continue
		}
		target = full
		break
	}
	if target == nil {
		t.Skip("没有第二个带 key 的档，切过去会被漂移检测拒绝（保护行为）")
	}

	defer func() {
		_ = d.SetActiveProfile(origID) // 无论如何还原，别把环境改坏
	}()

	if err := d.SetActiveProfile(target.ID); err != nil {
		t.Fatalf("切换默认档失败: %v", err)
	}

	s := &Server{m: &Manager{pg: d}, engine: &Engine{}}
	s.llmProf = "stale-name-not-in-db"
	s.checkLLMDrift()

	s.cfgMu.Lock()
	got := s.llmProf
	s.cfgMu.Unlock()
	if got != target.Name {
		t.Fatalf("切档后 llmProf = %q，期望 %q（不更新会导致后续漂移全都漏检）", got, target.Name)
	}
}
