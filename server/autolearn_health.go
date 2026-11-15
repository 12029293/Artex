package server

// 自主学习健康自检（watchdog）。
//
// 为什么需要它：自主学习是「无人值守长跑」型功能，它的失败模式全都是沉默的。
// 实测踩过的两次停摆——
//  1. 熔断器把「全课程冷却」误判为故障，打开后再无自动出口，跑了 138 分钟零开课；
//  2. 一个 status=created 的僵尸任务被当成「用户在跑」，每个 tick 都在让路。
// 两次都满足「服务健康检查通过、日志不报错、界面一切正常」，只有翻日志才能发现。
//
// 这个模块的作用是把「沉默」变成「一行可读的心跳」，并在确认异常时尝试自愈。
// 设计原则：
//   - 只读不动：默认只观测，不干预。自愈动作必须窄、可逆、可解释。
//   - 心跳必须诚实：健康就报健康，不为了好看掩盖异常。
//   - 不制造噪声：每 30 分钟一条，异常才升级。

import (
	"fmt"
	"log"
	"net/http"
	"strings"
	"time"
)

const (
	// autolearnHeartbeatEvery 是心跳周期。够短能及时发现问题，够长不会淹掉日志。
	autolearnHeartbeatEvery = 30 * time.Minute
	// autolearnStallThreshold 是「多久没开新课就算停摆」的判据。
	// 必须明显大于最长冷却（10 分钟）与最长排课间隔，否则会把正常节流误报成故障。
	autolearnStallThreshold = 45 * time.Minute
	// autolearnHeartbeatWindow 是统计 LLM 成功率的时间窗。
	autolearnHeartbeatWindow = 30 * time.Minute
)

// autoLearnHealth 是一次心跳的观测结果。
type autoLearnHealth struct {
	At time.Time
	// Enabled 是开关状态；false 时其余指标无意义。
	Enabled bool
	// Active 是当前在跑的自学任务数。
	Active int
	// Load 是当前在跑的全部任务数（含人工）。
	Load int
	// SpawnedRecently 是窗口内新开的课数。
	SpawnedRecently int
	// FinishedRecently 是窗口内结课的课数。
	FinishedRecently int
	// LLMCalls / LLMFailed 是窗口内的调用次数与失败次数。
	LLMCalls  int
	LLMFailed int
	// BreakerOpen 非空表示熔断器打开，值是打开原因。
	BreakerOpen string
	// IdleReason 是最近一次「本轮没开课」的原因（可能为空）。
	IdleReason string
	// MinutesSilent 是距上次开课的分钟数；从未开过为 -1。
	MinutesSilent int
	// StateProblems 在心跳打印前由调用方填入，供 String() 判定健康与否。
	StateProblems []string
}

// Problems 返回人类可读的问题清单。空表示健康。
func (h autoLearnHealth) Problems() []string {
	if !h.Enabled {
		return nil // 用户主动关掉不是问题
	}
	var out []string
	if h.BreakerOpen != "" {
		out = append(out, "熔断器打开："+h.BreakerOpen)
	}
	// 停摆判据：窗口内一门课都没开，且当前也没有课在跑。
	//
	// 两个条件必须同时成立。只看「没开课」会把「4 门课正跑得欢、排队被上限挡住」
	// 误判成停摆——那种情况下 mine 已满，本来就该暂停排课。
	if h.SpawnedRecently == 0 && h.Active == 0 && h.MinutesSilent >= int(autolearnStallThreshold.Minutes()) {
		out = append(out, fmt.Sprintf("已 %d 分钟没有任何自学任务启动且当前无任务在跑", h.MinutesSilent))
	}
	// LLM 全灭：窗口内所有调用都失败，说明端点或密钥坏了，跑也白跑。
	if h.LLMCalls >= 5 && h.LLMFailed == h.LLMCalls {
		out = append(out, fmt.Sprintf("窗口内 %d 次 LLM 调用全部失败，端点或密钥可能失效", h.LLMCalls))
	}
	return out
}

// String 渲染成一行心跳。健康时也给出关键数字，方便肉眼扫一眼。
func (h autoLearnHealth) String() string {
	state := "健康"
	if len(h.StateProblems) > 0 {
		state = "异常"
	}
	llm := "无调用"
	if h.LLMCalls > 0 {
		llm = fmt.Sprintf("%d 调用/失败 %d", h.LLMCalls, h.LLMFailed)
	}
	silent := "从未"
	if h.MinutesSilent >= 0 {
		silent = fmt.Sprintf("%d 分钟前", h.MinutesSilent)
	}
	breaker := "关"
	if h.BreakerOpen != "" {
		breaker = "开"
	}
	return fmt.Sprintf("[heartbeat] 自主学习 %s | 状态=%s | 在跑 自学%d/总%d | 窗口内 开课%d 结课%d | LLM %s | 熔断 %s | 上次开课 %s",
		state, h.stateWord(), h.Active, h.Load, h.SpawnedRecently, h.FinishedRecently, llm, breaker, silent)
}

func (h autoLearnHealth) stateWord() string {
	if !h.Enabled {
		return "已关闭"
	}
	return "开启"
}// collectAutoLearnHealth 采集一次健康快照。全部走现成的读取路径，不新增依赖。
func (s *Server) collectAutoLearnHealth(now time.Time) autoLearnHealth {
	h := autoLearnHealth{At: now, Enabled: s.autoLearnEnabled(), MinutesSilent: -1}
	if s.m == nil || s.m.pg == nil {
		return h
	}

	// 熔断器与上次开课时间（内存态）
	al := s.autoLearn()
	al.mu.Lock()
	h.BreakerOpen = al.broken
	lastSpawn := al.lastSpawn
	idle := s.lastAutoLearnIdleReason()
	al.mu.Unlock()
	h.IdleReason = idle
	if !lastSpawn.IsZero() {
		h.MinutesSilent = int(now.Sub(lastSpawn).Minutes())
	}

	// 任务负载：在跑的、自学占几个名额
	if s.m != nil {
		for _, t := range s.m.List() {
			st := t.lifecycleSnapshot()
			if isTerminalStatus(st.Status) {
				continue
			}
			h.Load++
			if isAutoLearnTask(t) && s.taskLooksActive(t, st) {
				h.Active++
			}
		}
	}

	// 窗口内的开课/结课：直接查库，跨进程也算数。
	//
	// 注意这里不能用 al.lastSpawn 推断「最近开过课」——它是内存态，进程一重启就归零，
	// 于是刚重启完就会误报停摆。落库的时间戳才是可信来源。
	since := now.Add(-autolearnHeartbeatWindow)
	if n, err := s.countAutoLearnTasksSince(since); err == nil {
		h.SpawnedRecently = n
	}
	if n, err := s.countAutoLearnFinishedSince(since); err == nil {
		h.FinishedRecently = n
	}
	// 上次开课时间也以库为准：内存态只在本进程内有效，取两者中更近的那个。
	if at, ok := s.lastAutoLearnSpawnFromDB(); ok && at.After(lastSpawn) {
		h.MinutesSilent = int(now.Sub(at).Minutes())
	}

	// LLM 健康度
	calls, failed, err := s.llmUsageSince(since)
	if err == nil {
		h.LLMCalls, h.LLMFailed = calls, failed
	}
	return h
}

// countAutoLearnTasksSince 数窗口内新建的自学任务。
func (s *Server) countAutoLearnTasksSince(since time.Time) (int, error) {
	var n int
	err := s.m.pg.QueryRow(
		`SELECT count(*) FROM tasks WHERE name LIKE '[自学]%' AND created_at >= $1`, since).Scan(&n)
	return n, err
}

// countAutoLearnFinishedSince 数窗口内结课（到达终态）的自学任务。
func (s *Server) countAutoLearnFinishedSince(since time.Time) (int, error) {
	var n int
	err := s.m.pg.QueryRow(
		`SELECT count(*) FROM tasks WHERE name LIKE '[自学]%'
		   AND status IN ('done','failed','timeout','stopped') AND updated_at >= $1`, since).Scan(&n)
	return n, err
}

// lastAutoLearnSpawnFromDB 取库里最近一次自学任务的创建时间。
func (s *Server) lastAutoLearnSpawnFromDB() (time.Time, bool) {
	var at time.Time
	err := s.m.pg.QueryRow(
		`SELECT created_at FROM tasks WHERE name LIKE '[自学]%' ORDER BY created_at DESC LIMIT 1`).Scan(&at)
	if err != nil {
		return time.Time{}, false
	}
	return at, true
}

// llmUsageSince 返回窗口内的调用总数与失败数。
func (s *Server) llmUsageSince(since time.Time) (calls, failed int, err error) {
	err = s.m.pg.QueryRow(
		`SELECT count(*), count(*) FILTER (WHERE status IS DISTINCT FROM 'ok')
		   FROM llm_usage WHERE ts >= $1`, since).Scan(&calls, &failed)
	return calls, failed, err
}

// autoLearnHeartbeatLoop 每 30 分钟打一次心跳，异常时尝试自愈。
func (s *Server) autoLearnHeartbeatLoop(ctx interface{ Done() <-chan struct{} }) {
	t := time.NewTicker(autolearnHeartbeatEvery)
	defer t.Stop()
	// 启动 2 分钟后先打一次，方便刚部署完就能确认状态。
	first := time.After(2 * time.Minute)
	for {
		select {
		case <-ctx.Done():
			return
		case <-first:
			s.autoLearnHeartbeatTick()
		case <-t.C:
			s.autoLearnHeartbeatTick()
		}
	}
}

func (s *Server) autoLearnHeartbeatTick() {
	defer func() {
		if r := recover(); r != nil {
			log.Printf("[heartbeat] 采集心跳时 panic（已吞掉，不影响主流程）：%v", r)
		}
	}()

	now := time.Now()
	h := s.collectAutoLearnHealth(now)
	problems := h.Problems()
	h.StateProblems = problems
	log.Printf("%s", h.String())
	for _, p := range problems {
		log.Printf("[heartbeat]   问题：%s", p)
	}
	if len(problems) > 0 {
		s.autoLearnRecover(h, now)
	}
}

// autoLearnRecover 针对已确认的问题做窄范围自愈。
//
// 只做两件事，都很窄、可逆、有日志：
//  1. 熔断器卡住 → 主动半开一次（等价于运维手动关开开关，但不用人盯着）；
//  2. 熔断器关着但确实停摆 → 清一次 in-memory 节流水位，让下一 tick 立即可排课。
//
// 不做的事：不改课程表、不动任务状态、不重启进程。那些属于需要人判断的操作。
func (s *Server) autoLearnRecover(h autoLearnHealth, now time.Time) {
	if !h.Enabled {
		return
	}
	al := s.autoLearn()
	al.mu.Lock()
	defer al.mu.Unlock()

	if al.broken != "" {
		log.Printf("[heartbeat] 自愈：熔断器已打开 %v，强制半开重试一次",
			now.Sub(al.brokenAt).Round(time.Second))
		al.broken = ""
		al.failures = 0
		al.lastSpawn = time.Time{}
		return
	}
	// 熔断没开却停摆了：清掉节流水位。这不改任何配置，只是让下一次 tick 不再被
	// 「距上次开课不足 interval」挡掉。若真因是课程表坏了，下一 tick 会重新熔断。
	if h.SpawnedRecently == 0 && h.Active == 0 && !al.lastSpawn.IsZero() {
		log.Printf("[heartbeat] 自愈：清空排课节流水位（上次 %v）",
			now.Sub(al.lastSpawn).Round(time.Second))
		al.lastSpawn = time.Time{}
	}
}

// lastAutoLearnIdleReason 返回最近一次「本轮没开课」的原因，供心跳展示。
func (s *Server) lastAutoLearnIdleReason() string {
	autoLearnDiagMu.Lock()
	defer autoLearnDiagMu.Unlock()
	return autoLearnDiagL
}

// IsStalled 是给外部（测试、运维接口）用的判据：自主学习是否已停摆。
func (s *Server) IsStalled() (bool, string) {
	h := s.collectAutoLearnHealth(time.Now())
	p := h.Problems()
	if len(p) == 0 {
		return false, ""
	}
	return true, strings.Join(p, "；")
}

// autoLearnHealthAPI 是对外的健康快照接口：GET /api/autolearn/health。
//
// 只读，不改任何状态。目的是让运维（或监控）不必读日志就能回答一个问题：
// 「自主学习现在是在干活，还是已经趴了？」——它的失败模式全是沉默的。
func (s *Server) autoLearnHealthAPI(w http.ResponseWriter, r *http.Request) {
	h := s.collectAutoLearnHealth(time.Now())
	problems := h.Problems()
	resp := map[string]any{
		"at":               h.At.Format(time.RFC3339),
		"enabled":          h.Enabled,
		"healthy":          len(problems) == 0,
		"problems":         problems,
		"active_tasks":     h.Active,
		"total_tasks":      h.Load,
		"spawned_window":   h.SpawnedRecently,
		"finished_window":  h.FinishedRecently,
		"llm_calls":        h.LLMCalls,
		"llm_failed":       h.LLMFailed,
		"breaker_open":     h.BreakerOpen != "",
		"breaker_reason":   h.BreakerOpen,
		"minutes_silent":   h.MinutesSilent,
		"last_idle_reason": h.IdleReason,
		"window_minutes":   int(autolearnHeartbeatWindow.Minutes()),
		"stall_threshold":  int(autolearnStallThreshold.Minutes()),
	}
	writeJSON(w, 200, resp)
}
