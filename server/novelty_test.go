package server

import (
	"testing"
)

// TestNormalizeEndpointCollapsesObjectIDs 锁住端点归一化。
//
// 为什么要归一：/api/orders/1 与 /api/orders/2 是同一个攻击面、同一类洞，
// 只是换了受害者。按实例算新颖度时它们是两个"新发现"，于是新颖度永远降不下来
// （实测长期横盘在 50% 上下），系统会一直以为自己还在进步，也就永远不觉得
// 该换难度。归一后它们塌成同一个方法键，新颖度才可能真的归零。
func TestNormalizeEndpointCollapsesObjectIDs(t *testing.T) {
	cases := []struct{ in, want string }{
		{"/api/orders/1", "/api/orders/{id}"},
		{"/api/orders/123", "/api/orders/{id}"},
		{"/admin", "/admin"},
		{"/api/fetch", "/api/fetch"},
		{"/api/orders", "/api/orders"},
		{"/media/9f3a-88b2-4c11", "/media/{id}"},
	}
	for _, c := range cases {
		if got := normalizeEndpoint(c.in); got != c.want {
			t.Errorf("normalizeEndpoint(%q)=%q，期望 %q", c.in, got, c.want)
		}
	}
}

// TestFindingMethodKeyTreatsDifferentVictimsAsSameMethod 锁住方法级键的行为。
func TestFindingMethodKeyTreatsDifferentVictimsAsSameMethod(t *testing.T) {
	a := findingMethodKey("订单 1 存在越权可读他人订单", "GET /api/orders/1 返回他人数据")
	b := findingMethodKey("订单 2 存在越权可读他人订单", "GET /api/orders/2 返回他人数据")
	if a == "" || b == "" {
		t.Fatal("方法键不应为空")
	}
	if a != b {
		t.Fatalf("换受害者 id 不该算新方法：%q vs %q", a, b)
	}
	// 实例键仍然区分它们（那是"覆盖面变大"的信号）。
	if findingKey("订单 1 存在越权", "GET /api/orders/1") == findingKey("订单 2 存在越权", "GET /api/orders/2") {
		t.Fatal("实例键应区分不同受害者")
	}
}

// TestFindingMethodKeySeparatesDifferentTechniques 锁住另一头：真不同的方法
// 必须产生不同的键，否则"学会新打法"会被误判成复读。
func TestFindingMethodKeySeparatesDifferentTechniques(t *testing.T) {
	idor := findingMethodKey("越权读取他人订单", "GET /api/orders/1")
	ssrf := findingMethodKey("SSRF 打内网", "GET /api/fetch?url=http://127.0.0.1/x")
	if idor == ssrf {
		t.Fatal("不同漏洞类型不该产生同一个方法键")
	}
	// 同类型但不同端点家族 = 不同方法（不同的攻击面）。
	other := findingMethodKey("越权读取用户资料", "GET /api/user/profile")
	if idor == other {
		t.Fatal("同类型但不同端点家族应是不同方法键")
	}
}
