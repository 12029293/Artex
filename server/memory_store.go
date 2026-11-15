package server

// 长期记忆(memory):给 agent 提供跨任务的持久记忆。
//
// 底层用 norma/memory 的文件存储(Markdown + frontmatter + MEMORY.md 索引),但
// 它的检索是【纯英文分词】(正则 [a-z0-9_]+),中文查询会被分成空 token、永远召回
// 不到。这个系统的使用者几乎全用中文写记忆,所以这里在文件存储之上补一层
// CJK 感知的检索:
//
//   - 英文/数字:按词匹配(与上游一致);
//   - 中文:按二元组(bigram)匹配,这是没有分词器时对中文最稳的做法;
//   - 打分沿用上游的 name>description>content 权重。
//
// 记忆目录放在数据目录下的 memory/,与 skill 目录并列,便于备份。

import (
	"log"
	"os"
	"path/filepath"
	"regexp"
	"sort"
	"strings"
	"sync"
	"time"

	"github.com/Autumn-27/norma/memory"
)

// memoryStore wraps the file-backed store with a CJK-aware ranker.
type memoryStore struct {
	store *memory.Store
	mu    sync.Mutex // serialises writes: Save rewrites the index file
}

func newMemoryStore(dir string) *memoryStore {
	return &memoryStore{store: memory.NewStore(dir)}
}

// Dir is the memory directory (empty when unconfigured).
func (m *memoryStore) Dir() string {
	if m == nil || m.store == nil {
		return ""
	}
	return m.store.Dir
}

var (
	wordRe  = regexp.MustCompile(`[a-z0-9_]+`)
	hanRe   = regexp.MustCompile(`\p{Han}+`)
	stopSet = map[string]bool{
		"the": true, "and": true, "for": true, "with": true, "this": true,
		"that": true, "from": true, "are": true, "was": true, "not": true,
	}
)

// tokenize splits a query into two classes of matchable terms.
//
// 强词(strong): ASCII 词与数字，长度>=2。如 ssrf / jwt / idor / api / crackme。
//   它们是语义锚点，撞词概率低——"ssrf" 出现在某个技能里，就是真的相关。
//
// 弱词(weak): 汉字 bigram。如 "渗透测试" → 渗透, 透测, 测试。
//   它们撞词概率【极高】：实测 "产出"(产出清单 vs 产出合法输入)、"接口"、"等"
//   这类字面重合会把不相干的技能拉进召回范围。中文 bigram 单独出现时只是巧合，
//   必须【同字段多个 bigram 互相印证】才算真的语义重合。
//
// 这个区分是踩过坑换来的：去重评分那边因为用字面相似度判"同一个洞"，换种措辞
// 就漏判；这边用字面相似度选"相关技能"，撞两个字就误召。两边是同一个病。
func tokenize(q string) (strong, weak []string) {
	q = strings.ToLower(q)
	seen := map[string]bool{}
	addStrong := func(t string) {
		if t != "" && !seen[t] {
			seen[t] = true
			strong = append(strong, t)
		}
	}
	addWeak := func(t string) {
		if t != "" && !seen[t] {
			seen[t] = true
			weak = append(weak, t)
		}
	}
	for _, w := range wordRe.FindAllString(q, -1) {
		if len(w) >= 2 && !stopSet[w] {
			addStrong(w)
		}
	}
	for _, run := range hanRe.FindAllString(q, -1) {
		r := []rune(run)
		if len(r) == 1 {
			addWeak(run)
			continue
		}
		// Bigrams: "渗透测试" → 渗透, 透测, 测试.
		for i := 0; i+1 < len(r); i++ {
			addWeak(string(r[i : i+2]))
		}
	}
	return strong, weak
}

// tokens returns all matchable terms (strong first). Kept for callers that
// don't care about the distinction.
func tokens(q string) []string {
	strong, weak := tokenize(q)
	return append(strong, weak...)
}

// weakCorroboration is how many distinct bigrams must land in the SAME field
// before weak hits there count at all.
//
// One lone bigram is a coincidence ("产出" in "产出清单" vs "产出合法输入").
// Two or more distinct bigrams in one field is real semantic overlap. The gate
// is what kills the coincidence; the per-hit scoring below (at reduced weight)
// is what keeps a body that genuinely discusses the query highly ranked.
const weakCorroboration = 2

// weakFieldWeight is the per-hit weight of a corroborated bigram hit, by field.
// Bigrams are noisy, so they weigh less than a strong (latin/digit) term — but
// they are not worthless: many of them in one body is a strong signal.
var weakFieldWeight = map[string]int{
	"name": 2,
	"desc": 1,
	"body": 1,
}

// nameWordSet splits a name (skill dir name, memory slug) into its words.
//
// Names are hyphen/underscore separated ("crackme-go-keygen", "jwt-secret-
// bruteforce-fallback"). Matching a query term against the name must respect
// those boundaries: a plain substring test lets the query term "gen" (from an
// unrelated endpoint like /api/gen/apply) match "keygen" and drag a
// binary-reverse skill into a web-injection task.
func nameWordSet(name string) map[string]bool {
	out := map[string]bool{}
	for _, w := range strings.FieldsFunc(strings.ToLower(name), func(r rune) bool {
		switch r {
		case '-', '_', '.', '/', '\\', ' ', ':', '+', '@':
			return true
		}
		return false
	}) {
		if w != "" {
			out[w] = true
		}
	}
	return out
}

// strongNameMatch reports whether a strong (latin/digit) query term matches a
// name field.
//
// Short terms must match a whole word: "gen" is not "keygen", "go" is not
// "crackme-go". Long terms (>= 4 chars) may match anywhere, because a
// 4+ character accidental substring hit is rare while legitimate hits like
// "x_forwarded_for" or "ssrf" inside a longer slug are common.
func strongNameMatch(words map[string]bool, name, term string) bool {
	if words[term] {
		return true
	}
	return len(term) >= 4 && strings.Contains(name, term)
}

// scoreFields scores a query (split into strong/weak terms) against three
// fields with weights name 3 / desc 2 / body 1.
//
// Strong terms score per-hit (they are reliable anchors). Weak terms need
// corroboration inside their field before they count at all, and then score
// per-hit at a reduced weight.
func scoreFields(strong, weak []string, name, desc, body string) int {
	name = strings.ToLower(name)
	desc = strings.ToLower(desc)
	body = strings.ToLower(body)
	words := nameWordSet(name)

	s := 0
	for _, t := range strong {
		if strongNameMatch(words, name, t) {
			s += 3
		}
		if strings.Contains(desc, t) {
			s += 2
		}
		if strings.Contains(body, t) {
			s++
		}
	}

	// Weak terms: count DISTINCT hits per field; a field only contributes once
	// its hits corroborate each other.
	nameHits, descHits, bodyHits := 0, 0, 0
	for _, t := range weak {
		if strings.Contains(name, t) {
			nameHits++
		}
		if strings.Contains(desc, t) {
			descHits++
		}
		if strings.Contains(body, t) {
			bodyHits++
		}
	}
	if nameHits >= weakCorroboration {
		s += nameHits * weakFieldWeight["name"]
	}
	if descHits >= weakCorroboration {
		s += descHits * weakFieldWeight["desc"]
	}
	if bodyHits >= weakCorroboration {
		s += bodyHits * weakFieldWeight["body"]
	}
	return s
}

// scoreMemory mirrors the upstream weighting (name 3 / description 2 / body 1)
// but is bigram-aware, so Chinese queries actually rank.
//
// Chinese bigrams are scored as corroborated GROUPS rather than per-hit —
// see scoreFields for why (a lone bigram like "产出" is a coincidence, not a
// signal).
func scoreMemory(m memory.Memory, strong, weak []string) int {
	return scoreFields(strong, weak, m.Name+" "+string(m.Type), m.Description, m.Content)
}

// relevant returns up to max memories matching q, best first, recency breaking
// ties. Falls back to newest-first when the query has no usable terms.
func (m *memoryStore) relevant(q string, max int) []memory.Memory {
	if m == nil || m.store == nil {
		return nil
	}
	all, err := m.store.Scan()
	if err != nil || len(all) == 0 {
		return nil
	}
	strong, weak := tokenize(q)
	if len(strong) == 0 && len(weak) == 0 && max > 0 {
		if len(all) > max {
			all = all[:max]
		}
		return all
	}
	type scored struct {
		mem memory.Memory
		s   int
	}
	var ranked []scored
	for _, x := range all {
		if v := scoreMemory(x, strong, weak); v > 0 {
			ranked = append(ranked, scored{x, v})
		}
	}
	sort.SliceStable(ranked, func(i, j int) bool {
		if ranked[i].s != ranked[j].s {
			return ranked[i].s > ranked[j].s
		}
		return ranked[i].mem.ModTime.After(ranked[j].mem.ModTime)
	})
	if max > 0 && len(ranked) > max {
		ranked = ranked[:max]
	}
	out := make([]memory.Memory, 0, len(ranked))
	for _, r := range ranked {
		out = append(out, r.mem)
	}
	return out
}

// save persists a memory and rebuilds the index.
func (m *memoryStore) save(mem memory.Memory) error {
	m.mu.Lock()
	defer m.mu.Unlock()
	return m.store.Save(mem)
}

// list returns every memory, newest first.
func (m *memoryStore) list() ([]memory.Memory, error) {
	if m == nil || m.store == nil {
		return nil, nil
	}
	return m.store.Scan()
}

// index returns the MEMORY.md content for the system prompt.
func (m *memoryStore) index() string {
	if m == nil || m.store == nil {
		return ""
	}
	return m.store.Index()
}

// renderForInjection formats recalled memories for the conversation.
func renderForInjection(mems []memory.Memory) string {
	if len(mems) == 0 {
		return ""
	}
	var b strings.Builder
	b.WriteString("相关长期记忆(此前沉淀,可直接借鉴;涉及具体目标时请先核实当前环境):\n")
	now := time.Now()
	for _, x := range mems {
		b.WriteString("\n--- " + x.Name + " (" + memory.Age(x, now) + ") ---\n")
		if d := strings.TrimSpace(x.Description); d != "" {
			b.WriteString(d + "\n")
		}
		b.WriteString(strings.TrimSpace(x.Content) + "\n")
	}
	return b.String()
}

// ensureDir creates the memory directory so the agent's first write can't fail
// on a missing parent.
func (m *memoryStore) ensureDir() error {
	dir := m.Dir()
	if dir == "" {
		return nil
	}
	return os.MkdirAll(dir, 0o755)
}

// memoryStore returns the server's long-term memory store, creating it lazily
// under <dataDir>/memory on first use. nil when the server has no data dir
// (unit tests build a bare Server).
func (s *Server) memoryStore() *memoryStore {
	if s.mem != nil {
		return s.mem
	}
	if s.m == nil || strings.TrimSpace(s.m.dir) == "" {
		return nil
	}
	ms := newMemoryStore(filepath.Join(s.m.dir, "memory"))
	if err := ms.ensureDir(); err != nil {
		log.Printf("[memory] 创建记忆目录失败: %v", err)
	}
	s.mem = ms
	return ms
}

// recallFor prepends the memories relevant to queryIn to msg. Returns msg
// unchanged when the store is empty/unavailable or nothing matches, so a fresh
// install behaves exactly as before. agentKey is accepted for future per-agent
// scoping and logging; the store itself is global (knowledge is shared).
func (s *Server) withRecalledMemory(agentKey, msg string) string {
	ms := s.memoryStore()
	if ms == nil {
		return msg
	}
	mems := ms.relevant(msg, maxRecallMemories)
	if len(mems) == 0 {
		return msg
	}
	block := renderForInjection(mems)
	if block == "" {
		return msg
	}
	return block + "\n---\n\n" + msg
}

// maxRecallMemories caps how many memories are auto-injected per turn. Kept small:
// memories are hints, not a knowledge dump, and every one costs prompt tokens.
const maxRecallMemories = 5
