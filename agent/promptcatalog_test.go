package agent

import (
	"strings"
	"testing"
	"text/template"
)

// TestBuiltinPromptSeedsParseAll guards the prompt catalog as data: every built-in
// default body must be a parseable Go template, so seeding into agent_prompts can
// never ship a body that would fail to render at run time.
func TestBuiltinPromptSeedsParseAll(t *testing.T) {
	seeds := BuiltinPromptSeeds()
	if len(seeds) == 0 {
		t.Fatal("no prompt seeds")
	}
	for key, body := range seeds {
		if strings.TrimSpace(body) == "" {
			t.Fatalf("agent %q has an empty prompt seed", key)
		}
		if _, err := template.New(key).Option("missingkey=error").Parse(body); err != nil {
			t.Fatalf("agent %q prompt does not parse: %v", key, err)
		}
	}
}

// TestSwdevPromptKeepsRequirementGate pins the software-engineering agent's
// non-negotiable behaviours so a future prompt rewrite can't silently turn it into
// a "just start coding" bot: the pre-coding confirmation gate (which now must also
// contain a UI design), the scope lock, the UI-first + UI-as-verification rule, and
// the per-change self-check receipt.
func TestSwdevPromptKeepsRequirementGate(t *testing.T) {
	body, ok := BuiltinPromptSeeds()["swdev"]
	if !ok {
		t.Fatal("swdev prompt seed missing (agent would fall back to the generic assistant prompt)")
	}
	for _, want := range []string{
		"开工确认单", "不写", "SPEC.md", "非目标", "不自由发挥",
		"界面设计", "第一版", "自检回执",
		// 严格按 SPEC 执行 + 对齐阶段不限轮次（用户可以多花时间磨需求）
		"状态：草案", "已确认", "SPEC 里没有的", "不限轮次",
	} {
		if !strings.Contains(body, want) {
			t.Errorf("swdev prompt lost %q", want)
		}
	}
}

// TestPdesignPromptStaysChoiceDriven pins the product-design agent's contract: it
// must elicit with checklists and A/B/C options (never open-ended interviews), draw
// wireframes before prose, keep conflicts in a trade-off table, and stay out of the
// codebase (documents under .design/ only).
func TestPdesignPromptStaysChoiceDriven(t *testing.T) {
	body, ok := BuiltinPromptSeeds()["pdesign"]
	if !ok {
		t.Fatal("pdesign prompt seed missing (agent would fall back to the generic assistant prompt)")
	}
	for _, want := range []string{"选择题", "勾选", "线框图", "冲突", ".design/PRD.md", "不写代码", "代价"} {
		if !strings.Contains(body, want) {
			t.Errorf("pdesign prompt lost %q", want)
		}
	}
}
