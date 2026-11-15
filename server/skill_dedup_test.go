package server

import (
	"strings"
	"testing"
)

// TestFindSimilarSkillDetectsDuplicate 锁住建技能前的查重。
//
// 实测事故：158 条记忆堆着 12 条 range-8899、9 条 PowerShell 这类重复簇。
// 每条单看都"对"，堆起来就是噪声，还白占召回名额（一次只放 3 条）。
func TestFindSimilarSkillDetectsDuplicate(t *testing.T) {
	s := &Server{skillDir: "D:/Artex/skills"}
	// 拿已有的逆向类技能来试：crackme-go-keygen（还原授权码校验算法）、
	// re-triage（逆向/二进制/授权校验定位）——新技能讲的就是这两件事之一。
	dup, hint := s.findSimilarSkill("binary-license-keygen-workflow",
		"逆向分析与二进制分析时定位授权校验逻辑并还原校验算法，产出可验证的合法输入")
	if dup == "" {
		t.Fatal("与现有逆向技能讲的是同一件事，应该被判为重复")
	}
	if dup != "crackme-go-keygen" && dup != "re-triage" {
		t.Fatalf("应指向现有逆向技能之一，实际 %q", dup)
	}
	// 提示里要带上已有技能讲的是什么，agent 才能判断该不该改补旧的。
	if hint == "" {
		t.Fatal("重复提示应带上已有技能的描述")
	}
}

// TestFindSimilarSkillAllowsDistinct 锁住另一头：真不一样的方法不该被拦。
// 拦狠了就变成"什么都不许建"，沉淀能力直接停摆。
//
// 注意用「明显不相关」的领域来试：随着系统自己建技能，目录里已经有
// ssrf-fetch-endpoint-differential-proof 这类 SSRF 方法技能，拿 SSRF 当
// "不相关"的例子会随目录变化而失效（实测踩过：那个测试一开始过的，
// 等系统自己建了 SSRF 技能就变红了）。
func TestFindSimilarSkillAllowsDistinct(t *testing.T) {
	s := &Server{skillDir: "D:/Artex/skills"}
	dup, _ := s.findSimilarSkill("kubernetes-rbac-audit-workflow",
		"审计 Kubernetes 集群的 RBAC 权限配置,找出过度授权的 ServiceAccount 与 Role 绑定")
	if dup != "" {
		t.Fatalf("K8s RBAC 审计与现有技能不是一回事，不该判重，实际判成 %q", dup)
	}
}

// TestFindSimilarSkillCatchesSelfBuiltSkill 锁住查重对【系统自建】技能同样生效。
//
// 实测：worker 想调用 undocumented-endpoint-discovery 但它不存在（skill_usage
// 里 found=false 的 MISS）。系统自己在复盘里把它建出来之后，再建一个讲同一件事
// 的技能就必须被拦——否则同一套方法会以不同名字堆出好几份，挤占召回名额。
func TestFindSimilarSkillCatchesSelfBuiltSkill(t *testing.T) {
	s := &Server{skillDir: "D:/Artex/skills"}
	dup, hint := s.findSimilarSkill("api-endpoint-enumeration-playbook",
		"接口侦察任务(枚举完整端点清单+鉴权标注)时,如何系统性地找出未文档化的接口")
	if dup == "" {
		t.Fatal("与系统自建的 undocumented-endpoint-discovery 讲的是同一件事，应判重")
	}
	if hint == "" {
		t.Fatal("重复提示应带上已有技能的描述")
	}
}

// TestFindSimilarSkillEmptyDir 锁住边界：没有技能目录时不能崩。
func TestFindSimilarSkillEmptyDir(t *testing.T) {
	s := &Server{skillDir: ""}
	if dup, _ := s.findSimilarSkill("x", "y"); dup != "" {
		t.Fatalf("没有技能目录时不该报重复，实际 %q", dup)
	}
}

// TestLessonDigestDrivesSkillCreation 锁住沉淀驱动力。
//
// 实测：219 次复盘只建出 4 个系统技能——复盘提示词只说"沉淀可复用经验"，
// 是句软话，learner 不知道这次算不算有产出就倾向于不建。修法是把去重评分
// 算出的新颖度量化给它：有新发现就要求建技能，全是旧发现就明令别建。
func TestLessonDigestDrivesSkillCreation(t *testing.T) {
	// 有新发现 → 必须明确要求建技能，并给出命名规范（别把端口号写进技能名）。
	got := socraticDepositSection(3, 5)
	if !strings.Contains(got, "create_skill") {
		t.Fatalf("有新发现时必须点名 create_skill，实际: %s", got)
	}
	if !strings.Contains(got, "3/5") {
		t.Fatalf("应写明新发现数量 3/5，实际: %s", got)
	}
	if !strings.Contains(got, "端口号") {
		t.Fatalf("应提醒技能名不要带端口号，实际: %s", got)
	}
	// 全是旧发现 → 必须明确禁止新建，否则同质记忆会越堆越多。
	got2 := socraticDepositSection(0, 7)
	if strings.Contains(got2, "请用 create_skill") {
		t.Fatalf("全是旧发现时不该要求建技能，实际: %s", got2)
	}
	if !strings.Contains(got2, "不要") {
		t.Fatalf("全是旧发现时应明令不要新建，实际: %s", got2)
	}
	// 没有发现 → 不出这段（避免给 learner 无意义的指令）。
	if s := socraticDepositSection(0, 0); s != "" {
		t.Fatalf("无发现时不该输出沉淀要求，实际: %s", s)
	}
}
