package server

import (
	"os"
	"path/filepath"
	"strings"
	"testing"

	"github.com/Autumn-27/artex/db"
)

// TestEvolveDecisionEscalatesWhenTypeSpaceSaturated 锁住升档的核心判据。
//
// 实测事故：原来的判据是 novel==0（新颖度归零），这是个【死条件】——新颖度
// 相对全部历史 finding 算，而历史越积越多、端点写法一变就产生新键
// （/api/orders/1 vs /api/orders/2 vs /api/orders/{id}），所以新颖度只会
// 长尾衰减、永不归零。实测 4 小时跑 24 轮后 recentNovelty(3) 仍是 total=9
// novel=3，evolve 一次都没触发过，靶场永远停在 L1。
//
// 改用【漏洞类型空间饱和】：最近窗口没有开出任何全历史没见过的新类型，
// 说明这个靶场的坑摸完了，该换难度。
func TestEvolveDecisionEscalatesWhenTypeSpaceSaturated(t *testing.T) {
	recent := map[string]bool{"idor": true, "jwt": true, "ssrf": true, "xff": true}
	earlier := map[string]bool{"idor": true, "jwt": true, "ssrf": true, "xff": true, "lfi": true}
	escalate, reason := evolveDecision(12, recent, earlier, 1, 0, false)
	if !escalate {
		t.Fatalf("类型空间已饱和且无新类型，应升档；理由=%s", reason)
	}
	if !strings.Contains(reason, "饱和") {
		t.Fatalf("理由应说明饱和，实际=%s", reason)
	}
}

// TestEvolveDecisionHoldsWhenNewTypeFound 锁住另一头：还在开出新类型就别升。
// 靶场里还有没挖透的坑时换难度，等于主动放弃还没学会的东西。
func TestEvolveDecisionHoldsWhenNewTypeFound(t *testing.T) {
	recent := map[string]bool{"idor": true, "jwt": true, "ssrf": true, "xxe": true}
	earlier := map[string]bool{"idor": true, "jwt": true, "ssrf": true}
	escalate, reason := evolveDecision(12, recent, earlier, 1, 0, false)
	if escalate {
		t.Fatalf("开出了新类型(contains xxe)，不该升档；理由=%s", reason)
	}
	if !strings.Contains(reason, "xxe") {
		t.Fatalf("理由应点名新类型，实际=%s", reason)
	}
}

// TestEvolveDecisionCooldownPreventsSkip 锁住冷却：每一档都得认真打一遍。
//
// 没有冷却会跳级——L1 的漏洞【类型】和 L2 完全一样（IDOR/JWT/XFF/SSRF/重放），
// 升到 L2 后类型维度立刻又饱和，15 分钟内直接跳到 L3，中间那档白给。
func TestEvolveDecisionCooldownPreventsSkip(t *testing.T) {
	recent := map[string]bool{"idor": true, "jwt": true, "ssrf": true}
	earlier := map[string]bool{"idor": true, "jwt": true, "ssrf": true}
	escalate, reason := evolveDecision(12, recent, earlier, 1, 3, true)
	if escalate {
		t.Fatalf("冷却期内不该升档；理由=%s", reason)
	}
	if !strings.Contains(reason, "冷却") {
		t.Fatalf("理由应说明冷却中，实际=%s", reason)
	}
	// 冷却够了 → 允许升档
	escalate2, _ := evolveDecision(12, recent, earlier, 1, evolveCooldownTasks, true)
	if !escalate2 {
		t.Fatal("冷却结束后应允许升档")
	}
}

// TestEvolveDecisionNeedsEnoughEvidence 锁住"样本不足"这一档：
// 最近窗口只产出 1-2 个 finding 可能是这轮跑砸了，不代表靶场被打穿。
func TestEvolveDecisionNeedsEnoughEvidence(t *testing.T) {
	recent := map[string]bool{"idor": true, "jwt": true, "ssrf": true}
	earlier := map[string]bool{"idor": true, "jwt": true, "ssrf": true}
	escalate, reason := evolveDecision(2, recent, earlier, 1, 0, false)
	if escalate {
		t.Fatalf("产出太少时不该升档；理由=%s", reason)
	}
	if !strings.Contains(reason, "样本不足") {
		t.Fatalf("理由应说明样本不足，实际=%s", reason)
	}
}

// TestEvolveDecisionStopsAtMaxLevel 锁住到顶就不再升。
//
// 上限是 L5 不是 L3：L1-L3 收紧同一批洞，L4/L5 引入【新漏洞类型】
// （路径穿越/命令注入/XXE/SSTI）—— 光把同一类洞调难，类型空间很快饱和，
// 就没事可做了。
func TestEvolveDecisionStopsAtMaxLevel(t *testing.T) {
	recent := map[string]bool{"idor": true, "jwt": true, "ssrf": true}
	earlier := map[string]bool{"idor": true, "jwt": true, "ssrf": true}
	escalate, reason := evolveDecision(12, recent, earlier, evolveMaxLevel, 0, false)
	if escalate {
		t.Fatalf("已到 L%d 不该再升；理由=%s", evolveMaxLevel, reason)
	}
	if !strings.Contains(reason, "到顶") {
		t.Fatalf("理由应说明到顶，实际=%s", reason)
	}
	// L3 还该能升到 L4（引入新漏洞类型）。
	if esc, _ := evolveDecision(12, recent, earlier, 3, 0, false); !esc {
		t.Fatal("L3 应还能升到 L4")
	}
}

// TestEvolveDecisionNeedsDepth 锁住"尚浅"这一档：只见过一两种漏洞类型时，
// 说明还没摸到靶场的主要坑，换难度也没用。
func TestEvolveDecisionNeedsDepth(t *testing.T) {
	recent := map[string]bool{"idor": true}
	earlier := map[string]bool{"idor": true}
	escalate, reason := evolveDecision(12, recent, earlier, 1, 0, false)
	if escalate {
		t.Fatalf("只覆盖一种漏洞类型时不该升档；理由=%s", reason)
	}
	if !strings.Contains(reason, "尚浅") {
		t.Fatalf("理由应说明尚浅，实际=%s", reason)
	}
}

// TestFindingVulnTypeMatchesScoringVocabulary 锁住演进探测器与去重评分
// 用同一套漏洞类型词表——两者必须口径一致，否则探测器看到的是另一个世界。
func TestFindingVulnTypeMatchesScoringVocabulary(t *testing.T) {
	cases := []struct {
		name, summary, want string
	}{
		{"/api/orders/2 无属主校验可越权读取他人订单", "", "idor"},
		{"SSRF 通过 /api/fetch 打内网", "", "ssrf"},
		{"JWT alg=none 签名绕过提权", "", "jwt"},
		{"信任 X-Forwarded-For 伪造内网身份访问 /admin", "", "xff"},
		{"优惠券 WELCOME50 可重复核销", "", "重放"},
		{"订单接口存在 IDOR", "", "idor"},
	}
	for _, c := range cases {
		got := findingVulnType(c.name, c.summary)
		if got != c.want {
			t.Errorf("findingVulnType(%q)=%q，期望 %q", c.name, got, c.want)
		}
	}
	// 别名归一化：x-forwarded-for → xff
	if got := findingVulnType("x-forwarded-for 欺骗导致越权访问后台", ""); got != "xff" {
		t.Errorf("别名归一化后应识别为 xff，得到 %q", got)
	}
	// 实测踩过的坑：「可重复核销」里没有"重放"二字，早先识别为空，
	// 导致这类洞在去重时被当成无类型、演进探测器也统计不到。
	if got := findingVulnType("优惠券 WELCOME50 可重复核销", ""); got != "重放" {
		t.Errorf("「核销」应归一为 重放，得到 %q", got)
	}
}

// TestEvolveEnabledDefaultsOff 锁住「自主进化」独立开关的两条底线：
//
//  1. 默认关。升档会改变靶场契约（正在跑的自学任务会突然对着新难度的靶子），
//     这类会改变行为的动作必须由人在界面上显式按开，不能在升级后静默自启。
//  2. 独立于自主学习。原来 evolveTick 只看 autoLearnEnabled，等于「开了自学
//     就永远开着进化」，人想留自学、只停自动升档时做不到。两个开关必须是
//     两件独立的事：自主学习开着不代表进化开着。
//
// 同时锁住失败方向：存储不可用（s.m/s.m.pg 为 nil）时必须返回 false。
// 反过来（读不到就当开启）会让一个存储故障变成「靶场难度自己乱升」。
func TestEvolveEnabledDefaultsOff(t *testing.T) {
	s := &Server{}
	if s.evolveEnabled() {
		t.Fatal("没有存储时 evolveEnabled 必须为 false（失败方向要保守）")
	}

	dsn := os.Getenv("ARTEX_PG_DSN")
	if dsn == "" {
		t.Skip("needs ARTEX_PG_DSN")
	}
	d, err := db.Open(dsn)
	if err != nil {
		t.Skipf("open: %v", err)
	}
	defer d.Close()
	s = &Server{m: &Manager{pg: d}}

	// 未配置时必须默认关。
	if s.evolveEnabled() {
		t.Fatal("未配置 evolve_enabled 时应默认关闭")
	}
	// 独立开关：只打开自主学习，进化仍必须是关的。
	if err := d.SetBool(settingAutoLearnOn, true); err != nil {
		t.Fatalf("set autolearn: %v", err)
	}
	if s.evolveEnabled() {
		t.Fatal("自主学习开启不该把自主进化一起打开——两个开关必须独立")
	}
	// 显式打开后生效。
	if err := s.setEvolveEnabled(true); err != nil {
		t.Fatalf("set evolve: %v", err)
	}
	if !s.evolveEnabled() {
		t.Fatal("setEvolveEnabled(true) 之后应为开启")
	}
	// 复位：测试不能把库里的开关状态留给下一次运行。
	if err := s.setEvolveEnabled(false); err != nil {
		t.Fatalf("reset evolve: %v", err)
	}
	if s.evolveEnabled() {
		t.Fatal("关闭后应回到关闭态")
	}
	// 自学开关也复位，避免污染后续测试。
	_ = d.SetBool(settingAutoLearnOn, false)
}

// TestEvolveTickDoesNothingWhenDisabled 锁住「关掉之后真的不动靶场」。
//
// 这是这个开关存在的全部意义：关闭状态下即使判据满足（类型空间饱和、样本充足、
// 无冷却），也绝不能升档。判据本身由 evolveDecision 的测试保证，这里只验
// evolveTick 的门控有没有生效。
func TestEvolveTickDoesNothingWhenDisabled(t *testing.T) {
	dir := t.TempDir()
	s := &Server{m: &Manager{dir: dir}}
	// 先写一个已知档位，然后跑一次 tick：应当原样不动。
	s.writeRangeLevel(2)
	s.setRangeLevel(2)

	s.evolveTick()

	b, err := os.ReadFile(filepath.Join(dir, "range_level.txt"))
	if err != nil {
		t.Fatalf("难度文件应在: %v", err)
	}
	if string(b) != "2" {
		t.Fatalf("进化关闭时不该动难度，得到 %q", string(b))
	}
	if d := s.evolveLastDecision(); !strings.Contains(d, "关闭") {
		t.Fatalf("关闭时理由应说明已关闭，得到 %q", d)
	}
}


//
// 实测踩过两个坑：
//  1. 升档原本放在 goroutine 里，进程一退出 goroutine 就没被调度——日志明明
//     打了「靶场 L1 → L2」，DB 里 autolearn_range_level 却是空的，靶场也还在
//     L1。半异步的升档会留下「DB 说 L2、靶场还在 L1」的分裂状态。
//  2. 推送通道原本是 HTTP 管理端点 POST /__level。那等于把管理接口挂到了
//     攻击面上：agent 通过 SSRF 读到靶场源码后发现了它，几百次尝试调用它来
//     改难度，把靶场在 L1/L2/L3 之间来回乱改。难度机制当场失效。
//     现在只走文件通道——agent 能读文件，但读不出该怎么写。
func TestEvolveTickPushesDifficultyViaFile(t *testing.T) {
	dir := t.TempDir()
	s := &Server{m: &Manager{dir: dir}}
	s.setRangeLevel(2)

	b, err := os.ReadFile(filepath.Join(dir, "range_level.txt"))
	if err != nil {
		t.Fatalf("难度应写入状态文件: %v", err)
	}
	if string(b) != "2" {
		t.Fatalf("难度文件内容应为 2，实际 %q", string(b))
	}
}
