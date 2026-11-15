package server

// 目标站点种子解析:从「描述 + 目标」整段自然语言里挑出【真正的测试目标】。
//
// 为什么需要专门做这件事:
//   原来的做法是「拿拼接后的整段文本,取第一个能解析成 URL 的东西」。任务描述里
//   经常混着参考仓库、临时邮箱服务、代理 API 等一大堆链接,于是常常把第一个链接
//   ——比如一个 github 参考项目——当成目标站点种下去。日志里 task 14/15 就是这个
//   结果:`[seed] task 14: 目标站点 https://github.com`,整个任务的资产图从第一天
//   就长在错误的主机上,后面无论 worker 怎么努力都在打错的目标。
//
// 取舍:不做 LLM 调用。建任务是同步路径,多加一次模型调用会拖慢建任务,而且失败时
// 还得再兜底一层。这里用「信号词 + 位置 + 域名先验」的确定性打分,够用且可预测、
// 可测试;判断不了时退回旧行为(第一个链接),不改变任何既有任务的表现。

import (
	"net/url"
	"strings"
)

// Hosts that show up in task text as TOOLS or REFERENCES far more often than as
// targets. A link to one of these is almost always "look at this repo / use this
// temp-mail service", not "attack this site".
var referenceHostSuffixes = []string{
	"github.com", "gitlab.com", "gitee.com", "bitbucket.org",
	"raw.githubusercontent.com", "gist.github.com",
	"pypi.org", "npmjs.com", "crates.io", "hub.docker.com",
	"stackoverflow.com", "medium.com", "juejin.cn", "csdn.net", "zhihu.com",
	"youtube.com", "youtu.be", "twitter.com", "x.com",
	"openai.com", "anthropic.com", "deepseek.com",
	// 代理 / 邮箱 / 工具类服务：任务是「用它们」，不是「打它们」。
	"iprocket.io", "mail.tm", "temp-mail.org", "10minutemail.com",
	"cloudflare.com", "jsdelivr.net", "unpkg.com",
}

// Host labels that mark a service endpoint as tooling rather than a target.
// Matched against any label of the hostname (api.iprocket.io → api, iprocket, io).
var toolHostLabels = map[string]bool{
	"api": true, "proxy": true, "proxies": true, "mail": true, "smtp": true,
	"temp": true, "tempmail": true, "cdn": true, "static": true, "assets": true,
}

// Words that, appearing right before a link, mark it as the real target.
var targetLeadWords = []string{
	"目标", "靶标", "靶场", "站点", "网站", "地址", "测试对象",
	"target", "scope", "in-scope", "url:",
}

// Words that, appearing right before a link, mark it as a tool/reference.
var referenceLeadWords = []string{
	"参考", "参照", "仿照", "看看这个", "这个项目", "开源项目", "项目地址",
	"文档", "教程", "临时邮箱", "邮箱池", "代理", "代理ip", "api 文档",
	"reference", "example", "docs", "repo",
}

// urlCandidate is one link found in the text plus where it appeared.
type urlCandidate struct {
	url   string
	host  string
	start int // byte offset of the link in the text
}

// extractURLCandidates finds http(s):// links in order of appearance.
func extractURLCandidates(text string) []urlCandidate {
	locs := reURL.FindAllStringIndex(text, -1)
	out := make([]urlCandidate, 0, len(locs))
	for _, loc := range locs {
		raw := text[loc[0]:loc[1]]
		u, err := url.Parse(raw)
		if err != nil || u.Hostname() == "" {
			continue
		}
		out = append(out, urlCandidate{
			url:   raw,
			host:  strings.ToLower(u.Hostname()),
			start: loc[0],
		})
	}
	return out
}

// isReferenceHost reports whether host looks like a code/tool host rather than a
// target. Matched on suffix so cdn.github.com / user.github.io style hosts count.
func isReferenceHost(host string) bool {
	h := strings.ToLower(strings.TrimPrefix(host, "www."))
	for _, sfx := range referenceHostSuffixes {
		if h == sfx || strings.HasSuffix(h, "."+sfx) {
			return true
		}
	}
	// api.x.com / proxy.x.com / mail.x.com：服务端点，不是被测站点。
	// 只看第一个标签，避免把业务子域（如 static-shop.example.com）误伤——那种
	// 情况第一个标签是 static-shop 而不是 static。
	if i := strings.IndexByte(h, '.'); i > 0 {
		if toolHostLabels[h[:i]] {
			return true
		}
	}
	return false
}

// leadContext returns the ~24 characters immediately before pos, for signal-word
// matching ("参考这个项目 https://..." → the link is a reference).
func leadContext(text string, pos int) string {
	const window = 24
	if pos <= 0 {
		return ""
	}
	start := pos - window
	if start < 0 {
		start = 0
	}
	// Cut on a rune boundary: the window is byte-counted, keep it valid UTF-8.
	for start < pos && !isRuneStart(text[start]) {
		start++
	}
	return strings.ToLower(text[start:pos])
}

// isRuneStart reports whether b starts a UTF-8 rune (not a continuation byte).
func isRuneStart(b byte) bool { return b&0xC0 != 0x80 }

// pickTargetURL chooses the most likely real target among the links in text.
//
// Scoring (higher wins; ties broken by first appearance):
//
//	+3  immediately preceded by a target word (目标 / 站点 / target …)
//	-3  immediately preceded by a reference word (参考 / 临时邮箱 / 代理 …)
//	-2  host is a known code/tool/reference host (github.com …)
//	+1  first link in the text (the old behaviour, kept as a weak prior only)
//
// Returns ok=false when the text has no link at all, so callers fall back to the
// non-URL (bare domain / IP) parsing path.
func pickTargetURL(text string) (string, bool) {
	cands := extractURLCandidates(text)
	if len(cands) == 0 {
		return "", false
	}
	best := cands[0]
	bestScore := pickTargetScore(text, cands[0], 0)
	for i, c := range cands[1:] {
		s := pickTargetScore(text, c, i+1)
		if s > bestScore {
			best, bestScore = c, s
		}
	}
	// 所有候选都是负分 = 文本里出现的全是参考/工具链接（github 仓库 + 临时邮箱 +
	// 代理 API 这种组合），没有一个是真靶标。此时【宁可不挑】——硬选一个错的会把
	// 整条资产图种到别人的服务上，比不种更糟。返回 false 让上层走域名/IP 解析，
	// 解析不出来就直接不建站点、交给人配 scope。
	if bestScore < 0 {
		return "", false
	}
	return best.url, true
}

// pickTargetScore scores one candidate. index is its position among candidates.
func pickTargetScore(text string, c urlCandidate, index int) int {
	score := 0
	lead := leadContext(text, c.start)
	for _, w := range targetLeadWords {
		if strings.Contains(lead, w) {
			score += 3
			break
		}
	}
	for _, w := range referenceLeadWords {
		if strings.Contains(lead, w) {
			score -= 3
			break
		}
	}
	if isReferenceHost(c.host) {
		score -= 2
	}
	if index == 0 {
		score++
	}
	return score
}

// pickTargetText returns the text to run the existing target parser over: the
// single best-scoring link when the text contains links, else the text verbatim
// (bare domain / IP cases).
func pickTargetText(text string) string {
	if u, ok := pickTargetURL(text); ok {
		return u
	}
	return text
}

// parseURLHost returns the lowercased hostname of a raw URL.
func parseURLHost(raw string) (string, error) {
	u, err := url.Parse(raw)
	if err != nil {
		return "", err
	}
	return strings.ToLower(u.Hostname()), nil
}
