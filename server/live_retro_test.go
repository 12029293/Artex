package server

// live_retro_test.go 锁住在线止损的两个要害:
//  1. 只有「连续零写回」才触发,偶发一次空手不打扰 agent(误报会让 planner 学坏);
//  2. 触发后有冷却与上限,不会把整条 prompt 灌满重复建议(建议疲劳=等于没有建议)。

import (
	"strings"
	"testing"

	"github.com/Autumn-27/artex/agent"
)

func none() agent.WriteCounts { return agent.WriteCounts{} }
func some() agent.WriteCounts { return agent.WriteCounts{Facts: 2} }

func TestLiveRetroNeedsConsecutiveEmptyIntents(t *testing.T) {
	r := newLiveRetro()
	// 空、有产出、空、空 → 永远不连续 3 次，不该有任何建议。
	for _, w := range []agent.WriteCounts{none(), some(), none(), none()} {
		if adv := r.observe("1", w, "done", "侦察 A"); adv != "" {
			t.Fatalf("间歇性空转不该触发建议:\n%s", adv)
		}
	}
}

func TestLiveRetroFiresOnStall(t *testing.T) {
	r := newLiveRetro()
	var adv string
	for i := 0; i < stallThreshold; i++ {
		adv = r.observe("1", none(), "exhausted", "继续枚举 /api 接口")
	}
	if adv == "" {
		t.Fatalf("连续 %d 次零写回必须给出建议", stallThreshold)
	}
	for _, want := range []string{"进展停滞", "insert_assets", "record_fact"} {
		if !strings.Contains(adv, want) {
			t.Fatalf("建议缺少关键内容 %q:\n%s", want, adv)
		}
	}
	// 两条以上 exhausted 时，要给出「意图太大，拆小」的对策。
	if !strings.Contains(adv, "颗粒太大") {
		t.Fatalf("多条 exhausted 应建议拆小意图:\n%s", adv)
	}
}

func TestLiveRetroCooldownAndCap(t *testing.T) {
	r := newLiveRetro()
	for i := 0; i < stallThreshold; i++ {
		r.observe("1", none(), "done", "x")
	}
	// 建议刚发出，接下来的几次都不该再发。
	for i := 0; i < stallAdvisoryCooldown-1; i++ {
		if adv := r.observe("1", none(), "done", "x"); adv != "" {
			t.Fatalf("冷却期内不应重复建议(第 %d 次)", i+1)
		}
	}
	// 冷却结束后可以再发一次。
	if adv := r.observe("1", none(), "done", "x"); adv == "" {
		t.Fatal("冷却结束后应允许再次建议")
	}
	// 达到总上限后彻底安静。
	sent := 2
	for i := 0; i < 40; i++ {
		if r.observe("1", none(), "done", "x") != "" {
			sent++
		}
	}
	if sent > maxStallAdvisories {
		t.Fatalf("建议条数超过上限: %d > %d", sent, maxStallAdvisories)
	}
}

func TestLiveRetroProgressResets(t *testing.T) {
	r := newLiveRetro()
	r.observe("1", none(), "done", "a")
	r.observe("1", none(), "done", "b")
	r.observe("1", some(), "done", "c") // 有进展 → 清零
	for i := 0; i < stallThreshold-1; i++ {
		if adv := r.observe("1", none(), "done", "d"); adv != "" {
			t.Fatalf("有产出后计数应清零，不该那么快触发:\n%s", adv)
		}
	}
}

func TestLiveRetroTasksAreIsolated(t *testing.T) {
	r := newLiveRetro()
	for i := 0; i < stallThreshold; i++ {
		r.observe("1", none(), "done", "x")
	}
	// 另一个任务刚开局，不该被别的任务的停滞连累。
	if adv := r.observe("2", none(), "done", "y"); adv != "" {
		t.Fatalf("任务间计数串了:\n%s", adv)
	}
}

func TestLiveRetroForget(t *testing.T) {
	r := newLiveRetro()
	for i := 0; i < stallThreshold-1; i++ {
		r.observe("1", none(), "done", "x")
	}
	r.forget("1")
	for i := 0; i < stallThreshold-1; i++ {
		if adv := r.observe("1", none(), "done", "x"); adv != "" {
			t.Fatalf("forget 后计数应重置:\n%s", adv)
		}
	}
}
