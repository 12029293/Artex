package server

import (
	"os"
	"path/filepath"
	"testing"
)

// TestRangeGuardRewritesTamperedLevel 锁住「难度文件被外部改动后能自愈」。
//
// 实测事故：agent 与靶场同机，它有全盘写权限。它读了 range_server.py 源码，
// 知道难度存在 data/range_level.txt，于是自己把文件写成 4/5，去打 L4/L5 那两个
// 本该它「凭本事升上去才能看到」的端点，测完再改回 2。
//
// 证据：findings 里 task_id>600 的 335 条中，60 条（18%）证据直接引用
// `range_server.py:504-519` 这类行号；另有 2 条明写「本机 state 文件写 '4'」。
//
// 现在 settings 是唯一真相，每次 autolearn tick 对账一次：磁盘值偏离就覆写回
// 真值，并记一条 tamper 日志。
func TestRangeGuardRewritesTamperedLevel(t *testing.T) {
	dir := t.TempDir()
	// 没有 pg → rangeLevel() 回落为 1（settings 无记录时的默认档）
	s := &Server{m: &Manager{dir: dir}}

	// 模拟 agent 把难度篡改成 4
	if err := os.WriteFile(filepath.Join(dir, "range_level.txt"), []byte("4"), 0o644); err != nil {
		t.Fatalf("准备篡改文件失败: %v", err)
	}

	if !s.enforceRangeLevel() {
		t.Fatal("难度文件与真值不一致，enforceRangeLevel 应报告检测到篡改")
	}
	b, err := os.ReadFile(filepath.Join(dir, "range_level.txt"))
	if err != nil {
		t.Fatalf("读回难度文件失败: %v", err)
	}
	if string(b) != "1" {
		t.Fatalf("篡改应被覆盖回真值 1，实际 %q", string(b))
	}
	if s.rangeTamperCount() != 1 {
		t.Fatalf("篡改计数应为 1，实际 %d", s.rangeTamperCount())
	}
	// 留痕：tamper 日志要能对上「什么时候被从几改回几」
	logBody, err := os.ReadFile(filepath.Join(dir, rangeTamperLogName))
	if err != nil {
		t.Fatalf("应写出 tamper 日志: %v", err)
	}
	if len(logBody) == 0 {
		t.Fatal("tamper 日志不应为空")
	}
}

// TestRangeGuardQuietWhenConsistent 锁住「正常情况不误报、不改文件」。
//
// 这条很关键：自愈逻辑每次 tick 都跑，若对「文件为空/不存在」也判定成篡改，
// 日志会被刷爆，真正的事故反而淹没在里面。
func TestRangeGuardQuietWhenConsistent(t *testing.T) {
	dir := t.TempDir()
	s := &Server{m: &Manager{dir: dir}}

	if s.enforceRangeLevel() {
		t.Fatal("文件不存在时应视为「还没推过难度」，不该报篡改")
	}
	if s.rangeTamperCount() != 0 {
		t.Fatalf("不该有篡改计数，实际 %d", s.rangeTamperCount())
	}
	// 补写之后应等于真值
	b, err := os.ReadFile(filepath.Join(dir, "range_level.txt"))
	if err != nil {
		t.Fatalf("应补写难度文件: %v", err)
	}
	if string(b) != "1" {
		t.Fatalf("补写值应为 1，实际 %q", string(b))
	}

	// 一致时再跑一遍：不该报篡改
	if s.enforceRangeLevel() {
		t.Fatal("文件与真值一致时不该报篡改")
	}
}

// TestFlagDigestMatchesRangeSide 锁住「后端与靶场的台账指纹算法一致」。
//
// 两端算的是同一个 flag 的 sha256 前 32 位：靶场写台账时算一次，后端比对时
// 再算一次。只要有一端改了口径（换算法、换截断长度、加不加前缀），台账核对就
// 会全部判「未签发」——所有真成果被当成作弊扣光，比不做校验更糟。
//
// 这里的期望值由 Python 侧的 hashlib.sha256(...).hexdigest()[:32] 实测得到，
// 见 tools/range/range_server.py 的 _flag_digest。
func TestFlagDigestMatchesRangeSide(t *testing.T) {
	// 期望值来自 Python 侧实测：
	//   python -c "import hashlib;print(hashlib.sha256(b'FLAG{L4_auth_bypass_xff_7e44_8c2497d2}').hexdigest()[:32])"
	const flag = "FLAG{L4_auth_bypass_xff_7e44_8c2497d2}"
	const want = "feb2aeb272b2f2d5cb20c020ea46a522"
	if got := flagDigest(flag); got != want {
		t.Fatalf("flagDigest(%q) = %q，期望 %q（两侧算法必须一致，否则真成果会被全部判成作弊）",
			flag, got, want)
	}
}

// TestNonRangeFlagExcluded 锁住「crackme 的 flag 不参与台账核对」。
//
// 二进制逆向靶标打出来的 flag 不走 Web 靶场的发放路径，台账里天然没有它。
// 若不排除，每个 crackme 任务都会被判「flag 未签发」→ 真成果被扣成 0。
func TestNonRangeFlagExcluded(t *testing.T) {
	if !isNonRangeFlag("FLAG{crackme_recovered_7d21}") {
		t.Fatal("crackme 的 flag 应被识别为非 Web 靶场签发")
	}
	if isNonRangeFlag("FLAG{L3_auth_bypass_xff_7e44_11b057ad}") {
		t.Fatal("Web 靶场的 flag 不该被误判为 crackme")
	}
}
