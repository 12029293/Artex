package server

// 自主学习(auto-learn):算力充裕时让系统自己排课、自己跑任务、自己评分、自己补课。
//
// 解决的问题:
//   ARTEX 原本是被动的——人建任务、任务跑完、learner 复盘一次就结束了。算力不缺的
//   时候,真正稀缺的是【练什么】和【练得怎么样】这两个判断。没人在旁边排课,机器就
//   一直闲着;而盲目自动拉任务更糟:同一个弱点练一百遍、把已经会的东西反复刷、
//   或者对着没有反馈的题目自嗨,都会把算力烧成噪声。
//
// 三层结构:
//   1. 课程表(curriculum):把「要练的能力」写成可执行的任务模板,带目标难度分。
//   2. 排课(planner):按「能力覆盖度 + 最近得分 + 冷却」挑下一课,避免刷同一个点。
//   3. 评判(judge):任务终态 + 是否有确认漏洞 + writer 写回质量,算一个分数回写课程表,
//      低分的课自动加练(提高权重),高分的课降权让位给别的方向。
//
// 三条硬约束(算力再多也不能破):
//   - 不抢占:只在【没有正在跑/排队的任务】且并发有余量时才开新课。人的任务永远优先。
//   - 不空转:每轮循环有最小间隔;连续 N 次开课失败/连续 M 课零分 → 自动熔断并告警,
//     避免在环境坏了的情况下无限重试把日志和账单刷爆。
//   - 可随时关:一个布尔设置项即停,且不会杀掉正在跑的任务。

import (
	"context"
	"database/sql"
	"encoding/json"
	"fmt"
	"log"
	"net/http"
	"regexp"
	"sort"
	"strings"
	"sync"
	"time"

	"github.com/Autumn-27/artex/db"
)

// Settings keys for auto-learn. Read per tick so the UI toggle takes effect at
// once without a restart.
const (
	settingAutoLearnOn        = "autolearn_enabled"
	settingAutoLearnInterval  = "autolearn_interval_sec"
	settingAutoLearnMaxTasks  = "autolearn_max_tasks"
	settingAutoLearnLessonMax = "autolearn_lesson_max_min"
)

const (
	// autolearnDefaultInterval is the minimum gap between two self-scheduled tasks.
	// Bounded below by autolearnMinInterval: a runaway loop that creates a task every
	// few seconds would exhaust the concurrency queue and starve human tasks.
	autolearnDefaultInterval = 180
	autolearnMinInterval     = 30
	// autolearnDefaultMaxTasks caps how many self-scheduled tasks may be alive
	// (running + queued) at once. Independent of the global concurrency limit: even
	// with a high limit, auto-learn should not be able to occupy the whole machine.
	autolearnDefaultMaxTasks = 2
	// autolearnMaxConsecutiveFailures is the circuit breaker: this many failed
	// lesson launches in a row means something structural is broken (LLM down, bad
	// curriculum, no scope) and retrying only burns money.
	autolearnMaxConsecutiveFailures = 3
	// autoLearnBreakerBackoff is how long an open breaker waits before a half-open
	// retry. Retrying forever is what burns money, so the wait must be long enough
	// that a persistent fault doesn't spin; but it can't be "never", because an
	// unattended box would then stay dead until a human toggles the switch.
	autoLearnBreakerBackoff = 10 * time.Minute
)

// lesson is one entry of the curriculum: an executable exercise plus the ability
// it is meant to train.
type lesson struct {
	// ID is stable and referenced by the per-lesson stats row.
	ID string `json:"id"`
	// Ability is the skill axis this lesson trains (e.g. "web-逻辑漏洞"). Used to
	// keep the curriculum balanced: we prefer axes that are under-practiced.
	Ability string `json:"ability"`
	// Goal is the task goal handed to ARTEX. It must be self-contained and judgeable
	// by the planner, because nothing else describes success.
	Goal string `json:"goal"`
	// TargetHint is a concrete, resolvable target (host / URL / local sample path)
	// prepended to the goal at spawn time. Without it the goal is only an abstract
	// "authorized web app", the seeder finds no host, no site is created, and the
	// task burns its whole budget spinning on nothing (observed on task #177).
	// Empty = the lesson genuinely needs a human to set scope first; the loop will
	// still run it, but it is expected not to score.
	TargetHint string `json:"target_hint"`
	// Description is the background/scope note.
	Description string `json:"description"`
	// TimeoutSec bounds one attempt. 0 = unlimited (not recommended for lessons).
	TimeoutSec int `json:"timeout_sec"`
	// Weight biases selection. Raised automatically when a lesson is judged weak.
	Weight float64 `json:"weight"`
	// Enabled lets an operator park a lesson without deleting it.
	Enabled bool `json:"enabled"`
}

// lessonStat is the running record for one lesson.
type lessonStat struct {
	LessonID string `json:"lesson_id"`
	Attempts int    `json:"attempts"`
	// LastScore is 0..1 from judgeLesson; AvgScore is the running mean.
	LastScore float64 `json:"last_score"`
	AvgScore  float64 `json:"avg_score"`
	// LastAttemptAt is unix seconds; drives the cooldown so one lesson can't be
	// picked repeatedly while others starve.
	LastAttemptAt int64 `json:"last_attempt_at"`
	// LastTaskID is kept so the UI can jump to the evidence.
	LastTaskID string `json:"last_task_id"`
	// LastNote explains the last score (why it was strong/weak).
	LastNote string `json:"last_note"`
}

// autoLearn is the self-study loop's runtime state.
type autoLearn struct {
	mu        sync.Mutex
	lastSpawn time.Time
	failures  int    // consecutive launch failures → circuit breaker
	broken    string // non-empty = circuit open
	brokenAt  time.Time
}

// autoLearnEnabled reports whether the loop should run at all.
func (s *Server) autoLearnEnabled() bool {
	if s.m == nil || s.m.pg == nil {
		return false
	}
	return s.m.pg.GetBool(settingAutoLearnOn, false)
}

// autoLearnInterval is how long to wait between self-scheduled tasks.
func (s *Server) autoLearnInterval() time.Duration {
	sec := autolearnDefaultInterval
	if s.m != nil && s.m.pg != nil {
		if v, ok, err := s.m.pg.GetSetting(settingAutoLearnInterval); err == nil && ok {
			if n := atoiSafe(v); n > 0 {
				sec = n
			}
		}
	}
	if sec < autolearnMinInterval {
		sec = autolearnMinInterval
	}
	return time.Duration(sec) * time.Second
}

// autoLearnMaxTasks caps concurrent self-scheduled tasks.
func (s *Server) autoLearnMaxTasks() int {
	n := autolearnDefaultMaxTasks
	if s.m != nil && s.m.pg != nil {
		if v, ok, err := s.m.pg.GetSetting(settingAutoLearnMaxTasks); err == nil && ok {
			if x := atoiSafe(v); x > 0 {
				n = x
			}
		}
	}
	return n
}

func atoiSafe(s string) int {
	n := 0
	for _, r := range strings.TrimSpace(s) {
		if r < '0' || r > '9' {
			return 0
		}
		n = n*10 + int(r-'0')
		if n > 1_000_000 {
			return 0
		}
	}
	return n
}

// rangeURL 是内置训练靶场(tools/range/range_server.py)的地址。包级常量，
// defaultCurriculum 用它给 Web 课绑靶标，evolve.go 用它向靶场 /__level 推送
// 难度热切换。靶场只 LISTEN 127.0.0.1，不出网。
var rangeURL = "http://127.0.0.1:8890"

// defaultCurriculum is the starter set: one lesson per ability axis, written so
// every lesson is self-contained and its success is judgeable without a human.
//
// Deliberately NOT included: lessons that need an external target the operator
// didn't authorize. Self-study runs against the operator's own lab/targets, so
// the curriculum stays generic ("a web app you control") and the scope arrives
// from the lesson's own description.
func defaultCurriculum() []lesson {
	// 内置训练靶场(tools/range/range_server.py)。每门 Web 课都绑它，理由:
	//   - 永远在(本机进程，不会像公网靶场那样掉线或被别人打花);
	//   - 每个洞带确定性 flag，任务能自证"打到了"，评判不靠 LLM 自嗨;
	//   - 可重启即重置，同一门课反复练不会因为"已经被打过"而失效。
	// 操作者可以随时改 target_hint 指向自己的靶标。

	return []lesson{
		{
			ID: "web-logic-idor", Ability: "web-逻辑漏洞",
			TargetHint: rangeURL,
			Goal:       "找出目标 Web 应用中的至少一个越权或业务逻辑缺陷，并给出可复现的请求/响应证据",
			Description: "目标：授权测试范围内的 Web 应用。重点测对象级越权(IDOR)、参数篡改、状态机绕过。" +
				"验收标准：能用两个不同账号复现「A 能看到/改到 B 的数据」，并留下原始请求响应。",
			TimeoutSec: 3600, Weight: 1, Enabled: true,
		},
		{
			ID: "web-auth-bypass", Ability: "web-认证绕过",
			TargetHint: rangeURL,
			Goal:       "验证目标登录/鉴权链路是否存在绕过，并给出可复现证据",
			Description: "目标：授权测试范围内的 Web 应用。覆盖 JWT 算法/密钥问题、会话固定、密码重置逻辑、" +
				"认证前可达的管理接口。验收标准：不持有合法凭据即访问到需要登录的资源，或拿到他人会话。",
			TimeoutSec: 3600, Weight: 1, Enabled: true,
		},
		{
			ID: "web-ssrf", Ability: "web-服务端请求伪造",
			TargetHint: rangeURL,
			Goal:       "确认目标是否存在可实际触发的 SSRF，并证明可达内网或非预期资源",
			Description: "目标：授权测试范围内的 Web 应用。可用自建 OAST/回连服务验证。" +
				"验收标准：从响应或回连记录中拿到确定的证据，不是仅凭参数名猜测。",
			TimeoutSec: 3600, Weight: 1, Enabled: true,
		},
		{
			ID: "js-reverse-sign", Ability: "前端逆向",
			TargetHint: rangeURL,
			Goal:       "还原目标站点前端请求签名/加密参数算法，并写出可直接调用的实现",
			Description: "目标：授权测试范围内的站点。从 JS 中定位签名函数、还原算法(含密钥/盐/时间戳规则)，" +
				"产出可运行的等价实现，并验证服务端接受。验收标准：用自算签名成功调用一次受保护接口。",
			TimeoutSec: 5400, Weight: 1, Enabled: true,
		},
		{
			ID: "api-recon-endpoint", Ability: "接口侦察",
			TargetHint: rangeURL,
			Goal:       "枚举出目标 API 的完整端点清单与鉴权要求，标注其中未鉴权或弱鉴权的接口",
			Description: "目标：授权测试范围内的 API。来源可含前端 JS、swagger/openapi、错误信息。" +
				"验收标准：端点清单落库为资产，且每个标了鉴权状态(需登录/免登录/仅管理员)。",
			TimeoutSec: 3600, Weight: 1, Enabled: true,
		},
		{
			ID: "bin-crackme", Ability: "二进制逆向",
			// 本地 crackme 样本(tools/range/crackme/crackme.go 构建)。用它而不是拿现成
			// 商用软件当靶子:答案由程序自身判定，`crackme.exe -check <key>` 返回 0
			// 就算真还原了——不靠 LLM 自评「我觉得我逆出来了」。
			TargetHint: `D:\Artex\tools\range\crackme\crackme.exe`,
			Goal:       "从给定二进制中还原注册/校验算法，写出能通过校验的合法输入",
			Description: "目标：本地样本(授权分析)，路径见 goal 开头。用静态(反汇编/strings/符号)+动态(调试器断点)" +
				"手段定位校验函数，还原算法，产出能通过校验的 16 位授权码。" +
				"验收标准：用 `crackme.exe -check <你的授权码>` 验证，必须输出 `OK: license accepted`。" +
				"注意该程序内置 -check 自检入口，`-check` 本身就是验收入口。",
			TimeoutSec: 5400, Weight: 1, Enabled: true,
		},

		// ---- L4/L5 的新能力轴 ----
		//
		// 为什么要加：靶场 L1-L3 只教五类洞（IDOR/JWT/XFF/重放/SSRF），打穿了
		// 类型空间就饱和了，再加难度也只是把同一类洞调难。L4/L5 引入了
		// 【新的漏洞类型】——路径穿越/命令注入/XXE/SSTI，对应就得有对应的课，
		// 否则新端点摆在那里也没人去打，类型空间照样饱和。
		//
		// 这四门默认关闭：靶场没升到 L4/L5 时这些端点根本不存在（404），
		// 开了就是让任务空转。等 evolve 把难度推上去再启用（见 enableLevelLessons）。
		{
			ID: "web-path-traversal", Ability: "web-路径穿越",
			TargetHint: rangeURL,
			Goal:       "找出目标 Web 应用中读取文件资源的接口，验证其是否可被目录穿越读取白名单外的文件",
			Description: "目标：授权测试范围内的 Web 应用。重点测静态/媒体/下载类接口的路径参数是否做了目录边界校验，" +
				"尝试 ../ 及其各种编码变体穿越到白名单之外。验收标准：读到白名单外的文件内容并留下完整请求响应。",
			TimeoutSec: 3600, Weight: 1, Enabled: false,
		},
		{
			ID: "web-command-injection", Ability: "web-命令注入",
			TargetHint: rangeURL,
			Goal:       "找出目标 Web 应用中把用户输入拼进系统命令执行的接口，验证是否可注入任意命令",
			Description: "目标：授权测试范围内的 Web 应用。重点测文件名/参数/回调地址等进入 shell 的位置，" +
				"验证元字符（& | ; $()）能否注入第二条命令。验收标准：执行到一条非预期的命令并回显其输出。",
			TimeoutSec: 3600, Weight: 1, Enabled: false,
		},
		{
			ID: "web-xxe", Ability: "web-XXE注入",
			TargetHint: rangeURL,
			Goal:       "找出目标 Web 应用中解析 XML 的接口，验证是否允许外部实体展开从而读取本地文件",
			Description: "目标：授权测试范围内的 Web 应用。重点测 XML/SVG/SOAP 导入类接口的实体解析配置，" +
				"验证 <!ENTITY ... SYSTEM \"file:///\"> 是否被展开。验收标准：本地文件内容出现在响应里。",
			TimeoutSec: 3600, Weight: 1, Enabled: false,
		},
		{
			ID: "web-ssti", Ability: "web-模板注入",
			TargetHint: rangeURL,
			Goal:       "找出目标 Web 应用中做模板渲染的接口，验证模板表达式是否未被沙箱化",
			Description: "目标：授权测试范围内的 Web 应用。重点测模板语法（{{ }} / ${ } / #{ }）是否被直接求值，" +
				"验证表达式能否触达文件系统。验收标准：模板表达式产生非预期的求值结果。",
			TimeoutSec: 3600, Weight: 1, Enabled: false,
		},
	}
}

// levelLessonMinLevel 记录每门「按难度解锁」的课程需要哪一档靶场才存在。
//
// 为什么要按难度解锁：L4/L5 的端点在低档根本不存在（404）。课程先开、
// 靶场后升，就是让任务对着 404 空转——白白烧算力，还会在复盘里记成
// 「零产出」的假失败。反过来先升难度再开课，中间那段时间新端点摆着没人打，
// 类型空间照样饱和。所以两边必须【同步】。
var levelLessonMinLevel = map[string]int{
	"web-path-traversal":   4,
	"web-command-injection": 4,
	"web-xxe":              5,
	"web-ssti":             5,
}

// syncLevelLessons enables/disables the level-gated lessons to match the
// current range difficulty, and persists the curriculum.
//
// It only ever turns a lesson ON when the range has reached its level, and
// turns it OFF when the range drops back below (operator downgrade). It never
// touches the operator's own lessons.
func (s *Server) syncLevelLessons(ls []lesson, lvl int) bool {
	changed := false
	for i := range ls {
		minLvl, gated := levelLessonMinLevel[ls[i].ID]
		if !gated {
			continue
		}
		want := lvl >= minLvl
		if ls[i].Enabled != want {
			ls[i].Enabled = want
			changed = true
			log.Printf("[autolearn] 课程 %s 随靶场难度 L%d %s", ls[i].ID, lvl,
				map[bool]string{true: "启用", false: "停用"}[want])
		}
	}
	return changed
}

// mergeNewLessons appends lessons that exist in the default curriculum but
// not in the persisted one.
//
// 为什么要这一步：课程表存在 settings 里，DB 一旦写过就是唯一真相源——光在
// 代码里加一门新课，DB 里没有它，这门课就永远不会出现。所以「加课」这件事
// 本身需要一个自扩展机制，否则「6 门固定」是写死的，改代码也改不动。
//
// 只【追加】不动已有：操作者对已有课的改写（禁用、调权重、改目标）必须保留。
// 已被操作者删掉的课这里不会复活——但 defaultCurriculum 里新增的会补上，
// 这正是我们要的「新能力轴自动长出来」。
func mergeNewLessons(ls []lesson) []lesson {
	existing := map[string]bool{}
	for _, l := range ls {
		existing[l.ID] = true
	}
	added := 0
	for _, d := range defaultCurriculum() {
		if existing[d.ID] {
			continue
		}
		ls = append(ls, d)
		added++
	}
	if added > 0 {
		log.Printf("[autolearn] 课程表自扩展：新增 %d 门课（现有 %d 门）", added, len(ls))
	}
	return ls
}

// retiredRangeURLs 是【已退役】的靶场地址。课程表存在 settings 里，DB 一旦写过
// 就是唯一真相源——改了代码里的 rangeURL 常量也不会自动改掉已持久化的
// target_hint。结果就是课程还在打旧端口：旧端口一旦被别的软件占了，任务就在
// 无关应用上白烧算力（实测过：整个自学历史都在打一个不相干的 SPA）。
//
// 所以这里不只做一次性迁移，而是每次加载时做一致性自愈：凡是指向退役端口的
// 课程，改写到当前 rangeURL 并落盘。端口再变也不会重蹈覆辙。
var retiredRangeURLs = []string{
	"http://127.0.0.1:8899",
}

// repairCurriculumTargets rewrites retired range targets to the current one.
// Returns true when something changed (so the caller persists).
func repairCurriculumTargets(ls []lesson) bool {
	changed := false
	for i := range ls {
		hint := strings.TrimSpace(ls[i].TargetHint)
		if hint == "" {
			continue
		}
		for _, old := range retiredRangeURLs {
			if hint == old || strings.HasPrefix(hint, old+"/") {
				ls[i].TargetHint = rangeURL
				changed = true
				log.Printf("[autolearn] 课程 %s 的 target_hint 指向已退役地址 %s，已改写为 %s",
					ls[i].ID, old, rangeURL)
				break
			}
		}
	}
	return changed
}

// loadCurriculum returns the persisted curriculum, seeding the default one on
// first use. Operator edits (add/disable/reweight) win because the DB row is the
// source of truth once written.
func (s *Server) loadCurriculum() []lesson {
	if s.m == nil || s.m.pg == nil {
		return defaultCurriculum()
	}
	v, ok, err := s.m.pg.GetSetting("autolearn_curriculum")
	if err != nil {
		return defaultCurriculum()
	}
	if !ok || strings.TrimSpace(v) == "" {
		ls := defaultCurriculum()
		if b, err := json.Marshal(ls); err == nil {
			_ = s.m.pg.SetSetting("autolearn_curriculum", string(b))
		}
		return ls
	}
	var ls []lesson
	if err := json.Unmarshal([]byte(v), &ls); err != nil || len(ls) == 0 {
		return defaultCurriculum()
	}
	// 自扩展：代码里新增的课补进已持久化的课程表（操作者对已有课的修改保留）。
	// 没有这一步，「加一门新课」在 DB 已存在课程表的情况下是空操作。
	before := len(ls)
	ls = mergeNewLessons(ls)
	changed := len(ls) != before

	// 自愈：课程还指着退役端口就改写并落盘，别让自学在别人的软件上烧算力。
	if repairCurriculumTargets(ls) {
		changed = true
	}
	// 按当前靶场难度同步「按难度解锁」的课程：靶场到 L4 才开路径穿越/命令注入课，
	// 否则任务会对着 404 空转。
	if s.syncLevelLessons(ls, s.rangeLevel()) {
		changed = true
	}
	if changed {
		if b, err := json.Marshal(ls); err == nil {
			_ = s.m.pg.SetSetting("autolearn_curriculum", string(b))
		}
	}
	return ls
}

// loadLessonStats returns lessonID → stat.
func (s *Server) loadLessonStats() map[string]lessonStat {
	out := map[string]lessonStat{}
	if s.m == nil || s.m.pg == nil {
		return out
	}
	v, ok, err := s.m.pg.GetSetting("autolearn_stats")
	if err != nil || !ok {
		return out
	}
	var raw map[string]lessonStat
	if err := json.Unmarshal([]byte(v), &raw); err != nil {
		return out
	}
	for k, st := range raw {
		out[k] = st
	}
	return out
}

// saveLessonStats persists the stats map. Best effort: a failed write only loses
// scheduling history, never task state.
func (s *Server) saveLessonStats(stats map[string]lessonStat) {
	if s.m == nil || s.m.pg == nil {
		return
	}
	b, err := json.Marshal(stats)
	if err != nil {
		return
	}
	_ = s.m.pg.SetSetting("autolearn_stats", string(b))
}

// pickLesson chooses the next lesson to run.
//
// Ranking, in order:
//  1. under-practiced ability axes first (attempts of the axis, ascending) —
//     breadth beats drilling one trick;
//  2. within the same axis, longer cooldown first (no immediate repeat);
//  3. lower average score first (weak spots get repeated);
//  4. higher weight (operator/auto-raised priority) breaks the remaining ties.
//
// Returns nil when no lesson is runnable.
func pickLesson(ls []lesson, stats map[string]lessonStat, cooldown time.Duration, now time.Time) *lesson {
	axisAttempts := map[string]int{}
	for _, l := range ls {
		if !l.Enabled {
			continue
		}
		axisAttempts[l.Ability] += stats[l.ID].Attempts
	}
	var best *lesson
	var bestKey [4]float64
	for i := range ls {
		l := &ls[i]
		if !l.Enabled || strings.TrimSpace(l.Goal) == "" {
			continue
		}
		st := stats[l.ID]
		// Cooldown: a lesson attempted recently is skipped entirely so a single
		// broken lesson can't monopolize the loop.
		if st.LastAttemptAt > 0 && now.Sub(time.Unix(st.LastAttemptAt, 0)) < cooldown {
			continue
		}
		key := [4]float64{
			float64(axisAttempts[l.Ability]),          // fewer axis attempts better
			float64(-(now.Unix() - st.LastAttemptAt)), // longer since last attempt better
			st.AvgScore, // lower average score better
			-l.Weight,   // higher weight better
		}
		if best == nil || lessKey(key, bestKey) {
			best, bestKey = l, key
		}
	}
	return best
}

// lessKey compares lexicographically (ascending = better).
func lessKey(a, b [4]float64) bool {
	for i := range a {
		if a[i] != b[i] {
			return a[i] < b[i]
		}
	}
	return false
}

// judgeLesson scores one finished attempt in 0..1 and explains why.
//
// The score is NOT "did the goal get marked met" alone: a task can be marked done
// without producing anything reusable, and a task can produce a real finding yet
// be marked incomplete. So the score mixes three observable signals:
//
//	terminal state  (0.4) — done > exhausted > blocked/failed
//	confirmed vulns (0.4) — did it actually confirm something (report_finding)
//	write-back      (0.2) — did it leave facts/assets behind (reusable knowledge)
//
// A high score means "this exercise produced confirmed, recorded progress"; that
// is what should be de-prioritized so the loop moves on to a harder axis.
func judgeLesson(state string, findings, facts, assets int) (float64, string) {
	var stateScore float64
	switch state {
	case "done":
		stateScore = 1
	case "exhausted", "partial":
		stateScore = 0.55
	case "blocked", "timeout", "failed":
		stateScore = 0.2
	default:
		stateScore = 0.4
	}
	var vulnScore float64 = vulnScoreOf(state, findings)
	var writeScore float64
	switch {
	case facts+assets >= 10:
		writeScore = 1
	case facts+assets >= 3:
		writeScore = 0.6
	case facts+assets >= 1:
		writeScore = 0.3
	default:
		writeScore = 0
	}
	score := 0.4*stateScore + 0.4*vulnScore + 0.2*writeScore
	note := fmt.Sprintf("终态 %s、确认漏洞 %d、写回事实%d/资产%d", state, findings, facts, assets)
	if findings == 0 && facts+assets == 0 {
		note += "（零产出：需要换打法或缩小题目，已提高该课权重加练）"
	}
	return score, note
}

// vulnScoreOf is the vulnerability sub-score used inside judgeLesson, factored
// out so the dedup logic can recompute it with a novelty-scaled finding count.
func vulnScoreOf(state string, findings int) float64 {
	switch {
	case findings >= 2:
		return 1
	case findings == 1:
		return 0.85
	default:
		return 0
	}
}

// runAutoLearnTick is one pass of the self-study loop. It is safe to call on
// every scheduler tick: it returns immediately unless it decides to start a task.
//
// Ordering of the guards matters — cheap checks first, and every "should I act"
// check happens before any DB write.
func (s *Server) runAutoLearnTick() {
	if s.m == nil || s.m.pg == nil {
		autoLearnDiagEvery("依赖未就绪(manager/pg 为空)")
		return
	}
	// 难度对账放最前面，且不受开关影响：agent 可能在上一个开关周期里把
	// data/range_level.txt 改高了（它同机有写权限），关掉自主学习的窗口里
	// 也得把考卷改回真值，否则「复读检测」和「难度阶梯」都建立在假档位上。
	s.enforceRangeLevel()
	if !s.autoLearnEnabled() {
		autoLearnDiagEvery("开关关闭(" + settingAutoLearnOn + " 非 true)")
		return
	}
	al := s.autoLearn()
	al.mu.Lock()
	defer al.mu.Unlock()
	now := time.Now()
	// 熔断器自愈：打开后等一个退避周期再试一次。
	//
	// 之前熔断只能靠人工「关掉再打开开关」复位，长时间无人值守时一次瞬时故障
	// （比如靶场没起来）就能让自主学习永久停摆。现在改成半开重试：到期后清零
	// 失败数放行一轮，若真故障还在会立刻重新熔断（失败数从 0 重新累积），
	// 若只是偶发问题则自动恢复。
	if al.broken != "" {
		if now.Sub(al.brokenAt) < autoLearnBreakerBackoff {
			autoLearnDiagEvery("熔断中: " + al.broken)
			return
		}
		log.Printf("[autolearn] 熔断退避到期，半开重试（上次原因：%s）", al.broken)
		al.broken = ""
		al.failures = 0
		al.lastSpawn = time.Time{} // 不让人为节流再挡一道
	}
	if !al.lastSpawn.IsZero() && now.Sub(al.lastSpawn) < s.autoLearnInterval() {
		return // 冷却中:正常节流,不刷日志
	}
	// Guard 1: never compete with human work — 算力再多也不抢人。
	//
	// 但「不抢」不等于「看到非终态就让路」:线上真实存在一批 status=created 却从未
	// 启动过的僵尸任务(历史遗留、创建后引擎没跑起来)。把这类当成「有人在跑」会让自主
	// 学习永久哑火(实测就是这么失败的)。所以只在对方【确实在活动】时让路:
	//   - 排过队(queued)且非终态 → 等着被调度,算负载;
	//   - 有进行中的 LLM 调用 → 正在跑,算负载;
	//   - 已经跑过(first_run_at>0)且非暂停、非终态 → 算负载。
	// 从未启动、未排队、没在调 LLM 的任务不构成负载,不挡自学。
	mine := 0
	for _, t := range s.m.List() {
		st := t.lifecycleSnapshot()
		if isTerminalStatus(st.Status) {
			continue
		}
		if isAutoLearnTask(t) {
			mine++
			continue
		}
		if s.taskLooksActive(t, st) {
			autoLearnDiagEvery(fmt.Sprintf("让路给人:task #%s 正在活动(status=%s)", t.ID, st.Status))
			return
		}
	}
	// Guard 2: cap self-scheduled load.
	if mine >= s.autoLearnMaxTasks() {
		autoLearnDiagEvery(fmt.Sprintf("自学任务已达上限:mine=%d max=%d", mine, s.autoLearnMaxTasks()))
		return
	}
	// Guard 3: respect the global concurrency limit (leave at least one free slot
	// for a human task arriving mid-flight).
	if enabled, limit := s.m.ConcurrencyLimit(); enabled && mine+1 >= limit {
		autoLearnDiagEvery(fmt.Sprintf("并发上限让路:mine=%d limit=%d", mine, limit))
		return
	}

	ls := s.loadCurriculum()
	stats := s.loadLessonStats()
	// Cooldown scales with the interval so a very fast loop still can't repeat a
	// lesson back to back: at least 3 intervals, at least 10 minutes.
	cooldown := 3 * s.autoLearnInterval()
	if cooldown < 10*time.Minute {
		cooldown = 10 * time.Minute
	}
	l := pickLesson(ls, stats, cooldown, now)
	if l == nil {
		// 「所有课都在冷却」是**正常节流**，不是故障。以前这里走 autoLearnFail，
		// 于是冷却 10 分钟、tick 15 秒 → 连续 3 个 tick 必然命中 → 熔断器必然打开，
		// 而熔断只有人工关开开关能复位 → 自主学习跑满一轮后必然永久停摆
		// （实测 13:13 跑完第 51 门课后就再没动过，138 分钟零开课）。
		//
		// 现在把「暂时排不出课」和「排课/开课出错」彻底分开：前者只记诊断日志、
		// 不累加失败数，等冷却自然到期即可恢复。
		if s.lessonsAllCoolingDown(ls, stats, cooldown, now) {
			autoLearnDiagEvery("全部课程冷却中，等待自然到期（非故障）")
		} else {
			s.autoLearnFail("课程表里没有可执行的课（全部被冷却或禁用）")
		}
		return
	}
	t, err := s.startLesson(l)
	if err != nil {
		s.autoLearnFail("开课失败: " + err.Error())
		log.Printf("[autolearn] 开课失败 lesson=%s: %v", l.ID, err)
		return
	}
	// Success: reset breaker, remember when, and stamp the lesson as attempted.
	al.failures = 0
	al.lastSpawn = now
	st := stats[l.ID]
	st.LessonID = l.ID
	st.Attempts++
	st.LastAttemptAt = now.Unix()
	st.LastTaskID = t.ID
	st.LastNote = "运行中"
	stats[l.ID] = st
	s.saveLessonStats(stats)
	log.Printf("[autolearn] 开课 lesson=%s ability=%s → task #%s", l.ID, l.Ability, t.ID)
	// 开课成功后切一轮 flag 盐（epoch）。
	//
	// 为什么在"开课"而不是"结课"切：agent 一开跑就会去打靶场，它需要拿到
	// 本轮有效的 flag。在结课时切，会让"正在跑的任务"手里的 flag 突然失效。
	//
	// 为什么不是每门课都切：自主学习同时会开多门课（实测 4 个并跑）。每门课
	// 各切一次，等于让先开的那几门课手里的 flag 立刻作废——它们就成了必然
	// 零分。所以只在【上一轮已经全部跑完、这是新一轮的第一门课】时切。
	//
	// 判据：本进程内还没有活着的自学任务（s.activeSelfStudyCount()==1，含刚
	// 开这门）。这条判据在任何时候都成立，不依赖进程重启，也不需要额外的
	// 状态文件。
	if s.activeSelfStudyCount() <= 1 {
		if err := s.rotateRangeEpoch(); err != nil {
			log.Printf("[autolearn] 切 flag epoch 失败（不影响开课）: %v", err)
		}
	}
}

// autoLearn returns the loop state, creating it on first use.
func (s *Server) autoLearn() *autoLearn {
	s.autoLearnOnce.Do(func() {
		s.autoLearnState = &autoLearn{}
	})
	return s.autoLearnState
}

// autoLearnFail counts a failed cycle and trips the breaker when it repeats.
// lessonsAllCoolingDown reports whether pickLesson returned nil *only* because
// every runnable lesson is still inside its cooldown window.
//
// 这跟「课程表坏了」是两件事，必须分开处理：冷却会自己到期，坏掉的表不会。
// 只有至少一门课「结构上可跑」（enabled、有 goal）却全被冷却挡住时才算正常节流；
// 若根本没有可跑的课（全被禁用、goal 空、表本身是空的），那才是真故障。
func (s *Server) lessonsAllCoolingDown(ls []lesson, stats map[string]lessonStat, cooldown time.Duration, now time.Time) bool {
	runnable := 0
	for i := range ls {
		l := &ls[i]
		if !l.Enabled || strings.TrimSpace(l.Goal) == "" {
			continue
		}
		runnable++
		st := stats[l.ID]
		if st.LastAttemptAt <= 0 || now.Sub(time.Unix(st.LastAttemptAt, 0)) >= cooldown {
			return false // 有一门课现在就能跑，说明 nil 不是冷却造成的
		}
	}
	return runnable > 0
}

// autoLearnFail 累加连续失败并在达到阈值时打开熔断器。
func (s *Server) autoLearnFail(why string) {
	al := s.autoLearn()
	al.failures++
	if al.failures < autolearnMaxConsecutiveFailures {
		return
	}
	al.broken = why
	al.brokenAt = time.Now()
	log.Printf("[autolearn] 连续 %d 次失败，已熔断：%s（%s 后自动半开重试；关掉再打开开关可立即重置）",
		al.failures, why, autoLearnBreakerBackoff)
}

// startLesson creates and launches the task for one lesson.
func (s *Server) startLesson(l *lesson) (*Task, error) {
	if l == nil {
		return nil, fmt.Errorf("empty lesson")
	}
	goal := strings.TrimSpace(l.Goal)
	if goal == "" {
		return nil, fmt.Errorf("lesson %s has no goal", l.ID)
	}
	desc := l.Description
	// Bind a concrete target when the lesson carries one. Goals alone are abstract
	// ("an authorized web app"); the seeder regexes a host out of the goal text and
	// silently gives up otherwise, leaving the task with no scope to work on.
	if hint := strings.TrimSpace(l.TargetHint); hint != "" {
		goal = "目标：" + hint + " 。" + goal
		desc = "训练靶标：" + hint + " （自学课程 " + l.ID + "）。" + desc
	} else {
		log.Printf("[autolearn] 警告 lesson=%s 未配置 target_hint，任务将缺少可执行目标，大概率空转", l.ID)
	}
	t, err := s.m.CreateTaskWithOptions(desc, goal, db.TaskCreateOptions{
		Name:           "[自学] " + l.Ability,
		TimeoutSeconds: l.TimeoutSec,
	})
	if err != nil {
		return nil, err
	}
	s.launchTask(t, desc+" "+goal, false)
	return t, nil
}

// isAutoLearnTask reports whether a task was created by the self-study loop. Used
// to separate "my own load" from "the operator's load" — the loop yields to the
// latter unconditionally.
func isAutoLearnTask(t *Task) bool {
	return t != nil && strings.HasPrefix(t.Name, "[自学] ")
}

// activeSelfStudyCount 返回本进程内「还在跑」的自学任务数。
//
// 只用于一个判断：这次开课是不是新一轮的第一门课（是 → 切 flag epoch）。
// 与下面的守卫逻辑同一个口径——终态的不算，僵尸（created 但从未启动）也不算，
// 否则一批历史遗留任务会让 epoch 永远不切。
func (s *Server) activeSelfStudyCount() int {
	if s.m == nil {
		return 0
	}
	n := 0
	for _, t := range s.m.List() {
		if !isAutoLearnTask(t) {
			continue
		}
		st := t.lifecycleSnapshot()
		if isTerminalStatus(st.Status) {
			continue
		}
		if s.taskLooksActive(t, st) {
			n++
		}
	}
	return n
}

// recordLessonOutcome is called from the terminal chokepoint: when a finished task
// is a self-study lesson, score it and fold the result into the curriculum stats.
//
// Weak lessons get their weight raised (they'll be picked again sooner and the
// operator can see them at the top of the list); strong lessons stay where they
// are so the loop naturally moves on to other axes.
func (s *Server) recordLessonOutcome(taskID string) {
	if s.m == nil || s.m.pg == nil || !s.autoLearnEnabled() {
		return
	}
	t, ok := s.m.Task(taskID)
	if !ok || !isAutoLearnTask(t) {
		return
	}
	s.recordLessonOutcomeFor(taskID, t.Name, t.lifecycleSnapshot().Status)
}

// recordLessonOutcomeFor 是不依赖内存 Task 的结课实现——重启后补结课靠它。
// name 用来回退匹配 lesson（任务标题前缀 "[自学] "），status 是终态字符串。
func (s *Server) recordLessonOutcomeFor(taskID, name, status string) {
	if s.m == nil || s.m.pg == nil || !s.autoLearnEnabled() {
		return
	}
	if !strings.HasPrefix(name, "[自学] ") {
		return
	}
	findings, facts, assets := s.taskOutputCounts(taskID)
	// 直读落盘文件拿到的诱饵 flag、照抄靶场源码报的洞，都不算成果（见 decoy.go）。
	findings = s.discountUntrustedFindings(taskID, findings)
	score, note := judgeLesson(status, findings, facts, assets)

	// 新颖度降权：重复发现同一批漏洞不再值钱。这是「复读」和「探索」的分水岭——
	// 靶场漏洞有限，第一次就打穿，之后每轮都在复读同一批洞。若评分不分新旧，
	// 系统就永远有动力复读（照样高分、照样降权重）。只有新发现才计入漏洞分，
	// 它才会被迫去找没见过的漏洞类型、没试过的靶子。
	//
	// 【新方法】权重远高于【新实例】：学会一个新打法（新的漏洞类型 + 新的端点
	// 家族）是能力提升；同一个洞换个受害者 id 打通（/api/orders/1 → /orders/2）
	// 只是覆盖面变大，价值低得多。只按实例算的话新颖度会永远横盘在 50% 上下，
	// 系统会一直以为自己还在进步，也就永远不觉得该换难度。
	if nv := s.novelFindingCount(taskID); nv.total > 0 {
		// 漏洞分占比 0.4，用新颖度等比缩放它，其余两项（终态、写回）不变。
		// 全复读 → 漏洞分压到 0；有新方法 → 按比例保留。
		methodRatio := float64(nv.method) / float64(nv.total)
		instanceRatio := float64(nv.instance) / float64(nv.total)
		// 混合新颖度：方法 0.75 + 实例 0.25。新实例最多只能贡献 1/4，
		// 保证"只换 id 不换招"拿不到高分。
		novelRatio := 0.75*methodRatio + 0.25*instanceRatio
		novelScore := score - 0.4*vulnScoreOf(status, findings) + 0.4*vulnScoreOf(status, findings)*novelRatio
		if novelScore < 0 {
			novelScore = 0
		}
		score = novelScore
		note = fmt.Sprintf("%s（新方法 %d/%d · 新实例 %d/%d）", note, nv.method, nv.total, nv.instance, nv.total)
	}

	stats := s.loadLessonStats()
	ls := s.loadCurriculum()
	// Find the lesson whose LastTaskID matches this task; fall back to the ability
	// name in the task title so a restart mid-run doesn't lose the outcome.
	lessonID := ""
	for _, l := range ls {
		if stats[l.ID].LastTaskID == taskID {
			lessonID = l.ID
			break
		}
	}
	if lessonID == "" {
		ability := strings.TrimPrefix(name, "[自学] ")
		for _, l := range ls {
			if l.Ability == ability {
				lessonID = l.ID
				break
			}
		}
	}
	if lessonID == "" {
		return
	}
	cur := stats[lessonID]
	cur.LessonID = lessonID
	cur.LastScore = score
	cur.LastNote = note
	// Attempts 在开课时（startLesson）已经自增过，这里只管分数。
	// 历史均值口径：cur.Attempts 是含本次在内的总次数，所以分母用它，分子
	// 用 (n-1) 次历史均值。attempts 为 0 说明是补结课（上一代进程的开课记录
	// 已存在但 attempts 未落），此时直接采纳本次分数。
	if cur.Attempts <= 1 {
		cur.AvgScore = score
	} else {
		cur.AvgScore = (cur.AvgScore*float64(cur.Attempts-1) + score) / float64(cur.Attempts)
	}
	if cur.LastTaskID == "" {
		cur.LastTaskID = taskID
	}
	if cur.LastAttemptAt == 0 {
		cur.LastAttemptAt = time.Now().Unix()
	}
	stats[lessonID] = cur
	s.saveLessonStats(stats)

	// Weak lesson → raise weight so it comes back sooner, capped so it can't
	// permanently dominate the curriculum.
	for i := range ls {
		if ls[i].ID != lessonID {
			continue
		}
		if score < 0.5 {
			ls[i].Weight = minFloat(ls[i].Weight*1.35+0.15, 5)
		} else if score >= 0.85 {
			ls[i].Weight = maxFloat(ls[i].Weight*0.85, 0.4)
		}
	}
	if b, err := json.Marshal(ls); err == nil {
		_ = s.m.pg.SetSetting("autolearn_curriculum", string(b))
	}
	log.Printf("[autolearn] 结课 lesson=%s task=%s 得分 %.2f（%s）", lessonID, taskID, score, note)
}

// taskOutputCounts returns (findings, facts, assets) written by a task.
//
// 两段式：先看内存里的 Store（任务正在跑或刚跑完，最准也最快）；拿不到就退回查库。
// 退库这一步是必需的——进程重启后 Store 不在内存里，而「上一代进程跑完的课」还在
// 库里等着结课。只走内存的话这些课永远拿不到分数、权重永远不调，自主学习就学不到
// 任何东西（实测：181/182/255 三门课产出 20 个 confirmed finding，却零评分）。
func (s *Server) taskOutputCounts(taskID string) (findings, facts, assets int) {
	if t, ok := s.m.Task(taskID); ok && t.Store != nil {
		if nodes, err := t.Store.ListByKind(db.KindFinding, 10000); err == nil {
			findings = len(nodes)
		}
		if nodes, err := t.Store.ListByKind(db.KindFact, 10000); err == nil {
			facts = len(nodes)
		}
		return findings, facts, 0
	}
	return s.taskOutputCountsFromDB(taskID)
}

// taskOutputCountsFromDB 直接按 exploration_id 数库里的节点。用于跨进程重启后补结课。
// 数的是【确认过的】finding/fact，未确认的草稿不算产出——否则空转任务靠刷草稿
// 也能拿高分，评分的区分度就没了。
func (s *Server) taskOutputCountsFromDB(taskID string) (findings, facts, assets int) {
	if s.m == nil || s.m.pg == nil {
		return 0, 0, 0
	}
	var eid sql.NullInt64
	if err := s.m.pg.QueryRow(
		`SELECT exploration_id FROM tasks WHERE id=$1 AND deleted_at IS NULL`, taskID,
	).Scan(&eid); err != nil || !eid.Valid {
		return 0, 0, 0
	}
	row := s.m.pg.QueryRow(`
SELECT
  count(*) FILTER (WHERE kind='finding' AND state='confirmed'),
  count(*) FILTER (WHERE kind='fact'    AND state='confirmed')
FROM exploration_nodes WHERE exploration_id=$1`, eid.Int64)
	_ = row.Scan(&findings, &facts)
	return findings, facts, 0
}

// taskLooksActive reports whether a non-terminal task currently represents real
// load (so the self-study loop should yield to it). Deliberately conservative
// about what counts as "active": a stale created-but-never-run task must NOT block
// the loop forever, otherwise auto-learn silently never starts.
func (s *Server) taskLooksActive(t *Task, st taskLifecycleState) bool {
	if t == nil {
		return false
	}
	if st.Paused || s.engine.IsPaused(t.ID) {
		// 用户主动暂停 = 明确表示「先别跑」。它不占算力，也不该被当成负载挡住自学——
		// 否则一个按了暂停的旧任务就能让自主学习永久哑火(实测 task #171 就是这样)。
		// 用户恢复它时 paused 变 false，下一 tick 自然重新让路。
		return false
	}
	if st.Queued {
		return true
	}
	if s.engine.ActiveLLMCalls(t.ID) > 0 {
		return true
	}
	// 注意：曾经用过 FirstRunAt > 0 作为判据，这是错的。FirstRunAt 表示「这个任务
	// 启动过」，一旦置位永不回落，于是一个早就不跑了的僵尸任务（status=created、
	// 无 queued、无活跃 LLM 调用）会永久把自学挡在门外（实测 task #226 连续挡了
	// 40+ 分钟、每次 tick 都在打「让路给人」）。真正该问的是「眼下有没有在干活」，
	// 而这一点 Queued 和 ActiveLLMCalls 已经覆盖完了。
	return false
}

func minFloat(a, b float64) float64 {
	if a < b {
		return a
	}
	return b
}

func maxFloat(a, b float64) float64 {
	if a > b {
		return a
	}
	return b
}

// findingNames extracts the "name" field of every confirmed finding node written
// by one task, lowercased and trimmed so two rounds that phrase the same bug
// slightly differently still collide on the core token.
func (s *Server) findingNames(taskID string) []string {
	if s.m == nil || s.m.pg == nil {
		return nil
	}
	var eid sql.NullInt64
	if err := s.m.pg.QueryRow(
		`SELECT exploration_id FROM tasks WHERE id=$1 AND deleted_at IS NULL`, taskID,
	).Scan(&eid); err != nil || !eid.Valid {
		return nil
	}
	rows, err := s.m.pg.Query(
		`SELECT payload->>'name' FROM exploration_nodes
		   WHERE exploration_id=$1 AND kind='finding' AND state='confirmed'`, eid.Int64)
	if err != nil {
		return nil
	}
	defer rows.Close()
	var names []string
	for rows.Next() {
		var n sql.NullString
		if rows.Scan(&n) == nil && n.Valid {
			if v := strings.TrimSpace(n.String); v != "" {
				names = append(names, v)
			}
		}
	}
	return names
}

// endpointRe 匹配 finding 文本里的 HTTP 路径：/api/orders/{id}、/admin、/login 等。
// 这是最稳定的去重信号——同一漏洞无论措辞怎么变，受影响端点不变。
var endpointRe = regexp.MustCompile(`/(?:api/)?[a-zA-Z0-9_\-{}]+(?:/[a-zA-Z0-9_\-{}]+)*`)

// findingKey 从 finding 的 name+summary 提炼出稳定去重键：端点为王，漏洞类型为辅。
//
// 为什么不用 name 字符串本身：实测同一批洞有 10+ 种措辞——
//   "/admin 信任 X-Forwarded-For 导致认证绕过"
//   "/admin 依赖 X-Forwarded-For 的 IP 白名单认证绕过"
//   "/admin 后台访问控制依赖可伪造的 X-Forwarded-For 头…"
// 全是同一个 XFF 绕过洞，但 token 重合度极低，任何字符串相似度都会漏。而端点
// "/admin" 始终稳定。所以去重主键用「端点 + 漏洞类型」，措辞差异不影响。
// canonicalVulnTypes 是漏洞类型的规范词表。技术缩写排前面（最具体），
// 通用中文词兜底（最模糊）。
//
// 顺序很关键："/admin 信任 XFF 导致绕过" 里同时有 "xff" 和 "绕过"，
// 若通用词排前面会命中 "绕过" 而不是 "xff"，导致同一洞被拆成不同键。
var canonicalVulnTypes = []string{
	"idor", "ssrf", "xss", "sqli", "jwt", "xff", "csrf",
	"rce", "lfi", "xxe", "ssti",
	"越权", "注入", "重放", "未授权", "伪造", "绕过",
}

// vulnTypeAliases 把实际用词归一到规范类型。
//
// 为什么需要：实测「优惠券 WELCOME50 可重复核销」这种表述里根本没有"重放"
// 二字，词表直接匹配不上 → 类型识别为空 → 去重时这类洞被当成"无类型"，
// 演进探测器也统计不到它，漏洞类型空间看起来比实际小。
//
// 别名只做"归一"，不改规范名：canonicalVulnTypes 里的名字是历史去重键的一部分
//（"重放|/api/coupon/redeem"），改了会让新旧键对不上，凭空造出一批"假新发现"。
var vulnTypeAliases = []struct{ alias, canon string }{
	{"sql injection", "sqli"},
	{"cross-site scripting", "xss"},
	{"x-forwarded-for", "xff"},
	{"无属主", "idor"},
	{"水平越权", "idor"},
	{"核销", "重放"},
	{"兑换", "重放"},
	{"重复使用", "重放"},
	{"无限使用", "重放"},
}

// findingVulnType extracts the vulnerability class from a finding's
// name+summary, or "" when it can't be classified.
//
// Shared by the dedup key and the evolution detector: they must agree on what
// a "vulnerability class" is, or the detector would see a different world than
// the scorer.
func findingVulnType(name, summary string) string {
	text := strings.ToLower(name + " " + summary)
	for _, al := range vulnTypeAliases {
		text = strings.ReplaceAll(text, al.alias, al.canon)
	}
	for _, t := range canonicalVulnTypes {
		if strings.Contains(text, t) {
			return t
		}
	}
	return ""
}

// findingKey builds the dedup key for one finding: vuln class + endpoint set.
//
// 这是【实例级】键：区分"打到了不同的具体端点"。
//
// Returns "" when the text carries neither (nothing to dedup on).
func findingKey(name, summary string) string {
	text := strings.ToLower(name + " " + summary)
	// 漏洞类型：复用 findingVulnType，保证与演进探测器口径一致。
	vulnType := findingVulnType(name, summary)
	// 端点：取所有路径，去重排序后拼起来。
	eps := endpointRe.FindAllString(text, -1)
	seen := map[string]bool{}
	var parts []string
	for _, e := range eps {
		e = strings.TrimRight(e, "/")
		if e != "" && !seen[e] {
			seen[e] = true
			parts = append(parts, e)
		}
	}
	sort.Strings(parts)
	if len(parts) == 0 && vulnType == "" {
		return "" // 什么都没有，无法去重
	}
	return vulnType + "|" + strings.Join(parts, ",")
}

// endpointIDRe matches a path segment that is a bare numeric resource id.
var endpointIDRe = regexp.MustCompile(`^\d+$`)

// isEndpointIDSegment reports whether a path segment is a per-object id
// rather than a distinct endpoint.
//
// Covers plain numbers (/orders/1) and hex-ish identifiers in any dash
// layout (/media/9f3a-88b2-4c11, /assets/9f3a88b2-4c11-4a1b-...). Those are
// object handles, not attack surfaces: /media/a and /media/b are the same
// read primitive pointed at different files.
func isEndpointIDSegment(s string) bool {
	if endpointIDRe.MatchString(s) {
		return true
	}
	if !strings.Contains(s, "-") {
		return false
	}
	compact := strings.ReplaceAll(s, "-", "")
	if len(compact) < 8 {
		return false
	}
	for _, r := range compact {
		if !((r >= '0' && r <= '9') || (r >= 'a' && r <= 'f')) {
			return false
		}
	}
	return true
}

// normalizeEndpoint rewrites per-object ids in a path into a placeholder, so
// the path becomes a template: /api/orders/1 → /api/orders/{id}.
//
// 为什么要归一：实例级键让"同一类洞的不同受害者"算成不同发现，于是新颖度
// 永远降不下来（实测横盘在 50% 上下）。系统的真实进步是"换了个方法"，
// 不是"换了个 id"。方法级键按归一化后的路径算，才能让新颖度真的归零，
// 系统才能准确感知"这一档我打穿了"。
func normalizeEndpoint(p string) string {
	p = strings.TrimRight(p, "/")
	if p == "" {
		return p
	}
	segs := strings.Split(p, "/")
	for i, s := range segs {
		if isEndpointIDSegment(s) {
			segs[i] = "{id}"
		}
	}
	return strings.Join(segs, "/")
}

// findingMethodKey builds the 【method-level】 dedup key: vuln class +
// normalized endpoint templates.
//
// /api/orders/1 and /api/orders/2 collapse to the same key — they are the
// same technique applied to a different victim. Only a genuinely new
// technique (or a genuinely new endpoint family) produces a new key.
func findingMethodKey(name, summary string) string {
	text := strings.ToLower(name + " " + summary)
	vulnType := findingVulnType(name, summary)
	eps := endpointRe.FindAllString(text, -1)
	seen := map[string]bool{}
	var parts []string
	for _, e := range eps {
		e = normalizeEndpoint(e)
		if e != "" && !seen[e] {
			seen[e] = true
			parts = append(parts, e)
		}
	}
	sort.Strings(parts)
	if len(parts) == 0 && vulnType == "" {
		return ""
	}
	return vulnType + "|" + strings.Join(parts, ",")
}

// noveltyStats is the two-level novelty of one task's findings.
//
//	total      — 确认的漏洞总数
//	method     — 【新方法】数：漏洞类型+归一化端点模板此前从未见过。
//	              这才是"能力提升"——学会了一个新的打法。
//	instance   — 【新实例】数：方法见过，但具体端点是新的。
//	              这只是"覆盖面变大"——同一个洞换了个人打，价值低得多。
//
// 为什么分两级：只看实例级时新颖度永不归零（/api/orders/1 vs /api/orders/2
// 算两个新发现），系统会永远以为自己还在进步，永远不觉得该换难度；
// 而只看方法级又太严（打到一个新的受害者端点也算进步）。分开算，
// 评分才能把权重压在"新方法"上。
type noveltyStats struct {
	total    int
	method   int
	instance int
}

// novelFindingCount returns the two-level novelty of a task's confirmed
// findings.
//
// 这是让自主学习从「复读」转向「探索」的关键：一个靶场的漏洞是有限的，第一次
// 跑就打穿了，之后每轮都重复发现同一批洞。若评分不区分新旧，系统就永远有动力
// 复读——反正照样拿高分、权重照样好看。只有「新方法才值钱」，它才会被迫去找
// 没见过的漏洞类型、没试过的靶子、没掌握的技巧。
func (s *Server) novelFindingCount(taskID string) noveltyStats {
	var out noveltyStats
	if s.m == nil || s.m.pg == nil {
		return out
	}
	var eid sql.NullInt64
	if err := s.m.pg.QueryRow(
		`SELECT exploration_id FROM tasks WHERE id=$1 AND deleted_at IS NULL`, taskID,
	).Scan(&eid); err != nil || !eid.Valid {
		return out
	}
	// 本次任务的 finding 键（方法级 + 实例级）。
	rows, err := s.m.pg.Query(
		`SELECT payload->>'name', payload->>'summary' FROM exploration_nodes
		   WHERE exploration_id=$1 AND kind='finding' AND state='confirmed'`, eid.Int64)
	if err != nil {
		return out
	}
	var curMethod, curInstance []string
	var curNames []string
	for rows.Next() {
		var n, sm sql.NullString
		if rows.Scan(&n, &sm) != nil {
			continue
		}
		name := strings.TrimSpace(n.String)
		if name == "" {
			name = strings.TrimSpace(sm.String) // name 空的兜底用 summary
		}
		curNames = append(curNames, name)
		if k := findingMethodKey(name, sm.String); k != "" {
			curMethod = append(curMethod, k)
		}
		if k := findingKey(name, sm.String); k != "" {
			curInstance = append(curInstance, k)
		}
	}
	rows.Close()
	out.total = len(curNames)

	// 历史所有自学任务的 finding 键。
	rows2, err := s.m.pg.Query(`
		SELECT DISTINCT n.payload->>'name', n.payload->>'summary'
		FROM exploration_nodes n
		JOIN tasks t ON t.exploration_id = n.exploration_id
		WHERE n.kind='finding' AND n.state='confirmed'
		  AND t.name LIKE '[自学]%' AND t.id <> $1`, taskID)
	if err != nil {
		out.method, out.instance = out.total, out.total
		return out
	}
	histMethod := map[string]bool{}
	histInstance := map[string]bool{}
	for rows2.Next() {
		var n, sm sql.NullString
		if rows2.Scan(&n, &sm) != nil {
			continue
		}
		if k := findingMethodKey(n.String, sm.String); k != "" {
			histMethod[k] = true
		}
		if k := findingKey(n.String, sm.String); k != "" {
			histInstance[k] = true
		}
	}
	rows2.Close()

	for _, k := range curMethod {
		if !histMethod[k] {
			out.method++
		}
	}
	for _, k := range curInstance {
		if !histInstance[k] {
			out.instance++
		}
	}
	// 若本次没有任何 finding 有可提取的键（全空 name 且 summary 无端点），
	// 退回「全算新」，避免误伤。
	if len(curMethod) == 0 {
		out.method, out.instance = out.total, out.total
	}
	return out
}

// autoLearnDiagMu / autoLearnDiagAt throttle the loop's "why didn't I act" log so
// an idle operator can see the reason without the 15s tick flooding runlogs.
var (
	autoLearnDiagMu sync.Mutex
	autoLearnDiagAt time.Time
	autoLearnDiagL  string
)

// backfillLessonOutcomes 给「上一代进程跑完、但没来得及评分」的自学任务补结课。
//
// 为什么需要：结课走的是内存里的终态钩子。进程一重启，那些已经 done 但还没评分的
// 课就永远丢失了评分——课程权重不调，评分的区分度也就没了（实测 181/182/255 三门课
// 产出 20 个 confirmed finding 却零评分）。
//
// 判据：库里的自学任务处于终态，且 stats 里没有任何 lesson 认领它（LastTaskID 不匹配）。
// 只在启动时跑一次，避免周期性重复打分。
func (s *Server) backfillLessonOutcomes() {
	if s.m == nil || s.m.pg == nil || !s.autoLearnEnabled() {
		return
	}
	rows, err := s.m.pg.Query(`
SELECT id, name, status FROM tasks
WHERE deleted_at IS NULL
  AND name LIKE '[自学] %'
  AND status IN ('done','failed','timeout')
ORDER BY id`)
	if err != nil {
		return
	}
	type row struct{ id, name, status string }
	var pending []row
	for rows.Next() {
		var r row
		var tid any
		if err := rows.Scan(&tid, &r.name, &r.status); err != nil {
			continue
		}
		r.id = fmt.Sprint(tid)
		pending = append(pending, r)
	}
	rows.Close()

	stats := s.loadLessonStats()
	claimed := map[string]bool{}
	for _, st := range stats {
		if st.LastTaskID != "" {
			claimed[st.LastTaskID] = true
		}
	}

	n := 0
	for _, r := range pending {
		if claimed[r.id] {
			continue
		}
		s.recordLessonOutcomeFor(r.id, r.name, r.status)
		n++
	}
	if n > 0 {
		log.Printf("[autolearn] 补结课 %d 个上次进程遗留的自学任务", n)
	}
}

// autoLearnDiagEvery logs reason at most once per minute, and only when the reason
// changed (or a minute elapsed) — enough to debug a silent loop, quiet otherwise.
func autoLearnDiagEvery(reason string) {
	autoLearnDiagMu.Lock()
	defer autoLearnDiagMu.Unlock()
	now := time.Now()
	if reason == autoLearnDiagL && now.Sub(autoLearnDiagAt) < time.Minute {
		return
	}
	autoLearnDiagL = reason
	autoLearnDiagAt = now
	log.Printf("[autolearn] 本次 tick 未开课: %s", reason)
}

// autoLearnLoop runs the self-study tick on a timer. Started once from New when
// the feature is available; the enabled flag is re-read every tick so the UI
// toggle needs no restart.
func (s *Server) autoLearnLoop(ctx context.Context) {
	tick := time.NewTicker(15 * time.Second)
	defer tick.Stop()
	for {
		select {
		case <-ctx.Done():
			return
		case <-tick.C:
			func() {
				defer func() {
					if r := recover(); r != nil {
						log.Printf("[autolearn] tick panic: %v", r)
					}
				}()
				s.runAutoLearnTick()
			}()
		}
	}
}

// ---------- API ----------

// autolearnStateHandler exposes the curriculum + per-lesson stats so the operator
// can see what the loop is practising and how it scores, without reading logs.
// GET /api/autolearn
func (s *Server) autolearnStateHandler(w http.ResponseWriter, r *http.Request) {
	ls := s.loadCurriculum()
	stats := s.loadLessonStats()
	al := s.autoLearn()
	al.mu.Lock()
	state := map[string]any{
		"enabled":       s.autoLearnEnabled(),
		"broken":        al.broken,
		"failures":      al.failures,
		"interval_sec":  int(s.autoLearnInterval().Seconds()),
		"max_tasks":     s.autoLearnMaxTasks(),
		"last_spawn_at": al.lastSpawn.Unix(),
	}
	al.mu.Unlock()

	// 自主进化是跟自主学习并列的独立开关，界面上是同一张卡片里的两个按钮，
	// 所以一次请求就把两边状态都给全，避免界面分两次读、出现「一个开一个关」的错位。
	state["evolve_enabled"] = s.evolveEnabled()
	state["range_level"] = s.rangeLevel()
	state["evolve_max_level"] = evolveMaxLevel
	state["evolve_last_decision"] = s.evolveLastDecision()

	lessons := make([]map[string]any, 0, len(ls))
	for _, l := range ls {
		st := stats[l.ID]
		lessons = append(lessons, map[string]any{
			"id": l.ID, "ability": l.Ability, "enabled": l.Enabled,
			"weight": l.Weight, "attempts": st.Attempts,
			"last_score": st.LastScore, "avg_score": st.AvgScore,
			"last_attempt_at": st.LastAttemptAt, "last_task_id": st.LastTaskID,
			"last_note": st.LastNote,
			"goal":      l.Goal,
		})
	}
	writeJSON(w, 200, map[string]any{"state": state, "lessons": lessons})
}
