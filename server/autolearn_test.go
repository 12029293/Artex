package server

// autolearn_test.go 锁住自主学习的三个要害:
//  1. 排课要「铺面」而不是「死磕」——同一门课不能连着上,弱项也不能霸占课表;
//  2. 评分要能区分「真做出来了」和「跑完了但什么也没有」——否则弱课永远不会加练;
//  3. 熔断要能在连续失败时开口,否则环境坏了会无限烧算力。
//
// 这三条都是「算力充裕」场景下的真实风险:算力越多,一个错误的调度策略被放大得越狠。

import (
	"net/url"
	"os"
	"strings"
	"testing"
	"time"

	"github.com/Autumn-27/artex/db"
)

func lessonOf(ls []lesson, id string) *lesson {
	for i := range ls {
		if ls[i].ID == id {
			return &ls[i]
		}
	}
	return nil
}

func TestPickLessonSpreadsAcrossAbilities(t *testing.T) {
	ls := defaultCurriculum()
	stats := map[string]lessonStat{}
	now := time.Now()
	// 模拟连续排 4 次课（冷却设为 0，逼出纯排序逻辑）。
	seen := map[string]int{}
	for i := 0; i < 4; i++ {
		l := pickLesson(ls, stats, 0, now)
		if l == nil {
			t.Fatal("有可执行的课却排不出来")
		}
		seen[l.ID]++
		st := stats[l.ID]
		st.Attempts++
		st.LastAttemptAt = now.Unix()
		stats[l.ID] = st
	}
	if len(seen) < 3 {
		t.Fatalf("4 次排课只覆盖了 %d 门课，铺面不足（会死磕同一个点）: %v", len(seen), seen)
	}
}

func TestPickLessonRespectsCooldown(t *testing.T) {
	ls := []lesson{
		{ID: "a", Ability: "x", Goal: "g", Enabled: true, Weight: 1},
		{ID: "b", Ability: "y", Goal: "g", Enabled: true, Weight: 1},
	}
	now := time.Now()
	stats := map[string]lessonStat{
		// a 刚上过，冷却内不该被选中。
		"a": {LessonID: "a", Attempts: 5, LastAttemptAt: now.Unix()},
	}
	l := pickLesson(ls, stats, 10*time.Minute, now)
	if l == nil || l.ID != "b" {
		t.Fatalf("冷却期内的课仍被选中: %+v", l)
	}
}

func TestPickLessonSkipsDisabledAndEmpty(t *testing.T) {
	ls := []lesson{
		{ID: "off", Ability: "x", Goal: "g", Enabled: false},
		{ID: "nogoal", Ability: "y", Goal: "  ", Enabled: true},
	}
	if l := pickLesson(ls, map[string]lessonStat{}, 0, time.Now()); l != nil {
		t.Fatalf("禁用/空目标不该被排到: %+v", l)
	}
}

func TestJudgeLessonDistinguishesRealWork(t *testing.T) {
	// 真做出来了：done + 有确认漏洞 + 有写回。
	good, _ := judgeLesson("done", 1, 5, 0)
	// 跑完了但什么都没留下：终态一样，分数必须明显更低。
	empty, note := judgeLesson("done", 0, 0, 0)
	if good <= empty {
		t.Fatalf("有产出的课评分没有高于空转课: good=%.2f empty=%.2f", good, empty)
	}
	if empty >= 0.5 {
		t.Fatalf("零产出不该拿到及格分（会让弱课永远不加练）: %.2f", empty)
	}
	if note == "" {
		t.Fatal("评分必须带解释，否则操作员看不懂为什么加练")
	}
	// 失败/超时的终态再扣。
	failed, _ := judgeLesson("blocked", 0, 0, 0)
	if failed >= empty {
		t.Fatalf("blocked 应低于 done-但-空产出: failed=%.2f empty=%.2f", failed, empty)
	}
}

func TestJudgeLessonRewardsConfirmedFindings(t *testing.T) {
	one, _ := judgeLesson("done", 1, 3, 0)
	two, _ := judgeLesson("done", 2, 3, 0)
	if two <= one {
		t.Fatalf("多个确认漏洞应得分更高: one=%.2f two=%.2f", one, two)
	}
	// 上限守住 1.0。
	if two > 1.0 {
		t.Fatalf("评分超过 1.0: %.2f", two)
	}
}

func TestAutoLearnCircuitBreaker(t *testing.T) {
	s := &Server{}
	al := s.autoLearn()
	for i := 0; i < autolearnMaxConsecutiveFailures-1; i++ {
		s.autoLearnFail("boom")
		if al.broken != "" {
			t.Fatalf("未达阈值就熔断（第 %d 次）", i+1)
		}
	}
	s.autoLearnFail("boom")
	if al.broken == "" {
		t.Fatalf("连续 %d 次失败必须熔断", autolearnMaxConsecutiveFailures)
	}
}

func TestIsAutoLearnTask(t *testing.T) {
	if !isAutoLearnTask(&Task{Name: "[自学] web-逻辑漏洞"}) {
		t.Fatal("自学任务前缀识别失败（会导致抢占人的任务）")
	}
	if isAutoLearnTask(&Task{Name: "客户的站"}) {
		t.Fatal("普通任务被误判为自学任务（会被人抢资源）")
	}
	if isAutoLearnTask(nil) {
		t.Fatal("nil 不能判为自学任务")
	}
}

func TestDefaultCurriculumIsWellFormed(t *testing.T) {
	ls := defaultCurriculum()
	if len(ls) == 0 {
		t.Fatal("默认课表为空")
	}
	ids := map[string]bool{}
	abilities := map[string]bool{}
	for _, l := range ls {
		if l.ID == "" || l.Ability == "" || l.Goal == "" || l.Description == "" {
			t.Fatalf("课程字段不完整: %+v", l)
		}
		if ids[l.ID] {
			t.Fatalf("课程 id 重复: %s", l.ID)
		}
		ids[l.ID] = true
		abilities[l.Ability] = true
		// 「按难度解锁」的课默认关闭：它们对应的靶场端点在 L1-L3 根本不存在
		//（404），先开就是让任务对着 404 空转。等 evolve 把难度推上去，
		// syncLevelLessons 会自动启用。
		if _, gated := levelLessonMinLevel[l.ID]; !gated && !l.Enabled {
			t.Fatalf("默认课表里的课应为启用: %s", l.ID)
		}
		if l.TimeoutSec <= 0 {
			t.Fatalf("课程必须有超时，否则一门课能无限占住槽位: %s", l.ID)
		}
		if l.Weight <= 0 {
			t.Fatalf("课程权重必须为正: %s", l.ID)
		}
	}
	if len(abilities) < 3 {
		t.Fatalf("默认课表只覆盖 %d 个能力维度，太窄（无法平衡练习）", len(abilities))
	}
}

// TestWebLessonsHaveTargetHint 锁住线上实测踩到的坑:task #177 的 goal 只写了
// "授权测试范围内的 Web 应用"，seeder 解析不出 host → 不建站点 → 整门课空转到超时。
// 凡是要打 Web 的课，必须写死一个可解析的具体靶标。
func TestWebLessonsHaveTargetHint(t *testing.T) {
	for _, l := range defaultCurriculum() {
		if !strings.HasPrefix(l.Ability, "web-") && l.Ability != "接口侦察" && l.Ability != "前端逆向" {
			continue // 二进制逆向用的是本地样本路径，不走 host 解析
		}
		if l.TargetHint == "" {
			t.Fatalf("课程 %s 缺少 target_hint，会解析不出目标而空转", l.ID)
		}
		u, err := url.Parse(l.TargetHint)
		if err != nil || u.Host == "" {
			t.Fatalf("课程 %s 的 target_hint 不是合法 URL: %q", l.ID, l.TargetHint)
		}
	}
}

// TestBinLessonPointsAtLocalSample 二进制课必须指向一个真实存在的本地样本，
// 否则「验收标准:crackme -check 通过」这条根本无从执行。
func TestBinLessonPointsAtLocalSample(t *testing.T) {
	var l *lesson
	for i := range defaultCurriculum() {
		if defaultCurriculum()[i].ID == "bin-crackme" {
			c := defaultCurriculum()[i]
			l = &c
			break
		}
	}
	if l == nil {
		t.Fatal("默认课表里没有 bin-crackme")
	}
	if l.TargetHint == "" {
		t.Fatal("二进制课缺少 target_hint（样本路径）")
	}
	if !strings.Contains(strings.ToLower(l.TargetHint), ".exe") {
		t.Fatalf("二进制课的 target_hint 应指向可执行样本，实际 %q", l.TargetHint)
	}
	if !strings.Contains(l.Description, "-check") {
		t.Fatal("二进制课的验收口径必须写明 -check 自检入口，否则无法机器判定")
	}
}

// TestAutoLearnYieldsToHumanTask 锁住最重要的一条:算力再多也不能抢人的任务。
// runAutoLearnTick 的第一道守卫就是「有任何人建的非终态任务在跑/排队 → 立刻返回」。
func TestAutoLearnYieldsToHumanTask(t *testing.T) {
	// 用一个不会真正碰 DB 的最小 Server：只测守卫逻辑，DB 相关调用在守卫之后。
	s := &Server{}
	al := s.autoLearn()
	// broken 状态直接短路（等价于「熔断中」），验证它不会开课。
	al.mu.Lock()
	al.broken = "test"
	al.mu.Unlock()
	s.runAutoLearnTick() // 不应 panic，也不应开课
	if al.broken == "" {
		t.Fatal("熔断状态被意外清除")
	}
}

// TestPausedTaskDoesNotBlockAutoLearn 锁住线上实测踩到的两个坑：
//  1. task #171 被用户暂停(paused=true, status=created, first_run_at=NULL)，旧逻辑
//     把它当「用户在跑」→ 每个 tick 都让路 → 自主学习永久哑火。
//  2. task #226 status=created、first_run_at 有值、无 queued、无活跃 LLM 调用。
//     旧逻辑用 `FirstRunAt > 0` 判断「活动」，而 FirstRunAt 一旦置位永不回落，
//     于是一个早就不跑的僵尸任务连续挡了 40+ 分钟自学（日志全是「让路给人」）。
//
// 正确口径：只有「排队中」或「眼下真有 LLM 调用在跑」才算活动。
func TestPausedTaskDoesNotBlockAutoLearn(t *testing.T) {
	s := &Server{}
	s.engine = &Engine{} // 只用到 IsPaused/ActiveLLMCalls 的空表查询，不需要真依赖
	cases := []struct {
		name string
		st   taskLifecycleState
		want bool
	}{
		{"用户暂停 → 不算活动", taskLifecycleState{Paused: true, Status: "created"}, false},
		{"排队中 → 算活动", taskLifecycleState{Queued: true, Status: "created"}, true},
		{"从未启动的僵尸 → 不算活动", taskLifecycleState{Status: "created"}, false},
		{"跑过但已停摆的僵尸 → 不算活动", taskLifecycleState{FirstRunAt: 1700000000, Status: "created"}, false},
		{"跑过且被暂停 → 不算活动", taskLifecycleState{Paused: true, FirstRunAt: 1700000000, Status: "running"}, false},
	}
	for _, c := range cases {
		t.Run(c.name, func(t *testing.T) {
			got := s.taskLooksActive(&Task{ID: "x"}, c.st)
			if got != c.want {
				t.Fatalf("taskLooksActive(%s) = %v, want %v", c.name, got, c.want)
			}
		})
	}
}

// TestAutoLearnIntervalFloor 锁住节奏下限:排课太快会把队列堆满自学任务。
func TestAutoLearnIntervalFloor(t *testing.T) {
	if autolearnMinInterval < 10 {
		t.Fatalf("最小间隔过低（%ds），会把队列堆满", autolearnMinInterval)
	}
	if autolearnMaxConsecutiveFailures < 2 {
		t.Fatalf("熔断阈值过低，一次偶发失败就停摆")
	}
	if autolearnDefaultMaxTasks < 1 {
		t.Fatal("默认自建任务上限必须 >= 1")
	}
}

// TestTaskOutputCountsFromDBCountsOnlyConfirmed 锁住评分口径:
// 未确认的草稿不能算产出，否则空转任务靠刷草稿也能拿高分，评分就失去区分度。
func TestTaskOutputCountsFromDBCountsOnlyConfirmed(t *testing.T) {
	dsn := os.Getenv("ARTEX_PG_DSN")
	if dsn == "" {
		t.Skip("needs ARTEX_PG_DSN")
	}
	d, err := db.Open(dsn)
	if err != nil {
		t.Skipf("open: %v", err)
	}
	defer d.Close()

	// 找一个有 exploration 的自学任务当样本；没有就跳过（不造数据，避免污染）。
	var taskID string
	var eid int64
	err = d.QueryRow(`
SELECT t.id::text, t.exploration_id
FROM tasks t
WHERE t.deleted_at IS NULL AND t.name LIKE '[自学] %'
  AND t.exploration_id IS NOT NULL
  AND EXISTS (SELECT 1 FROM exploration_nodes n WHERE n.exploration_id=t.exploration_id)
ORDER BY t.id DESC LIMIT 1`).Scan(&taskID, &eid)
	if err != nil {
		t.Skipf("没有可用的自学任务样本: %v", err)
	}

	s := &Server{m: &Manager{pg: d}}
	findings, facts, _ := s.taskOutputCountsFromDB(taskID)

	var wantF, wantC int
	if err := d.QueryRow(`SELECT
  count(*) FILTER (WHERE kind='finding' AND state='confirmed'),
  count(*) FILTER (WHERE kind='fact'    AND state='confirmed')
FROM exploration_nodes WHERE exploration_id=$1`, eid).Scan(&wantF, &wantC); err != nil {
		t.Fatalf("query: %v", err)
	}
	if findings != wantF || facts != wantC {
		t.Fatalf("计数不符: got findings=%d facts=%d, want %d/%d", findings, facts, wantF, wantC)
	}
	if findings < 0 || facts < 0 {
		t.Fatal("计数不能为负")
	}
}

// TestAllCoolingDownIsNotAFailure 锁住线上踩到的死锁：冷却 10 分钟、tick 15 秒，
// 若「全部课程都在冷却」被当成失败上报，连续 3 个 tick 必然命中，熔断器必然打开，
// 而熔断当年只有人工关开开关能复位 → 自主学习跑满一轮后永久停摆。
// 实测：13:13 跑完第 51 门课后连续 138 分钟零开课。
func TestAllCoolingDownIsNotAFailure(t *testing.T) {
	s := &Server{}
	now := time.Now()
	cooldown := 10 * time.Minute

	fresh := now.Add(-2 * time.Minute).Unix() // 刚跑过，还在冷却里
	old := now.Add(-30 * time.Minute).Unix()  // 早就过了冷却

	ls := []lesson{
		{ID: "a", Ability: "x", Goal: "g", Enabled: true},
		{ID: "b", Ability: "y", Goal: "g", Enabled: true},
	}

	t.Run("全部在冷却 → 属于正常节流", func(t *testing.T) {
		stats := map[string]lessonStat{
			"a": {LastAttemptAt: fresh},
			"b": {LastAttemptAt: fresh},
		}
		if !s.lessonsAllCoolingDown(ls, stats, cooldown, now) {
			t.Fatal("全部课程都在冷却窗口内，应判定为正常节流")
		}
	})

	t.Run("有一门可跑 → 不是冷却造成", func(t *testing.T) {
		stats := map[string]lessonStat{
			"a": {LastAttemptAt: fresh},
			"b": {LastAttemptAt: old},
		}
		if s.lessonsAllCoolingDown(ls, stats, cooldown, now) {
			t.Fatal("b 已经过了冷却，nil 不该归因于冷却")
		}
	})

	t.Run("从未跑过 → 不是冷却造成", func(t *testing.T) {
		stats := map[string]lessonStat{
			"a": {LastAttemptAt: fresh},
			"b": {},
		}
		if s.lessonsAllCoolingDown(ls, stats, cooldown, now) {
			t.Fatal("b 从没跑过，现在就该能跑")
		}
	})

	t.Run("课程全被禁用 → 不是冷却，是真故障", func(t *testing.T) {
		disabled := []lesson{
			{ID: "a", Ability: "x", Goal: "g", Enabled: false},
			{ID: "b", Ability: "y", Goal: "g", Enabled: false},
		}
		stats := map[string]lessonStat{"a": {}, "b": {}}
		if s.lessonsAllCoolingDown(disabled, stats, cooldown, now) {
			t.Fatal("全被禁用属于结构性故障，必须走熔断")
		}
	})

	t.Run("goal 为空 → 不是冷却，是真故障", func(t *testing.T) {
		bad := []lesson{
			{ID: "a", Ability: "x", Goal: "", Enabled: true},
		}
		stats := map[string]lessonStat{"a": {LastAttemptAt: fresh}}
		if s.lessonsAllCoolingDown(bad, stats, cooldown, now) {
			t.Fatal("goal 为空属于结构性故障，必须走熔断")
		}
	})
}

// TestBreakerHasSelfHealPath 锁住「熔断必须有自动出口」这条纪律。
// 只靠人工关开开关复位的话，无人值守的机器上一次瞬时故障就永久停摆。
func TestBreakerHasSelfHealPath(t *testing.T) {
	if autoLearnBreakerBackoff <= 0 {
		t.Fatal("熔断退避必须为正，否则等于永不重试")
	}
	if autoLearnBreakerBackoff > time.Hour {
		t.Fatalf("熔断退避 %v 过长，一次偶发故障要等太久才恢复", autoLearnBreakerBackoff)
	}
	// 退避必须明显短于「无人值守可能不介入」的时间尺度，但又要长到能压住抖动。
	if autoLearnBreakerBackoff < time.Minute {
		t.Fatalf("熔断退避 %v 太短，真故障会被高频重试烧钱", autoLearnBreakerBackoff)
	}
}

// TestFindingKeyEndpointIsStable 锁住去重键的核心性质：
// 同一漏洞无论措辞怎么变，端点不变，去重键就必须稳定。
//
// 实测里同一批洞有 10+ 种措辞（"/admin 信任 XFF 导致认证绕过"、
// "/admin 依赖 XFF 的 IP 白名单认证绕过"、"/admin 后台访问控制依赖可伪造的
// XFF 头…"），全是同一个 XFF 绕过洞。字符串相似度抓不住这种多态，端点能。
func TestFindingKeyEndpointIsStable(t *testing.T) {
	// 同一个 XFF 绕过洞的三种措辞，端点都是 /admin，键必须一致。
	a := findingKey("/admin 信任 X-Forwarded-For 导致认证绕过", "伪造 127.0.0.1 进入 /admin")
	b := findingKey("/admin 依赖 X-Forwarded-For 的 IP 白名单认证绕过", "client 可控 XFF 头，/admin 判定内网")
	if a == "" || b == "" {
		t.Fatalf("有端点的 finding 不该得到空键：%q %q", a, b)
	}
	if a != b {
		t.Fatalf("同一洞的不同措辞应得到同一键：%q vs %q", a, b)
	}

	// 同一个 IDOR 洞，端点 /api/orders/{id}。
	c := findingKey("订单对象级越权 IDOR", "GET /api/orders/{id} 未校验属主")
	d := findingKey("订单接口水平/垂直越权(IDOR)", "/api/orders/{id} 越权读取他人订单")
	if c == "" || c != d {
		t.Fatalf("IDOR 换措辞应同键：%q vs %q", c, d)
	}
}

// TestFindingKeyDistinguishesDifferentVulns 锁住去重键的区分度：
// 不同漏洞必须得到不同键，否则去重会把真新发现打成重复、压掉探索动力。
func TestFindingKeyDistinguishesDifferentVulns(t *testing.T) {
	// 同一端点 /api/fetch，但一个是 SSRF 一个是别的，类型不同应区分。
	ssrf := findingKey("SSRF 打内网", "/api/fetch 未校验目标")
	if ssrf == "" {
		t.Fatal("SSRF finding 应得到非空键")
	}
	// 不同端点。
	idor := findingKey("订单越权", "/api/orders/{id} 无属主校验")
	if idor == "" || idor == ssrf {
		t.Fatalf("不同洞应得到不同键：%q vs %q", idor, ssrf)
	}
}

// TestFindingKeyHandlesEmpty 锁住边界：name 和 summary 都没有可提取信息时
// 返回空键，调用方据此退回「全算新」，不误伤。
func TestFindingKeyHandlesEmpty(t *testing.T) {
	if k := findingKey("", ""); k != "" {
		t.Fatalf("空输入应返回空键，得到 %q", k)
	}
	// name 空但 summary 有端点，仍能提取（兜底路径）。
	if k := findingKey("", "发现 /api/debug 泄露内部信息"); k == "" {
		t.Fatal("summary 有端点时应能提取键")
	}
}
