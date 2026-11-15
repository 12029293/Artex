package server

import (
	"strings"
	"testing"

	"github.com/Autumn-27/norma/memory"
	actool "github.com/Autumn-27/norma/tool"
)

// resultText flattens a tool result's text blocks for assertions.
func resultText(res actool.Result) string {
	var b strings.Builder
	for _, c := range res.Content {
		b.WriteString(c.Text)
	}
	return b.String()
}

// newTestMemory builds a memory store in a temp dir and seeds a few entries.
func newTestMemory(t *testing.T) *memoryStore {
	t.Helper()
	ms := newMemoryStore(t.TempDir())
	seed := []memory.Memory{
		{Name: "jwt-weak-key", Description: "JWT 弱密钥可离线爆破", Type: memory.TypeProject,
			Content: "遇到 JWT 先看 alg,HS256 用常见字典离线爆破 secret。"},
		{Name: "waf-bypass", Description: "目标前置 WAF 时的绕行思路", Type: memory.TypeFeedback,
			Content: "被拦截时先降速、换编码,不要连续同 payload 重放。"},
		{Name: "nmap-timing", Description: "扫描节奏", Type: memory.TypeReference,
			Content: "内网目标用 -T4 --min-rate 3000;外网目标降到 -T2。"},
	}
	for _, m := range seed {
		if err := ms.save(m); err != nil {
			t.Fatal(err)
		}
	}
	return ms
}

// The upstream norma tokenizer is ASCII-only, so a pure-Chinese query returns
// nothing. Our bigram-aware ranker must surface the right memory.
func TestMemoryRelevantCJK(t *testing.T) {
	ms := newTestMemory(t)

	got := ms.relevant("弱密钥爆破", 5)
	if len(got) == 0 {
		t.Fatal("中文查询必须能命中(U+ 上游纯英文分词会返回空)")
	}
	if got[0].Name != "jwt-weak-key" {
		t.Fatalf("最相关应排第一, got %q", got[0].Name)
	}

	// A Chinese query that only matches a different memory.
	got = ms.relevant("WAF 被拦截怎么办", 5)
	if len(got) == 0 || got[0].Name != "waf-bypass" {
		var names []string
		for _, g := range got {
			names = append(names, g.Name)
		}
		t.Fatalf("WAF 查询应命中 waf-bypass, got %v", names)
	}
}

// English queries must keep working exactly as designed.
func TestMemoryRelevantASCII(t *testing.T) {
	ms := newTestMemory(t)
	got := ms.relevant("nmap timing", 5)
	if len(got) == 0 || got[0].Name != "nmap-timing" {
		var names []string
		for _, g := range got {
			names = append(names, g.Name)
		}
		t.Fatalf("英文查询应命中 nmap-timing, got %v", names)
	}
}

// tokens must produce Han bigrams (and keep single Han chars).
func TestTokensHanBigrams(t *testing.T) {
	got := tokens("渗透测试")
	want := []string{"渗透", "透测", "测试"}
	if len(got) != len(want) {
		t.Fatalf("got %v want %v", got, want)
	}
	for i := range want {
		if got[i] != want[i] {
			t.Fatalf("got %v want %v", got, want)
		}
	}
	if got := tokens("扫"); len(got) != 1 || got[0] != "扫" {
		t.Fatalf("单字中文应保留, got %v", got)
	}
	// Mixed queries keep both halves.
	mixed := tokens("JWT 弱密钥")
	if len(mixed) < 3 {
		t.Fatalf("混合查询应同时产出英文词与中文 bigram, got %v", mixed)
	}
}

// An empty query degrades to newest-first instead of returning nothing.
func TestMemoryRelevantEmptyQuery(t *testing.T) {
	ms := newTestMemory(t)
	got := ms.relevant("   ", 2)
	if len(got) != 2 {
		t.Fatalf("空查询应回退到最近若干条, got %d", len(got))
	}
}

// A memory written through the tool must be recallable through the tool.
func TestMemoryToolsRoundTrip(t *testing.T) {
	s := newLearnerServer(t)
	rec, recall := s.toolRecordMemory(), s.toolRecallMemory()

	res, err := rec.Call(t.Context(), jsonRaw(t, map[string]any{
		"name":        "idor-pattern",
		"description": "越权测试先枚举自增 ID",
		"type":        "feedback",
		"content":     "发现 /api/user/1001 这类接口时,先用相邻 ID 判断是否有对象级授权缺失。",
	}), nil)
	if err != nil || res.IsError {
		t.Fatalf("record failed: %+v err=%v", res, err)
	}

	res, err = recall.Call(t.Context(), jsonRaw(t, map[string]any{"query": "越权 ID"}), nil)
	if err != nil || res.IsError {
		t.Fatalf("recall failed: %+v err=%v", res, err)
	}
	text := resultText(res)
	if !strings.Contains(text, "idor-pattern") {
		t.Fatalf("召回内容里应有刚写的记忆, got %q", text)
	}
}

// Missing required arguments are rejected with a tool error, not a panic.
func TestMemoryToolsValidateArgs(t *testing.T) {
	s := newLearnerServer(t)
	res, err := s.toolRecordMemory().Call(t.Context(), jsonRaw(t, map[string]any{"name": "x"}), nil)
	if err != nil {
		t.Fatal(err)
	}
	if !res.IsError {
		t.Fatal("缺 content 必须报错")
	}
}

// Unknown type falls back to project rather than failing the write.
func TestMemoryRecordDefaultsType(t *testing.T) {
	s := newLearnerServer(t)
	ms := s.memoryStore()
	if _, err := s.toolRecordMemory().Call(t.Context(), jsonRaw(t, map[string]any{
		"name": "no-type", "content": "正文", "type": "nonsense",
	}), nil); err != nil {
		t.Fatal(err)
	}
	got, err := ms.store.Read("no-type")
	if err != nil {
		t.Fatal(err)
	}
	if got.Type != memory.TypeProject {
		t.Fatalf("未知 type 应回退 project, got %q", got.Type)
	}
}
