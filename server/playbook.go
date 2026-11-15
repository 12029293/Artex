package server

// 经验回灌(playbook):把「已沉淀的长期记忆 + 技能索引」按【当前意图】检索出来,
// 注入 worker/planner 的 system prompt。
//
// 为什么不能只靠 withRecalledMemory:
//   - 那条路径只在会话首轮把记忆拼到 user 消息上,是【聊天会话】用的;
//   - 真正干活的是 worker:每个意图一次独立 run、system prompt 每次重拼、上下文
//     不继承上一个意图。所以经验必须按【意图内容】现查现注入,否则一次任务里
//     第一个意图踩的坑,第二十个意图还在原地重踩。
//
// 设计取舍:
//   - 只在命中足够强时注入(score>=minPlaybookScore),弱命中宁可不给——错误经验
//     比没有经验更贵,会把 worker 引到错误方向。
//   - 记忆正文截断,且只取 top-N:经验是提示不是知识库倾倒,每一条都烧 token。
//   - 技能只注入【名字+一句话描述】的索引,让 agent 自己去 skill 工具里读全文;
//     全文塞进 system 会挤爆窗口,而且大多数时候用不到。

import (
	"sort"
	"strings"

	"github.com/Autumn-27/norma/memory"
	"github.com/Autumn-27/norma/skill"
)

const (
	// maxPlaybookMemories caps memories injected per intent run.
	maxPlaybookMemories = 3
	// minPlaybookScore drops weak matches. One shared bigram is noise; require
	// either a strong name/description hit or several body hits.
	minPlaybookScore = 4
	// maxPlaybookMemoryChars caps one memory's body in the injected block. Kept
	// tight on purpose: the block is rebuilt for EVERY intent run and sits in the
	// system prompt of an agent that will run dozens of rounds. A 3-memory block
	// at this cap costs roughly 1.5k tokens — enough for the concrete recipe,
	// cheap enough to pay on every run.
	maxPlaybookMemoryChars = 900
	// maxPlaybookChars is the hard budget for the whole experience block. Once
	// exceeded, later (lower-ranked) memories are dropped rather than truncated
	// mid-recipe — a half recipe is worse than no recipe.
	maxPlaybookChars = 4200
	// maxPlaybookSkills caps the skill-name hints injected per run.
	maxPlaybookSkills = 6
)

// playbookBlock builds the "related past experience" section for one intent.
// Returns "" when nothing matches strongly enough — a fresh install stays
// byte-identical to before.
//
// query should carry the intent summary + the concrete target (asset host/URL),
// because that is what makes a memory relevant: the lesson is usually tied to a
// class of target, not to the wording of the task.
func (s *Server) playbookBlock(query string) string {
	return s.playbookBlockFor("")(query)
}

// playbookBlockFor returns a resolver bound to one task, so the block can also
// tell the agent which vulnerability classes this target has ALREADY reported.
//
// 为什么必须带任务上下文：实测 768 条 finding 里 379 条（49%）是重复——同一个
// xff|/admin 被写了 72 次报告，每次 1.5 万 token。重复烧掉的不是"多发现了什么"
// 而是白写的篇幅。告诉 worker「这几类已经报过了」，它才会去挖没报过的洞，
// 而不是把同一份报告再写一遍。
func (s *Server) playbookBlockFor(taskID string) func(query string) string {
	return func(query string) string {
		query = strings.TrimSpace(query)
		if query == "" {
			return ""
		}
		var b strings.Builder

		if reported := s.reportedVulnClasses(taskID); reported != "" {
			b.WriteString(reported)
		}
		mems := s.playbookMemories(query)
		if len(mems) > 0 {
			if b.Len() > 0 {
				b.WriteString("\n")
			}
			b.WriteString(renderPlaybookMemories(mems))
		}
		if hints := s.playbookSkillHints(query); hints != "" {
			if b.Len() > 0 {
				b.WriteString("\n")
			}
			b.WriteString(hints)
		}
		if b.Len() == 0 {
			return ""
		}
		return "━━ 相关历史经验（系统自动检索,非本次任务的实测结果）━━\n" +
			"下面是此前任务沉淀的经验与可用技能。**先读、后用、别盲信**:\n" +
			"- 经验里讲的「某类目标」是否和当前目标同类,由你判断;不同类就当没看见。\n" +
			"- 经验里的具体地址/凭据可能已失效,涉及具体目标时**必须先核实**再动手。\n" +
			"- 与本次实测证据冲突时,以实测为准,并把冲突点在结论里说明。\n\n" +
			b.String()
	}
}

// playbookMemories returns the top-scoring memories for query, filtered by the
// minimum score. It is a filtered variant of memoryStore.relevant: the recall
// path used by chat accepts any positive score, which is too loose to inject
// into an autonomous run.
func (s *Server) playbookMemories(query string) []memory.Memory {
	ms := s.memoryStore()
	if ms == nil || ms.store == nil {
		return nil
	}
	all, err := ms.list()
	if err != nil || len(all) == 0 {
		return nil
	}
	strong, weak := tokenize(query)
	if len(strong) == 0 && len(weak) == 0 {
		return nil // no usable terms → inject nothing rather than random recency
	}
	type scored struct {
		mem memory.Memory
		s   int
	}
	ranked := make([]scored, 0, len(all))
	for _, x := range all {
		if v := scoreMemory(x, strong, weak); v >= minPlaybookScore {
			ranked = append(ranked, scored{x, v})
		}
	}
	if len(ranked) == 0 {
		return nil
	}
	sort.SliceStable(ranked, func(i, j int) bool {
		if ranked[i].s != ranked[j].s {
			return ranked[i].s > ranked[j].s
		}
		// Same score → prefer the more recently confirmed lesson.
		return ranked[i].mem.ModTime.After(ranked[j].mem.ModTime)
	})
	// 一次召回只放 3 条，所以【同质】的代价很高：实测常常 3 条里 2 条都在讲
	// SSRF，等于浪费了一个名额。同一漏洞类型只留最高分的那条，剩下的名额
	// 留给不同类型的经验——经验的价值在于覆盖面，不在于同一件事说三遍。
	//
	// 注意顺序：先去冗余再截断。反过来（先取 top-3 再滤同类型）会让名额空着
	// ——实测有的意图最终只召回到 1 条，白白浪费了两个名额。
	out := make([]memory.Memory, 0, maxPlaybookMemories)
	budget := maxPlaybookChars
	usedKind := map[string]bool{}
	for _, r := range ranked {
		if len(out) >= maxPlaybookMemories {
			break
		}
		kind := memoryKind(r.mem)
		if usedKind[kind] {
			continue // 同类型已有一条更相关的
		}
		cost := len([]rune(r.mem.Name)) + len([]rune(r.mem.Description)) + len([]rune(r.mem.Content))
		if cost > maxPlaybookMemoryChars {
			cost = maxPlaybookMemoryChars
		}
		if len(out) > 0 && cost > budget {
			break // ranks are sorted: everything after this costs more budget than we have
		}
		budget -= cost
		usedKind[kind] = true
		out = append(out, r.mem)
	}
	return out
}

// memoryKind guesses the vulnerability class a memory is about, so the recall
// can keep one memory per class.
//
// It reuses the same vocabulary as the dedup keys: a memory whose title/summary
// mentions "SSRF" is an SSRF memory. Empty result means "unknown class" —
// such memories are always kept (they might be the only one of their kind).
func memoryKind(m memory.Memory) string {
	if k := findingVulnType(m.Name, m.Description); k != "" {
		return k
	}
	if k := findingVulnType(m.Name, m.Content); k != "" {
		return k
	}
	return ""
}

// renderPlaybookMemories formats recalled memories compactly (body truncated).
func renderPlaybookMemories(mems []memory.Memory) string {
	if len(mems) == 0 {
		return ""
	}
	var b strings.Builder
	for _, x := range mems {
		b.WriteString("【经验:" + strings.TrimSpace(x.Name) + "】")
		if t := strings.TrimSpace(string(x.Type)); t != "" {
			b.WriteString("(" + t + ")")
		}
		b.WriteString("\n")
		if d := strings.TrimSpace(x.Description); d != "" {
			b.WriteString(d + "\n")
		}
		body := strings.TrimSpace(x.Content)
		if r := []rune(body); len(r) > maxPlaybookMemoryChars {
			body = string(r[:maxPlaybookMemoryChars]) + "…(已截断,需要全文用记忆工具查)"
		}
		b.WriteString(body + "\n")
	}
	return b.String()
}

// playbookSkillHints lists skills whose name/description match the query, so the
// worker knows a procedure exists and can load it with the skill tool instead of
// improvising. Only the index goes into the prompt — never the full body.
func (s *Server) playbookSkillHints(query string) string {
	if strings.TrimSpace(s.skillDir) == "" {
		return ""
	}
	reg, err := skill.LoadDir(s.skillDir)
	if err != nil || reg == nil {
		return ""
	}
	skills := reg.List()
	if len(skills) == 0 {
		return ""
	}
	strong, weak := tokenize(query)
	if len(strong) == 0 && len(weak) == 0 {
		return ""
	}
	type scored struct {
		name, desc string
		s          int
	}
	ranked := make([]scored, 0, len(skills))
	for _, sk := range skills {
		// Score against name + description only: the body of a 4000-line skill
		// would match almost any query and drown out真 relevant hits.
		//
		// 强词(英文/数字)逐个计分；中文 bigram 按【同字段成组】计分——
		// 单个 bigram 撞词是巧合(实测"产出""接口""等"把二进制逆向技能拉进
		// Web 侦察任务)，必须多个 bigram 在同一字段互相印证才算真相关。
		v := scoreFields(strong, weak, sk.Name, sk.Description, "")
		if v >= minPlaybookScore {
			ranked = append(ranked, scored{sk.Name, strings.TrimSpace(sk.Description), v})
		}
	}
	if len(ranked) == 0 {
		return ""
	}
	sort.SliceStable(ranked, func(i, j int) bool { return ranked[i].s > ranked[j].s })
	if len(ranked) > maxPlaybookSkills {
		ranked = ranked[:maxPlaybookSkills]
	}
	var b strings.Builder
	b.WriteString("【可能有用的技能】(用 skill 工具按名字读全文,别凭猜)\n")
	for _, r := range ranked {
		line := "- " + r.name
		if d := oneLine(r.desc, 120); d != "" {
			line += ":" + d
		}
		b.WriteString(line + "\n")
	}
	return b.String()
}

// oneLine collapses whitespace and truncates by rune count.
func oneLine(s string, max int) string {
	s = strings.Join(strings.Fields(s), " ")
	if max <= 0 {
		return s
	}
	r := []rune(s)
	if len(r) <= max {
		return s
	}
	return string(r[:max]) + "…"
}
