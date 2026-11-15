package server

// target_pick_test.go 用真实任务文本回放，锁住「别把参考链接当靶标」这条。
// 第一条用例直接来自线上日志（task 14），是真实事故的回归测试。

import "testing"

func TestPickTargetTextRealWorldTask14(t *testing.T) {
	// 原样取自 runlogs/artex.err.log 里 task 14 的描述+目标拼接。
	text := "https://github.com/ludwigxs/muse-register参考这个项目，帮我写个注册机，如果能用临时邮箱就用临时邮箱。" +
		"https://github.com/12029293/DBDA-pool临时邮箱我存在这里了。" +
		"https://api.iprocket.io/api?username=x&password=y&cc=ROW&ips=1 " +
		"这是我的代理ip的API 帮我写个注册机，成功率要高"
	// 三个链接全是参考/工具（两个 github 仓库 + 一个代理 API），没有真靶标。
	// 正确行为是【不挑】：pickTargetURL 返回 false，pickTargetText 原样透传，
	// 由上层解析后判定 host 是工具类而拒绝种站（见 TestSeedRejectsReferenceHost）。
	if u, ok := pickTargetURL(text); ok {
		t.Fatalf("全是参考链接时不该挑出任何目标，却挑了 %s（score 应全为负）", u)
	}
	// 反面保证：透传后若强行解析，拿到的第一个 host 必须被判为工具类，
	// 这样 seed() 会拒绝种站而不是种到 github 上。
	_, host, _, ok := parseTarget(pickTargetText(text))
	if !ok {
		t.Fatal("回退文本应仍可解析出 host（交给 seed 的 reference 守卫拦截）")
	}
	if !isReferenceHost(host) {
		t.Fatalf("事故文本解析出的 host=%q 未被识别为工具类，会被错误种为目标", host)
	}
}

func TestPickTargetTextPrefersExplicitTarget(t *testing.T) {
	text := "参考这个项目 https://github.com/foo/bar 的实现，目标是 https://shop.example.com/login 的注册接口"
	got := pickTargetText(text)
	if got != "https://shop.example.com/login" {
		t.Fatalf("应选「目标是」后面的链接, 实际: %s", got)
	}
}

func TestPickTargetTextSkipsTempMailBeforeTarget(t *testing.T) {
	text := "临时邮箱用 https://mail.tm/api ，靶标是 https://app.victim.test"
	if got := pickTargetText(text); got != "https://app.victim.test" {
		t.Fatalf("临时邮箱被当成目标: %s", got)
	}
}

func TestPickTargetTextFallsBackToFirstLink(t *testing.T) {
	// 没有任何信号词时保持旧行为（第一个链接），保证不改变既有任务表现。
	text := "https://only.example.com/path 做一下"
	if got := pickTargetText(text); got != "https://only.example.com/path" {
		t.Fatalf("无信号时应退回第一个链接: %s", got)
	}
}

func TestPickTargetTextNoLinkPassesThrough(t *testing.T) {
	text := "192.168.1.10:8080 这个站"
	if got := pickTargetText(text); got != text {
		t.Fatalf("无链接时应原样返回，交给后续解析: %s", got)
	}
}
