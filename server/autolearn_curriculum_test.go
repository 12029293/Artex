package server

import "testing"

// TestRepairCurriculumTargetsMigratesRetiredPort 锁住一条运维教训：
//
// 靶场换端口（8899 → 8890，因为 8899 被操作者另一软件占了）后，课程表存在
// settings 里，DB 一旦写过就是唯一真相源——改代码常量不会改掉已持久化的
// target_hint。结果整个自学历史都在打一个不相干的应用，算力全烧在别人家。
//
// 所以必须每次加载时自愈：指向退役端口的课程改写到当前 rangeURL。
func TestRepairCurriculumTargetsMigratesRetiredPort(t *testing.T) {
	ls := []lesson{
		{ID: "web-logic-idor", TargetHint: "http://127.0.0.1:8899"},
		{ID: "web-ssrf", TargetHint: "http://127.0.0.1:8899/api/x"},
		{ID: "bin-crackme", TargetHint: `D:\Artex\tools\range\crackme\crackme.exe`},
		{ID: "custom", TargetHint: "http://example.internal:8000"},
	}
	if !repairCurriculumTargets(ls) {
		t.Fatal("指向退役端口的课程必须被判定为需要改写")
	}
	if ls[0].TargetHint != rangeURL {
		t.Fatalf("web-logic-idor 应改写为 %s，实际 %s", rangeURL, ls[0].TargetHint)
	}
	if ls[1].TargetHint != rangeURL {
		t.Fatalf("带路径后缀的退役地址也应改写，实际 %s", ls[1].TargetHint)
	}
	// 操作者自己的靶标和本地样本不能被改。
	if ls[2].TargetHint != `D:\Artex\tools\range\crackme\crackme.exe` {
		t.Fatalf("本地样本路径不该被改写，实际 %s", ls[2].TargetHint)
	}
	if ls[3].TargetHint != "http://example.internal:8000" {
		t.Fatalf("操作者自定义靶标不该被改写，实际 %s", ls[3].TargetHint)
	}
}

// TestRepairCurriculumTargetsNoOpWhenCurrent 锁住幂等：已是当前端口的课程
// 不该被反复标记为"变了"，否则每次加载都白写一次 DB。
func TestRepairCurriculumTargetsNoOpWhenCurrent(t *testing.T) {
	ls := []lesson{{ID: "a", TargetHint: rangeURL}}
	if repairCurriculumTargets(ls) {
		t.Fatal("已是当前端口的课程不该被标记为改写")
	}
}
