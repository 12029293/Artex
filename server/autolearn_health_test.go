package server

import (
	"strings"
	"testing"
	"time"
)

// TestHealthProblemsIgnoresDisabled 锁住一条基本原则：用户主动关掉自主学习
// 不是故障。自检一旦把「已关闭」报成异常，运维就会被假警报训练成忽略它。
func TestHealthProblemsIgnoresDisabled(t *testing.T) {
	h := autoLearnHealth{
		Enabled:       false,
		BreakerOpen:   "whatever",
		MinutesSilent: 9999,
		LLMCalls:      100,
		LLMFailed:     100,
	}
	if p := h.Problems(); len(p) != 0 {
		t.Fatalf("关闭状态下不该报问题，得到 %v", p)
	}
}

// TestHealthDetectsBreakerOpen 锁住最贵的那次故障：熔断器打开后无人知晓。
// 实测它让自主学习停了 138 分钟，而健康检查一路绿灯。
func TestHealthDetectsBreakerOpen(t *testing.T) {
	h := autoLearnHealth{
		Enabled:     true,
		BreakerOpen: "课程表里没有可执行的课",
	}
	p := h.Problems()
	if len(p) == 0 {
		t.Fatal("熔断器打开必须报问题")
	}
	if !strings.Contains(strings.Join(p, "；"), "熔断") {
		t.Fatalf("问题描述里应说明熔断，得到 %v", p)
	}
}

// TestHealthStallNeedsBothNoSpawnAndNoActive 锁住停摆判据的精确性。
//
// 只看「窗口内没开课」会把「4 门课正跑得欢、被上限挡住排课」误判成停摆——
// 那种状态下本来就该暂停排课，属于正常。必须同时满足「没开课」和「没在跑」。
func TestHealthStallNeedsBothNoSpawnAndNoActive(t *testing.T) {
	cases := []struct {
		name          string
		spawned       int
		active        int
		minutesSilent int
		wantProblem   bool
	}{
		{"没开课也没在跑且超阈值 → 停摆", 0, 0, 60, true},
		{"没开课但仍在跑 → 正常（被上限挡住）", 0, 4, 60, false},
		{"窗口内开过课 → 正常", 3, 0, 60, false},
		{"静默未达阈值 → 还不到报警的时候", 0, 0, 10, false},
	}
	for _, c := range cases {
		t.Run(c.name, func(t *testing.T) {
			h := autoLearnHealth{
				Enabled:         true,
				SpawnedRecently: c.spawned,
				Active:          c.active,
				MinutesSilent:   c.minutesSilent,
			}
			got := len(h.Problems()) > 0
			if got != c.wantProblem {
				t.Fatalf("spawned=%d active=%d silent=%d → 报问题=%v，期望 %v",
					c.spawned, c.active, c.minutesSilent, got, c.wantProblem)
			}
		})
	}
}

// TestHealthDetectsDeadLLM 锁住端点和密钥失效这条：窗口内调用全部失败时，
// 继续排课只是在烧时间，必须报警。
func TestHealthDetectsDeadLLM(t *testing.T) {
	h := autoLearnHealth{
		Enabled:   true,
		LLMCalls:  20,
		LLMFailed: 20,
		SpawnedRecently: 5, // 有在开课，说明不是排课问题，是 LLM 问题
	}
	p := h.Problems()
	if len(p) == 0 {
		t.Fatal("LLM 全灭必须报问题")
	}
	if !strings.Contains(strings.Join(p, "；"), "LLM") {
		t.Fatalf("问题描述应指向 LLM，得到 %v", p)
	}
}

// TestHealthIgnoresSmallLLMSample 锁住采样门槛：1-2 次失败可能是抖动，
// 不该惊动运维。门槛定在 5 次。
func TestHealthIgnoresSmallLLMSample(t *testing.T) {
	h := autoLearnHealth{
		Enabled:         true,
		LLMCalls:        2,
		LLMFailed:       2,
		SpawnedRecently: 3,
	}
	if p := h.Problems(); len(p) != 0 {
		t.Fatalf("样本太小不该报警，得到 %v", p)
	}
}

// TestHealthStringContainsKeyNumbers 锁住心跳的可读性：
// 一行就得能回答「在跑几个、窗口内开了几门、熔断没熔断、多久没动静」。
func TestHealthStringContainsKeyNumbers(t *testing.T) {
	h := autoLearnHealth{
		Enabled:         true,
		Active:          3,
		Load:            5,
		SpawnedRecently: 2,
		FinishedRecently: 4,
		LLMCalls:        30,
		LLMFailed:       1,
		MinutesSilent:   7,
	}
	s := h.String()
	for _, want := range []string{"健康", "自学3", "总5", "开课2", "结课4", "30 调用", "7 分钟前"} {
		if !strings.Contains(s, want) {
			t.Fatalf("心跳缺少 %q：%s", want, s)
		}
	}
	if !strings.HasPrefix(s, "[heartbeat]") {
		t.Fatalf("心跳应带统一前缀便于 grep：%s", s)
	}
}

// TestStallThresholdAboveMaxCooldown 锁住一个容易搞错的量纲关系：
// 停摆阈值必须明显大于最长冷却，否则「正常节流」会被持续性误报成停摆。
func TestStallThresholdAboveMaxCooldown(t *testing.T) {
	maxCooldown := 10 * time.Minute // 见 runAutoLearnTick 里的 cooldown 下限
	if autolearnStallThreshold <= maxCooldown*2 {
		t.Fatalf("停摆阈值 %v 太接近冷却上限 %v，正常节流会被误报",
			autolearnStallThreshold, maxCooldown)
	}
	if autolearnHeartbeatWindow > autolearnStallThreshold {
		t.Fatalf("统计窗口 %v 大于停摆阈值 %v，判据会自相矛盾",
			autolearnHeartbeatWindow, autolearnStallThreshold)
	}
}

// TestRecoverClearsBroken 锁住自愈动作本身：熔断打开时必须被清掉，
// 否则下一次 tick 还是原地不动。
func TestRecoverClearsBroken(t *testing.T) {
	s := &Server{}
	al := s.autoLearn()
	al.mu.Lock()
	al.broken = "课程表里没有可执行的课"
	al.brokenAt = time.Now().Add(-20 * time.Minute)
	al.failures = 3
	al.mu.Unlock()

	h := autoLearnHealth{Enabled: true, BreakerOpen: "课程表里没有可执行的课"}
	s.autoLearnRecover(h, time.Now())

	al.mu.Lock()
	defer al.mu.Unlock()
	if al.broken != "" {
		t.Fatalf("熔断应被清掉，仍是 %q", al.broken)
	}
	if al.failures != 0 {
		t.Fatalf("失败计数应归零，仍是 %d", al.failures)
	}
}

// TestRecoverDoesNothingWhenDisabled 锁住边界：开关关着时自愈不得动手。
// 用户明确关掉的功能，不该被后台悄悄拉起来。
func TestRecoverDoesNothingWhenDisabled(t *testing.T) {
	s := &Server{}
	al := s.autoLearn()
	al.mu.Lock()
	al.broken = "x"
	al.failures = 3
	al.mu.Unlock()

	h := autoLearnHealth{Enabled: false, BreakerOpen: "x"}
	s.autoLearnRecover(h, time.Now())

	al.mu.Lock()
	defer al.mu.Unlock()
	if al.broken != "x" {
		t.Fatal("关闭状态下自愈不该改动熔断器")
	}
	if al.failures != 3 {
		t.Fatalf("关闭状态下失败计数也不该动，得到 %d", al.failures)
	}
}
