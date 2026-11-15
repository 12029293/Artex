package server

// 进化决策器（evolve）：把「复读」的观察转成「升级」的行动。
//
// 背景：系统已经有完整的复盘能力（mission_learning.go 的 reviewMission 会记录
// 201 条 lesson，甚至自己写下「同靶场第 5 轮重打：技术零新增」），但复盘只【记录】
// 不【行动】。结果就是：算力花不完，却被同一批漏洞反复消耗，能力原地踏步。
//
// 这个模块补上缺失的「行动」环节。它的输入是自主学习的历史战绩，输出是几个
// 窄、可逆、可解释的进化动作：
//
//  1. 检测「连续 N 轮技术零新增」（新颖度持续为零）→ 判定为复读；
//  2. 复读确认后，把内置靶场升一档难度（RANGE_LEVEL 1→2→3），让同一类漏洞
//     换成更难打的变体——这是「算力换能力」的真正来源：不是重复打同一个洞，
//     而是打同一类洞的更难版本。
//
// 设计纪律（沿用 autolearn_health.go 的同一套）：
//   - 只读 + 窄动作，不改课程表、不动任务状态、不生成代码；
//   - 升级必须可逆（难度可降回），且带日志；
//   - 不制造噪声：只在确实确认复读时才动。

import (
	"context"
	"database/sql"
	"encoding/json"
	"fmt"
	"log"
	"os"
	"path/filepath"
	"sort"
	"strconv"
	"strings"
	"sync"
	"time"
)

const (
	// evolveCheckEvery 是进化决策器的检查周期。够慢，不抢业务；够快，能及时止损。
	evolveCheckEvery = 15 * time.Minute
	// evolveRangeSetting 记录当前靶场难度级别，落在 settings 表。
	evolveRangeLevelKey = "autolearn_range_level"
	// evolveMaxLevel 是靶场难度上限。L1-L3 收紧同一批洞，L4/L5 引入【新漏洞
	// 类型】（路径穿越/命令注入/XXE/SSTI）—— 这正是「难度维度扩展」：
	// 光把同一批洞调难，类型空间很快饱和就没事可做了，换一批新原语才能
	// 继续长出「没见过的漏洞类型」，evolve 的判据也才重新被打开。
	evolveMaxLevel = 5
	// evolveWindow 是判定时看多少个最近轮次。
	evolveWindow = 5
	// evolveMinTypes 是「这个靶场的漏洞类型空间已经打开到多少种」的下限。
	// 低于它说明还只是在浅水里探，不该升档——换了难度也打不出新东西。
	evolveMinTypes = 3
	// evolveMinFindings 是最近窗口至少要产出多少个 finding 才算数。
	// 太少（1-2 个）可能只是这轮任务跑砸了，不代表靶场被打穿。
	evolveMinFindings = 5
	// evolveCooldownTasks 是两次升档之间至少要再跑多少个自学任务。
	// 没有它会跳级：L1 的漏洞【类型】和 L2 完全一样（IDOR/JWT/XFF/SSRF/重放），
	// 升到 L2 后类型维度立刻又饱和 → 15 分钟内直接跳到 L3，中间那档白给。
	// 每一档都得认真打一遍，才谈得上一档比一档难。
	evolveCooldownTasks = 8
	// evolveLastEscalationKey 记录上次升档时已完成的自学任务总数，用于算冷却。
	evolveLastEscalationKey = "autolearn_last_escalation_tasks"
	// evolveEnabledKey 是「自主进化」的独立开关，落在 settings 表。
	//
	// 为什么必须独立于 autolearn_enabled：原来 evolveTick 只跟着自主学习开关走，
	// 等于「开了自主学习就永远开着进化」。自主进化的动作是【改靶场难度】——
	// 它会让正在跑的自学任务对着新难度的靶子重新摸索，这件事必须能被人单独关掉，
	// 而不被迫连自主学习一起停（反之亦然：想留进化、暂时停开课时也做得到）。
	//
	// 默认值取 false（关）：升档会改变靶场契约，属于「会改变行为」的动作，
	// 让操作者在界面上显式按开才生效，而不是升级后静默开始自己升档。
	evolveEnabledKey = "evolve_enabled"
)

// evolveState 是进化决策器的运行态。
type evolveState struct {
	mu           sync.Mutex
	lastCheck    time.Time
	lastDecision string // 最近一次决策的人话描述，供心跳/UI 展示
}

func (s *Server) evolveStateOf() *evolveState {
	s.evolveOnce.Do(func() {
		s.evolve = &evolveState{}
	})
	return s.evolve
}

// evolveEnabled reports whether the evolution decision maker may act.
//
// 每次 tick 都重新读库，所以界面上的开关点下去立刻生效，不需要重启。
// 读库失败/未配置时返回 false（默认关闭）：一个「改不了靶场难度就默认不动」
// 的失败方向是安全的，反过来（读失败当开启、开始自己升档）会静默改变靶场契约。
func (s *Server) evolveEnabled() bool {
	if s.m == nil || s.m.pg == nil {
		return false
	}
	return s.m.pg.GetBool(evolveEnabledKey, false)
}

// setEvolveEnabled persists the evolution master switch.
func (s *Server) setEvolveEnabled(on bool) error {
	if s.m == nil || s.m.pg == nil {
		return fmt.Errorf("存储不可用")
	}
	return s.m.pg.SetBool(evolveEnabledKey, on)
}

// evolveLastDecision returns the most recent human-readable decision reason,
// for the settings/UI payload. Locked read: evolveTick writes it from a
// background goroutine while HTTP handlers read it.
func (s *Server) evolveLastDecision() string {
	st := s.evolveStateOf()
	st.mu.Lock()
	defer st.mu.Unlock()
	return st.lastDecision
}

// rangeLevel 返回当前靶场难度级别（1..evolveMaxLevel，默认 1）。
func (s *Server) rangeLevel() int {
	if s.m == nil || s.m.pg == nil {
		return 1
	}
	v, ok, err := s.m.pg.GetSetting(evolveRangeLevelKey)
	if err != nil || !ok {
		return 1
	}
	n := atoiSafe(v)
	if n < 1 || n > evolveMaxLevel {
		return 1
	}
	return n
}

// clampRangeLevel 把难度夹回 1..evolveMaxLevel。纯函数，供 setRangeLevel 和测试复用。
func clampRangeLevel(n int) int {
	if n < 1 {
		return 1
	}
	if n > evolveMaxLevel {
		return evolveMaxLevel
	}
	return n
}

// rangeStateFile returns the path of the file that carries the range
// difficulty to the range process.
//
// It is a FILE, not an HTTP endpoint, on purpose.
//
// 实测事故：原来用的是 `POST /__level` 管理端点。那等于把管理接口挂到了攻击
// 面上——agent 通过 SSRF 读到靶场源码后发现了这个端点，几百次尝试调用它来改
// 难度，把靶场在 L1/L2/L3 之间来回乱改。难度机制当场失效，而 agent 还以为
// 自己发现了新东西（它确实"发现"了，只是发现的是自己的后门）。
//
// 文件通道没这个洞：agent 能用 file:// 读文件，却读不出该怎么写；而且难度本
// 来就是它该被动的变量，不该由被测方来调。靶场每个请求读一次这个文件
// （带 mtime 缓存），切换立即生效、不用重启进程。
func (s *Server) rangeStateFile() string {
	dir := ""
	if s.m != nil {
		dir = s.m.dir
	}
	if strings.TrimSpace(dir) == "" {
		dir = "data"
	}
	return filepath.Join(dir, "range_level.txt")
}

// writeRangeLevel writes the difficulty to the shared state file.
func (s *Server) writeRangeLevel(n int) error {
	path := s.rangeStateFile()
	if err := os.MkdirAll(filepath.Dir(path), 0o755); err != nil {
		return err
	}
	return os.WriteFile(path, []byte(strconv.Itoa(n)), 0o644)
}

// setRangeLevel persists the range difficulty and pushes it to the range
// process.
//
// 两个落点缺一不可：
//   - settings 表：evolve 下次判定时能读到「已经升到几档」，避免重复升档；
//   - 难度文件：真正改变靶场的攻击路径（flag 重算、端点隐藏、校验收紧）。
//
// 写文件失败只记日志、不阻塞决策：下一轮 evolve 会重读 settings 里的难度，
// 若靶场仍停留在旧难度，会有「复读依旧」的信号再次触发，但不会重复升档
// （lvl 已达上限会停下）。
func (s *Server) setRangeLevel(n int) {
	n = clampRangeLevel(n)
	if s.m != nil && s.m.pg != nil {
		_ = s.m.pg.SetSetting(evolveRangeLevelKey, strconv.Itoa(n))
	}
	log.Printf("[evolve] 靶场难度 → L%d", n)

	if err := s.writeRangeLevel(n); err != nil {
		log.Printf("[evolve] 写难度文件失败（靶场可能仍停留在旧难度）: %v", err)
		return
	}
	log.Printf("[evolve] 靶场难度已推送（L%d）", n)

	// 难度变了，「按难度解锁」的课程要跟着开/关。
	// 不立刻同步的话，靶场已经是 L4 了但课程还关着 → 新端点没人打，
	// 类型空间照样饱和，evolve 的判据也就白搭。
	ls := s.loadCurriculum()
	if s.syncLevelLessons(ls, n) {
		if b, err := json.Marshal(ls); err == nil {
			_ = s.m.pg.SetSetting("autolearn_curriculum", string(b))
		}
	}
}

// recentTypeStats returns, over the last `rounds` finished self-study tasks:
//   - total findings seen in that window
//   - the SET of vulnerability classes found in that window
//   - the SET of vulnerability classes found in ALL EARLIER self-study tasks
//     (the window itself excluded)
//
// The third set is the baseline. Comparing against ALL history rather than a
// second adjacent window matters: an adjacent window is too small a sample —
// measured against 5 earlier rounds, "ssrf"/"xff"/"重放" all looked newly
// opened simply because the earlier window happened to contain only 3 classes.
//
// The comparison is deliberately at the CLASS level, not the endpoint level.
// Endpoint-level novelty never decays to zero (/api/orders/1 vs /api/orders/2
// vs /api/orders/{id} are all "new"), but the set of vulnerability CLASSES a
// range exposes is finite — once the system has found every class the range
// teaches, that class set stops growing, and that is the real signal that the
// range has been mined out.
func (s *Server) recentTypeStats(rounds int) (total int, recent, earlier map[string]bool) {
	recent = map[string]bool{}
	earlier = map[string]bool{}
	if s.m == nil || s.m.pg == nil {
		return 0, recent, earlier
	}
	rows, err := s.m.pg.Query(`
		SELECT id FROM tasks
		WHERE name LIKE '[自学]%' AND status IN ('done','failed','timeout','exhausted','blocked','partial')
		ORDER BY id DESC LIMIT $1`, rounds*2)
	if err != nil {
		return 0, recent, earlier
	}
	var ids []string
	for rows.Next() {
		var id string
		if rows.Scan(&id) == nil {
			ids = append(ids, id)
		}
	}
	rows.Close()
	// newest window → recent; older window → earlier
	for i, id := range ids {
		types, n := s.taskFindingTypes(id)
		if i < rounds {
			for t := range types {
				recent[t] = true
			}
			total += n
		} else {
			for t := range types {
				earlier[t] = true
			}
		}
	}
	// Pull in every OTHER self-study task so the baseline is the whole history.
	rows2, err := s.m.pg.Query(`
		SELECT id FROM tasks
		WHERE name LIKE '[自学]%'
		  AND status IN ('done','failed','timeout','exhausted','blocked','partial')
		  AND id <> ALL($1)`, stringSliceToAny(ids))
	if err == nil {
		for rows2.Next() {
			var id string
			if rows2.Scan(&id) != nil {
				continue
			}
			types, _ := s.taskFindingTypes(id)
			for t := range types {
				earlier[t] = true
			}
		}
		rows2.Close()
	}
	return total, recent, earlier
}

// stringSliceToAny converts a string slice for use as a single array parameter.
func stringSliceToAny(in []string) []any {
	out := make([]any, 0, len(in))
	for _, s := range in {
		out = append(out, s)
	}
	return out
}

// taskFindingTypes returns the vulnerability classes found in one task, plus
// the number of confirmed findings it produced.
func (s *Server) taskFindingTypes(taskID string) (map[string]bool, int) {
	out := map[string]bool{}
	if s.m == nil || s.m.pg == nil {
		return out, 0
	}
	var eid sql.NullInt64
	if err := s.m.pg.QueryRow(
		`SELECT exploration_id FROM tasks WHERE id=$1 AND deleted_at IS NULL`, taskID,
	).Scan(&eid); err != nil || !eid.Valid {
		return out, 0
	}
	rows, err := s.m.pg.Query(
		`SELECT payload->>'name', payload->>'summary' FROM exploration_nodes
		   WHERE exploration_id=$1 AND kind='finding' AND state='confirmed'`, eid.Int64)
	if err != nil {
		return out, 0
	}
	n := 0
	for rows.Next() {
		var nm, sm sql.NullString
		if rows.Scan(&nm, &sm) != nil {
			continue
		}
		n++
		if t := findingVulnType(nm.String, sm.String); t != "" {
			out[t] = true
		}
	}
	rows.Close()
	return out, n
}

// evolveLoop 定期检查是否该升级靶场难度。
func (s *Server) evolveLoop(ctx context.Context) {
	t := time.NewTicker(evolveCheckEvery)
	defer t.Stop()
	for {
		select {
		case <-ctx.Done():
			return
		case <-t.C:
			s.evolveTick()
		}
	}
}

// evolveDecision decides whether the range should get harder.
//
// Pure function so the policy is testable without a database. Inputs are the
// observation window (total findings, vulnerability classes seen recently, and
// the classes seen in ALL earlier self-study tasks) plus the current level and
// the cooldown progress.
//
// Returns (escalate, reason).
func evolveDecision(total int, recent, earlier map[string]bool, lvl int, cooldownDone int, hasCooldown bool) (bool, string) {
	if total < evolveMinFindings {
		return false, fmt.Sprintf("最近 %d 轮只有 %d 个发现，样本不足，暂不判定", evolveWindow, total)
	}
	if hasCooldown && cooldownDone < evolveCooldownTasks {
		return false, fmt.Sprintf("距上次升档只跑了 %d/%d 个任务，冷却中", cooldownDone, evolveCooldownTasks)
	}
	fresh := []string{}
	for t := range recent {
		if !earlier[t] {
			fresh = append(fresh, t)
		}
	}
	sort.Strings(fresh)
	if len(fresh) > 0 {
		return false, fmt.Sprintf("最近 %d 轮新开出 %d 种漏洞类型（%s），继续打",
			evolveWindow, len(fresh), strings.Join(fresh, ","))
	}
	if len(recent) < evolveMinTypes {
		return false, fmt.Sprintf("只覆盖 %d 种漏洞类型，尚浅，暂不升档", len(recent))
	}
	if lvl >= evolveMaxLevel {
		return false, fmt.Sprintf("类型空间已饱和（%d 种），但难度已到顶 L%d", len(recent), evolveMaxLevel)
	}
	return true, fmt.Sprintf("类型空间饱和（%d 种，近 %d 轮零新增），靶场升档", len(recent), evolveWindow)
}

// evolveTick 一次进化决策。
//
// 判据是【漏洞类型空间饱和】，不是【新颖度归零】：
//
// 原来用的 novel==0 是个死条件。新颖度是相对全部历史 finding 算的，而历史会
// 越积越多，端点写法一变（/api/orders/1 vs /api/orders/2 vs /api/orders/{id}）
// 就产生新键——新颖度只会长尾衰减，永远不会归零。实测 4 小时跑了 24 轮之后
// recentNovelty(3) 仍是 total=9 novel=3，evolve 一次都没触发过。
//
// 真正说明「这个靶场被打穿了」的是：最近窗口没有引入任何【新的漏洞类型】。
// 靶场 L1 只有 IDOR/JWT/XFF/优惠券重放/SSRF 这 5 类洞，打了几十轮之后类型
// 空间不再扩张，说明该换难度、换个坑形态继续挖了。
func (s *Server) evolveTick() {
	defer func() {
		if r := recover(); r != nil {
			log.Printf("[evolve] 决策 panic（已吞掉）：%v", r)
		}
	}()
	if !s.evolveEnabled() {
		// 独立的「自主进化」开关没开就什么都不做——连决策都不跑，也就不会
		// 往界面回写「理由」。这是有意的：关掉之后界面应当显示「已关闭」，
		// 而不是继续显示一条一条「冷却中」的旧理由，让人误以为还在决策。
		st := s.evolveStateOf()
		st.mu.Lock()
		st.lastDecision = "自主进化已关闭"
		st.mu.Unlock()
		return
	}
	// 进化是「对自主学习的战绩做判断」，没有自学战绩就没得判断。
	// 注意这两个开关是独立的：自主学习关掉 → 没有新战绩 → 进化无料可判，
	// 所以这里仍要先看自主学习；但自主学习开着而进化关着时，上面已经提前返回。
	if !s.autoLearnEnabled() {
		st := s.evolveStateOf()
		st.mu.Lock()
		st.lastDecision = "自主学习已关闭，无新战绩可判"
		st.mu.Unlock()
		return
	}
	total, recent, earlier := s.recentTypeStats(evolveWindow)
	lvl := s.rangeLevel()
	cooldownDone, hasCooldown := s.escalationCooldown()

	escalate, reason := evolveDecision(total, recent, earlier, lvl, cooldownDone, hasCooldown)

	st := s.evolveStateOf()
	st.mu.Lock()
	st.lastDecision = reason
	st.mu.Unlock()

	if !escalate {
		return
	}
	log.Printf("[evolve] %s → 靶场 L%d → L%d", reason, lvl, lvl+1)
	// 同步执行，不要丢进 goroutine。升档要连做三件事：写 settings、POST 靶场
	// /__level、记录冷却基线——三件事必须一起成功。异步的话进程一旦在中间
	// 退出，就会留下「DB 说 L2、靶场还在 L1」的分裂状态（实测踩过：探针里
	// 异步升档日志打了，DB 和靶场却都没变）。一次 HTTP 最多 3 秒超时，
	// 15 分钟一次的决策等这 3 秒完全不成问题。
	s.setRangeLevel(lvl + 1)
	s.markEscalation()
}

// escalationCooldown reports how many self-study tasks have finished since the
// last escalation. ok=false means "never escalated" (no cooldown).
func (s *Server) escalationCooldown() (done int, ok bool) {
	if s.m == nil || s.m.pg == nil {
		return 0, false
	}
	v, found, err := s.m.pg.GetSetting(evolveLastEscalationKey)
	if err != nil || !found {
		return 0, false
	}
	last := atoiSafe(v)
	total := s.finishedAutoLearnCount()
	if total <= last {
		return 0, true
	}
	return total - last, true
}

// markEscalation records the current finished-task count as the escalation
// baseline, starting the cooldown.
func (s *Server) markEscalation() {
	if s.m == nil || s.m.pg == nil {
		return
	}
	_ = s.m.pg.SetSetting(evolveLastEscalationKey, strconv.Itoa(s.finishedAutoLearnCount()))
}

// finishedAutoLearnCount counts finished self-study tasks.
func (s *Server) finishedAutoLearnCount() int {
	if s.m == nil || s.m.pg == nil {
		return 0
	}
	var n int
	if err := s.m.pg.QueryRow(`
		SELECT count(*) FROM tasks
		WHERE name LIKE '[自学]%'
		  AND status IN ('done','failed','timeout','exhausted','blocked','partial')`).Scan(&n); err != nil {
		return 0
	}
	return n
}
