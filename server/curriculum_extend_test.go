package server

import "testing"

// TestMergeNewLessonsAppendsMissingOnes 锁住课程表自扩展。
//
// 「6 门固定」原本是写死的：课程表存在 settings 里，DB 一旦写过就是唯一真相源，
// 光在代码里加一门新课，DB 里没有它，这门课就永远不会出现。加课这件事本身
// 需要一个自扩展机制。
func TestMergeNewLessonsAppendsMissingOnes(t *testing.T) {
	existing := []lesson{
		{ID: "web-logic-idor", Ability: "web-逻辑漏洞", Enabled: true},
	}
	out := mergeNewLessons(existing)
	ids := map[string]bool{}
	for _, l := range out {
		ids[l.ID] = true
	}
	for _, want := range []string{"web-path-traversal", "web-command-injection", "web-xxe", "web-ssti"} {
		if !ids[want] {
			t.Fatalf("新课程 %s 应被补进课程表", want)
		}
	}
	// 已有课不能被改动（操作者的修改优先）。
	if !out[0].Enabled || out[0].Ability != "web-逻辑漏洞" {
		t.Fatal("已有课不应被自扩展改动")
	}
}

// TestMergeNewLessonsIsIdempotent 锁住幂等：重复调用不会不断追加重复课。
func TestMergeNewLessonsIsIdempotent(t *testing.T) {
	once := mergeNewLessons([]lesson{{ID: "web-logic-idor"}})
	twice := mergeNewLessons(once)
	if len(once) != len(twice) {
		t.Fatalf("重复调用应无变化：%d → %d", len(once), len(twice))
	}
}

// TestSyncLevelLessonsGatesOnDifficulty 锁住「按难度解锁」。
//
// L4/L5 的端点在低档根本不存在（404）。课程先开、靶场后升，就是让任务对着
// 404 空转——白烧算力，还会在复盘里记成「零产出」的假失败。
func TestSyncLevelLessonsGatesOnDifficulty(t *testing.T) {
	ls := defaultCurriculum()
	// L2：所有按难度解锁的课都该关着。
	s := &Server{}
	s.syncLevelLessons(ls, 2)
	for _, l := range ls {
		if minLvl, gated := levelLessonMinLevel[l.ID]; gated && l.Enabled {
			t.Fatalf("L2 下 %s(需 L%d) 不该启用", l.ID, minLvl)
		}
	}
	// L4：路径穿越/命令注入该开，XXE/SSTI 还该关。
	s.syncLevelLessons(ls, 4)
	on := map[string]bool{}
	for _, l := range ls {
		on[l.ID] = l.Enabled
	}
	if !on["web-path-traversal"] || !on["web-command-injection"] {
		t.Fatal("L4 应启用路径穿越与命令注入课")
	}
	if on["web-xxe"] || on["web-ssti"] {
		t.Fatal("L4 不该启用 XXE/SSTI 课")
	}
	// L5：全开。
	s.syncLevelLessons(ls, 5)
	for _, l := range ls {
		if minLvl, gated := levelLessonMinLevel[l.ID]; gated && minLvl == 5 && !l.Enabled {
			t.Fatalf("L5 下 %s 应启用", l.ID)
		}
	}
}

// TestSyncLevelLessonsNeverTouchesOtherLessons 锁住安全边界：只管按难度解锁的课，
// 不碰操作者自己加的课。
func TestSyncLevelLessonsNeverTouchesOtherLessons(t *testing.T) {
	ls := []lesson{
		{ID: "my-own-lesson", Enabled: false}, // 操作者自己关掉的课
		{ID: "web-path-traversal", Enabled: false},
	}
	s := &Server{}
	s.syncLevelLessons(ls, 5)
	if ls[0].Enabled {
		t.Fatal("不该动操作者自己的课")
	}
	if !ls[1].Enabled {
		t.Fatal("L5 下 web-path-traversal 应被启用")
	}
}

// TestEvolveMaxLevelIsFive 锁住难度上限——L3 到顶就没新洞可打了，L4/L5 才引入
// 新漏洞类型，所以上限必须是 5。
func TestEvolveMaxLevelIsFive(t *testing.T) {
	if evolveMaxLevel != 5 {
		t.Fatalf("难度上限应为 5，实际 %d", evolveMaxLevel)
	}
	if got := clampRangeLevel(9); got != 5 {
		t.Fatalf("越界难度应夹到 5，实际 %d", got)
	}
}
