package server

// playbook_test.go 覆盖「经验回灌」的三个要害:
//  1. 中文查询必须能召回(纯英文分词的历史实现召回不到,这是本功能的立身之本);
//  2. 弱匹配必须被丢掉——错误经验比没有经验更贵;
//  3. 记忆列表为空/目录不存在时必须返回空串(新装环境行为与改动前完全一致)。

import (
	"os"
	"path/filepath"
	"strings"
	"testing"

	"github.com/Autumn-27/norma/memory"
)

func newTestPlaybookServer(t *testing.T) *Server {
	t.Helper()
	dir := t.TempDir()
	s := &Server{m: &Manager{dir: dir}}
	if err := s.memoryStore().ensureDir(); err != nil {
		t.Fatalf("ensureDir: %v", err)
	}
	return s
}

func seedMemory(t *testing.T, s *Server, name, desc, content string) {
	t.Helper()
	err := s.memoryStore().save(memory.Memory{
		Name:        name,
		Description: desc,
		Type:        memory.TypeFeedback,
		Content:     content,
	})
	if err != nil {
		t.Fatalf("save %s: %v", name, err)
	}
}

func TestPlaybookRecallsChineseLesson(t *testing.T) {
	s := newTestPlaybookServer(t)
	seedMemory(t, s, "turnstile-token-harvest",
		"Cloudflare Turnstile 站点的注册链路可复用做法",
		"适用场景：目标登录/注册页挂了 Turnstile。做法：用无头浏览器执行页面 JS，回收 token 后直接提交接口。失效条件：站点校验 token 与 IP 绑定。")

	block := s.playbookBlock("对 https://example.com 的注册接口做注册机，需要过 Turnstile 人机验证")
	if block == "" {
		t.Fatal("中文查询未召回任何经验：bigram 检索链路断了")
	}
	if !strings.Contains(block, "turnstile-token-harvest") {
		t.Fatalf("召回内容不是预期记忆:\n%s", block)
	}
	if !strings.Contains(block, "系统自动检索") {
		t.Fatal("缺少「这是历史经验、需自证」的口径说明，agent 可能盲信")
	}
}

func TestPlaybookDropsWeakMatch(t *testing.T) {
	s := newTestPlaybookServer(t)
	// 与查询只有一个人工共用的泛词「接口」，不该被注入。
	seedMemory(t, s, "unrelated", "完全无关的一条", "讲的是打印机固件提取。")
	if block := s.playbookBlock("做注册机"); block != "" {
		t.Fatalf("弱匹配被注入，会误导 agent:\n%s", block)
	}
}

func TestPlaybookEmptyStoreIsSilent(t *testing.T) {
	s := newTestPlaybookServer(t)
	if block := s.playbookBlock("任意目标 https://foo.test 的渗透"); block != "" {
		t.Fatalf("空记忆库必须返回空串，实际:\n%s", block)
	}
	if block := s.playbookBlock(""); block != "" {
		t.Fatal("空查询必须返回空串")
	}
}

func TestPlaybookTruncatesLongBody(t *testing.T) {
	s := newTestPlaybookServer(t)
	body := strings.Repeat("渗透测试复盘结论。", 500) // 远超上限
	seedMemory(t, s, "long-lesson", "超长经验用于验证截断", body)
	block := s.playbookBlock("渗透测试复盘结论")
	if block == "" {
		t.Fatal("应召回")
	}
	if len([]rune(block)) > maxPlaybookMemoryChars+800 {
		t.Fatalf("超长正文未截断，注入会挤爆窗口: %d 字符", len([]rune(block)))
	}
	if !strings.Contains(block, "已截断") {
		t.Fatal("截断处应有提示，否则 agent 会以为看到了全文")
	}
}

func TestPlaybookSkillHintsFromDir(t *testing.T) {
	s := newTestPlaybookServer(t)
	skillDir := t.TempDir()
	s.skillDir = skillDir
	sub := filepath.Join(skillDir, "js-reverse")
	if err := os.MkdirAll(sub, 0o755); err != nil {
		t.Fatal(err)
	}
	md := "---\nname: js-reverse\ndescription: 前端 JS 逆向与加密参数还原\n---\n正文\n"
	if err := os.WriteFile(filepath.Join(sub, "SKILL.md"), []byte(md), 0o644); err != nil {
		t.Fatal(err)
	}
	hints := s.playbookSkillHints("目标站有前端加密参数，需要 JS 逆向还原")
	if hints == "" {
		t.Fatal("技能索引未命中，agent 会自己去瞎猜而不是读技能")
	}
	if !strings.Contains(hints, "js-reverse") {
		t.Fatalf("命中内容不对:\n%s", hints)
	}
}
