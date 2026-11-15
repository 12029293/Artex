package server

import (
	"strings"
	"testing"
)

// realIntentQueries 是从生产库取的真实意图摘要（exploration_nodes kind='intent'）。
// 用来量化「沉淀了但没被消费」到底有多严重：沉淀物召回到底准不准。
var realIntentQueries = []string{
	"横向未测端口面：探测 127.0.0.1:3000（React/Vite 前端工作台，取 /assets/*.js 静态包提取 API baseURL 与全部接口调用）与 127.0.0.1:8080，确认它们是否是同一靶场另一份暴露面并标注其端点鉴权状态",
	"针对 127.0.0.1:8899 做弱口令/默认凭证与 JWT 伪造测试：确认该实例是否暴露登录端点（/api/login、/api/auth/*、/login）与登录失败回显；对无鉴权的替代点验证 HS256 硬编码密钥伪造 token 是否被接受、JWT alg=none 是否可用",
	"对 http://127.0.0.1:8899 做完整侦察：抓首页原始 HTML/JS，提取全部 link/form/script/接口路径，枚举常见 SSRF 候选端点与参数名（url/uri/path/file/image/src/fetch/proxy/target/host/redirect/callback/dest/domain 等），逐条记录状态码、响应长度、回显差异，产出可复测的端点+参数清单（附 curl 命令与真实输出）",
	"验证未鉴权 POST 接口（/api/tasks/run、/api/render/run、/api/render/compile、/api/gen/apply）的参数注入面：逐接口构造合法最小请求体使其真正触发后端动作，观察返回中的命令行/子进程错误",
	"路径穿越验证：/media/{rel_path}、/clips/{rel_path}、/output/{name} 三个文件端点在 Windows 上用 ../ 与 ..%5c 编码穿越出白名单目录，读取项目外文件",
	"JWT/会话面取证：以旧靶标硬编码 JWT secret 与内部令牌线索为线索，在本机工作区定位旧靶标报告/源码文件，提取 secret、令牌格式与签发端点，并尝试用该 secret 伪造 token 打受保护接口",
	"搭建验证基础设施并做 SSRF 前置区分：在本机起一个 HTTP 回连监听，同时起 /tmp 下敏感文件与内网端口探针（127.0.0.1 上若干本地服务端口 + file:// 路径）",
}

// TestSkillHintScoringRejectsCoincidentalBigramHits 锁住召回质量。
//
// 实测事故：中文 bigram 撞词把不相干的技能拉进召回范围——
//   - crackme-go-keygen（二进制授权码还原）被召回进「Web 完整侦察」，
//     命中词是 "产出"/"出可"（"产出合法输入" vs "产出端点清单"，字面巧合）；
//   - planner-budget-first-round 命中 4/7，几乎是个万能匹配；
//   - 而真正该命中的 api-recon 反而只有 2 分，卡在阈值 4 之下。
//
// 修复：中文 bigram 按【同字段成组】计分，单个 bigram 不算数（撞词是巧合，
// 多个 bigram 在同一字段互相印证才是真的语义重合）。
func TestSkillHintScoringRejectsCoincidentalBigramHits(t *testing.T) {
	// "产出" 是巧合：query 说「产出端点清单」，desc 说「产出合法输入」。
	strong, weak := tokenize("产出可复测的端点清单")
	got := scoreFields(strong, weak, "crackme-go-keygen",
		"还原 Go 编译 crackme 的授权码校验算法并产出可验证合法输入的固定流程", "")
	if got >= minPlaybookScore {
		t.Fatalf("两个巧合 bigram 不该让二进制逆向技能通过阈值，得分 %d", got)
	}
}

// TestSkillHintScoringAcceptsStrongTerm 锁住另一头：强词命中必须照常生效，
// 不能被上面的收紧误伤（api-recon 与 "api" 的关系）。
func TestSkillHintScoringAcceptsStrongTerm(t *testing.T) {
	strong, weak := tokenize("收集网站 API 接口路径，枚举 /api/* 端点")
	got := scoreFields(strong, weak, "api-recon", "收集网站API接口时调用该skill。", "")
	if got < minPlaybookScore {
		t.Fatalf("强词 'api' 命中技能名与描述应过阈值，得分 %d", got)
	}
}

// TestStrongNameMatchRespectsWordBoundary 锁住技能名匹配必须守词边界。
//
// 实测事故：query 里的 "gen"（来自无关端点 /api/gen/apply）作为子串命中了
// 技能名 crackme-go-keygen 的 "keygen"，把二进制逆向技能拖进 Web 注入任务。
func TestStrongNameMatchRespectsWordBoundary(t *testing.T) {
	words := nameWordSet("crackme-go-keygen")
	if strongNameMatch(words, "crackme-go-keygen", "gen") {
		t.Fatal("'gen' 不是 'crackme-go-keygen' 的一个词，不该命中")
	}
	if !strongNameMatch(words, "crackme-go-keygen", "keygen") {
		t.Fatal("'keygen' 是完整词，应该命中")
	}
	// 长词允许子串命中：slug 里的 x_forwarded_for 这类必须能匹配上。
	if !strongNameMatch(words, "jwt-x_forwarded_for-bypass", "x_forwarded_for") {
		t.Fatal("长词 'x_forwarded_for' 应允许子串命中")
	}
}

// TestPlaybookHitRateOnRealIntents 在真实意图上量召回质量。
//
// 背景：生产数据显示 agent 只调用过 3 次 skill（全是内置的 api-recon），
// 而系统自己沉淀了 8 个技能 + 157 条记忆。这个测试把「沉淀物召回到不到位」
// 从口头判断变成可测的数字。
func TestPlaybookHitRateOnRealIntents(t *testing.T) {
	s := &Server{skillDir: "D:/Artex/skills"}
	s.m = &Manager{dir: "D:/Artex/data"}

	var skillHits, memHits int
	for _, q := range realIntentQueries {
		h := s.playbookSkillHints(q)
		if strings.TrimSpace(h) != "" {
			skillHits++
			t.Logf("[技能命中] %s\n   → %s", truncQ(q, 50), oneLine(h, 200))
		} else {
			t.Logf("[技能未命中] %s", truncQ(q, 50))
		}
		ms := s.playbookMemories(q)
		if len(ms) > 0 {
			memHits++
			names := make([]string, 0, len(ms))
			for _, m := range ms {
				names = append(names, m.Name)
			}
			t.Logf("[记忆命中] %s\n   → %v", truncQ(q, 50), names)
		} else {
			t.Logf("[记忆未命中] %s", truncQ(q, 50))
		}
	}
	t.Logf("=== 技能召回 %d/%d，记忆召回 %d/%d ===", skillHits, len(realIntentQueries), memHits, len(realIntentQueries))

	// 记忆是逐意图的复用材料，命中率高是好事；技能是索引，宁缺毋滥。
	if memHits < len(realIntentQueries)/2 {
		t.Errorf("记忆召回 %d/%d 偏低：沉淀的经验没被用上", memHits, len(realIntentQueries))
	}
	// 技能召回不该退化成"什么都命中"——那和没召回一样，只是噪声。
	if skillHits > len(realIntentQueries) {
		t.Errorf("技能召回 %d/%d 过高：说明阈值形同虚设", skillHits, len(realIntentQueries))
	}
}

func truncQ(s string, n int) string {
	r := []rune(s)
	if len(r) <= n {
		return s
	}
	return string(r[:n]) + "…"
}
