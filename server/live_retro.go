package server

// 在线复盘(live retro):任务还在跑的时候,自己发现「我在空转」并立刻换打法。
//
// 为什么需要它(而不是只靠任务结束后的 learner):
//   - learner 在任务终态才跑,教训只能惠及【下一个任务】;
//   - 真实日志里最常见的失败不是「没找到洞」,而是【同一类意图反复零写回】——
//     worker 一轮 3 分钟、写回 `事实1 资产0 漏洞0`,planner 再派一条几乎一样的意图。
//     一个任务能这样空转十几轮,烧掉几小时算力却没有任何进展。
//   在线复盘的价值就是在这条曲线变平的时候,当场把「换个角度」的话塞回 planner/worker。
//
// 做法刻意保持朴素:不做 LLM 调用,纯统计。理由有三:
//   1. 信号本身很硬(连续 N 次零写回 = 确实没进展),不需要模型再判断一遍;
//   2. 每个意图结束都触发 LLM 复盘会把成本放大 N 倍,而且会跟工作流抢并发;
//   3. 统计结论可以做成确定的、可测试的,不会像 LLM 输出那样时好时坏。
//   LLM 深度复盘仍然交给终态 learner,两者分工:在线=止损,离线=沉淀。

import (
	"context"
	"fmt"
	"log"
	"strings"
	"sync"

	"github.com/Autumn-27/artex/agent"
	"github.com/Autumn-27/artex/db"
)

const (
	// stallThreshold is how many consecutive intents must write back nothing before
	// we declare the task stalled. 3 is chosen against the real logs: two
	// consecutive empty intents still happen on healthy reconnaissance (e.g. a
	// fingerprint probe that confirms a dead end), three is a pattern.
	stallThreshold = 3
	// stallAdvisoryCooldown: after injecting one advisory, stay quiet for this many
	// further intent completions. Otherwise a long stalled stretch would inject the
	// same advice on every completion, burning prompt tokens and training the
	// planner to ignore it (advice fatigue).
	stallAdvisoryCooldown = 4
	// maxStallAdvisories caps total advisories per task, so a pathological task
	// cannot flood its own prompt.
	maxStallAdvisories = 3
	// maxLiveRetros bounds memory: one entry per running task.
	maxLiveRetros = 512
)

// liveRetro accumulates per-task intent outcomes and produces stall advisories.
// All methods are safe for concurrent worker goroutines.
type liveRetro struct {
	mu     sync.Mutex
	tasks  map[string]*taskRetro
	seen   int64 // monotonically increasing key so eviction is deterministic
	maxKey int64
}

type taskRetro struct {
	// streak is how many consecutive intents persisted nothing. Any intent that
	// wrote back at least one node resets it — exploring without recording is the
	// one thing we treat as non-progress, because the graph is what the planner
	// reasons over.
	streak int
	// exhausted counts consecutive intents that hit a budget (max turns / timeout)
	// while also writing nothing. Subset of streak, tracked separately: a wall of
	// "exhausted + nothing" means the intents themselves are too big, which needs a
	// different corrective hint than "no progress".
	exhausted int
	// sinceAdvisory counts completions since the last injected advisory.
	sinceAdvisory int
	advisories    int
	// lastState keeps the most recent terminal state for the hint wording.
	lastState string
	// emptyRun is the sample of "what those empty intents were about", used to make
	// the advice concrete instead of generic.
	emptySamples []string
}

func newLiveRetro() *liveRetro {
	return &liveRetro{tasks: map[string]*taskRetro{}}
}

// observe records one finished intent and returns an advisory string when the
// task just crossed into (or is still in) a stall and the cooldown allows it.
// Returns "" the vast majority of the time.
func (r *liveRetro) observe(taskID string, wrote agent.WriteCounts, state, intentSummary string) string {
	if r == nil || strings.TrimSpace(taskID) == "" {
		return ""
	}
	r.mu.Lock()
	defer r.mu.Unlock()
	tr := r.tasks[taskID]
	if tr == nil {
		if len(r.tasks) >= maxLiveRetros {
			r.evictLocked()
		}
		tr = &taskRetro{}
		r.tasks[taskID] = tr
	}
	tr.lastState = state
	tr.sinceAdvisory++
	if wrote.Total() > 0 {
		// Progress: clear the streak entirely. One substantive intent is enough to
		// prove the direction works, so the counter must not carry stale residue.
		tr.streak = 0
		tr.exhausted = 0
		tr.emptySamples = nil
		tr.sinceAdvisory = 0 // a fresh streak should be able to advise on its own
		return ""
	}
	tr.streak++
	if state == "exhausted" {
		tr.exhausted++
	} else {
		tr.exhausted = 0
	}
	if s := oneLine(intentSummary, 90); s != "" && len(tr.emptySamples) < stallThreshold {
		tr.emptySamples = append(tr.emptySamples, s)
	}
	if tr.streak < stallThreshold {
		return ""
	}
	if tr.advisories >= maxStallAdvisories {
		return ""
	}
	if tr.sinceAdvisory < stallAdvisoryCooldown && tr.advisories > 0 {
		return ""
	}
	tr.advisories++
	tr.sinceAdvisory = 0
	return buildStallAdvisory(tr)
}

// buildStallAdvisory words the hint from what actually happened.
func buildStallAdvisory(tr *taskRetro) string {
	var b strings.Builder
	fmt.Fprintf(&b, "【系统提示｜进展停滞】连续 %d 条意图执行完毕但**没有写回任何事实/资产/漏洞**", tr.streak)
	if tr.lastState != "" {
		fmt.Fprintf(&b, "（最近一条终态 %s）", tr.lastState)
	}
	b.WriteString("。这通常不是「目标没东西」，而是**打法或记录方式有问题**。下一步务必改变策略，不要换措辞重复同一条路线：\n")
	if tr.exhausted >= 2 {
		b.WriteString("- 多条意图是「耗尽预算 + 零写回」→ 意图颗粒太大。把它拆成 2–3 条**单步可验证**的小意图（一条只做一件事：只做指纹识别、只解析某个接口的鉴权、只验证一个参数）。\n")
	}
	b.WriteString("- 先确认**记录**没漏：探到的东西立刻落库（资产用 insert_assets、结论用 record_fact）。零写回里有一部分是「做了但没记」，这会让整个任务看起来在原地踏步。\n")
	b.WriteString("- 换**机理不同**的攻击面，而不是同一路线的另一种参数：从「表单/接口参数」换到「前端 JS 里的接口与密钥」、从「认证后功能」换到「认证前可达面」、从「主页」换到「子域/其他端口/其他人已发现的资产」。\n")
	b.WriteString("- 重新读一遍全局态势里别人已确认的资产与事实，找**已有线索的下一步**，不要再从零侦察同一个入口。\n")
	if len(tr.emptySamples) > 0 {
		b.WriteString("- 这几条零写回的意图在做什么（避免再派同类）：")
		for _, s := range tr.emptySamples {
			b.WriteString("\n  · " + s)
		}
		b.WriteString("\n")
	}
	return b.String()
}

// evictLocked drops the oldest half of tracked tasks. Called only from observe,
// under the lock. Deterministic enough: map iteration order is random, so we
// clear wholesale rather than pretend to know recency we don't track.
func (r *liveRetro) evictLocked() {
	r.tasks = map[string]*taskRetro{}
}

// staleTask drops a task's counter (called when a task reaches a terminal state,
// so a re-run of the same task starts from a clean slate).
func (r *liveRetro) forget(taskID string) {
	if r == nil {
		return
	}
	r.mu.Lock()
	delete(r.tasks, taskID)
	r.mu.Unlock()
}

// maybeLiveRetro is the engine-side entry point: record the outcome, and when the
// retro asks for an advisory, push it into the task's graph so both the planner
// and the next workers see it. Never returns an error and never blocks the worker
// path — an advisory is a hint, not a control flow.
func (s *Server) maybeLiveRetro(taskID string, wrote agent.WriteCounts, state, intentSummary string) {
	if s == nil || s.retro == nil {
		return
	}
	adv := s.retro.observe(taskID, wrote, state, intentSummary)
	if strings.TrimSpace(adv) == "" {
		return
	}
	// Persist as a hint fact: hints already flow into the planner's situational
	// block and into worker overviews, so no new plumbing is needed and the advice
	// survives compaction (it's graph state, not conversation state).
	t, ok := s.m.Task(taskID)
	if !ok || t == nil || t.Store == nil {
		return
	}
	// 状态必须是 confirmed：ck_node_state 对 fact 只放行 confirmed/dismissed/origin，
	// 写 'open' 会被数据库约束直接打回（实测踩过），提示就静默丢失了。
	id, err := t.Store.AddNode(db.KindFact, map[string]any{
		"text":   adv,
		"kind":   "hint",
		"source": "live-retro",
	}, 0, "confirmed", "system", nil)
	if err != nil {
		log.Printf("[live-retro] task %s 写入停滞提示失败: %v", taskID, err)
		return
	}
	if origin, _ := t.Store.OriginFactID(); origin > 0 && id > 0 {
		_ = t.Store.Link(origin, db.RelSpawns, id)
	}
	log.Printf("[live-retro] task %s 连续 %s 检测到停滞，已注入策略提示(节点 #%d)", taskID, wrote, id)
	t.Notify() // wake the planner so the new hint is read on the next round
}

// startLiveRetro wires the retro into the server. Cheap and idempotent.
func (s *Server) startLiveRetro(ctx context.Context) {
	if s.retro == nil {
		s.retro = newLiveRetro()
	}
}
