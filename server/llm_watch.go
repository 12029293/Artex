package server

// llm_watch.go —— 默认 LLM 档漂移自愈。
//
// 解决的问题（线上实测）：
//   引擎只在 New() 里读一次 is_default 的 profile。之后运维在库里改了默认档
//   （换 key、换端点、新增一个能用的档、把旧的假档置为默认……），引擎毫不知情，
//   继续拿旧配置去打，于是整机表现为一大片 403 / 连接拒绝，且日志只会说
//   "anthropic: status 403"，看起来像上游坏了，其实是我们自己没跟上配置。
//
//   更糟的是这个状态会自我固化：任务卡在"领取意图 → 调用失败 → 重试 → 让路"，
//   自主学习也因为"有人在做活动"而永远不开课。一次配置改动就能让整机静默哑火。
//
// 做法：每 20s 比一次「库里的默认档」和「引擎正在用的档」。不一致就重建 provider
// 并作废各 profile 的 agent 缓存，同时打一行明确的日志。
//
// 只在「确实有默认档且 key 非空」时才切——绝不能因为一次读失败就把引擎切成 idle。

import (
	"log"
	"strings"
	"time"

	"github.com/Autumn-27/artex/agent"
)

const llmWatchInterval = 20 * time.Second

// startLLMWatch 起一个后台循环盯着默认档漂移。ctx 取消即退出。
func (s *Server) startLLMWatch(ctx interface{ Done() <-chan struct{} }) {
	go func() {
		tick := time.NewTicker(llmWatchInterval)
		defer tick.Stop()
		for {
			select {
			case <-ctx.Done():
				return
			case <-tick.C:
				func() {
					defer func() {
						if r := recover(); r != nil {
							log.Printf("[llm-watch] panic: %v", r)
						}
					}()
					s.checkLLMDrift()
				}()
			}
		}
	}()
}

// checkLLMDrift compares the DB's default profile against what the engine is using
// and re-applies when they diverge. Exported behaviour is observable via logs only.
func (s *Server) checkLLMDrift() {
	if s.m == nil || s.m.pg == nil {
		return
	}
	p, err := s.m.pg.ActiveProfile()
	if err != nil || p == nil {
		return // 读不到或没有默认档：保持现状，不把引擎打成 idle
	}

	cfg := agent.ConfigFrom(p.Format, p.Model, p.BaseURL, p.APIKey, p.Proxy)
	if strings.TrimSpace(cfg.APIKey) == "" {
		return // 空 key 的档不能上线
	}

	s.cfgMu.Lock()
	curOn, curName := s.llmOn, s.llmProf
	s.cfgMu.Unlock()

	if curOn && curName == p.Name {
		return // 没变
	}

	log.Printf("[llm-watch] 默认档变更: %q → %q (format=%s model=%s base_url=%q)，重载 provider",
		curName, p.Name, p.Format, p.Model, p.BaseURL)

	cfg.RatePerSecond, cfg.RatePerMinute = p.RatePerSecond, p.RatePerMinute
	cfg.ContextWindowK = p.ContextWindowK
	cfg.ThinkingType = p.ThinkingType
	cfg.ReasoningEffort = p.ReasoningEffort
	cfg.Stream = p.Streaming
	cfg.MaxTokens, cfg.MaxTokensField = p.MaxTokens, p.MaxTokensField
	cfg.SessionHeaderKey = p.SessionHeaderKey
	s.applyProfileRetry(&cfg, p)

	if err := s.applyLLM(cfg); err != nil {
		log.Printf("[llm-watch] 应用默认档 %q 失败: %v（保持旧配置继续跑）", p.Name, err)
		return
	}
	// applyLLM 只置 llmOn，不会改 llmProf（它原本只给启动路径用）。这里必须显式
	// 记住当前档名，否则下一轮比对仍拿旧名字，漂移判断永远命中"没变"——第一次自愈
	// 之后再也跟不上（线上实测就在这卡住）。llmProf 同时是 llmrec 的标注来源，
	// 不更新会让用量记录标错档。
	s.cfgMu.Lock()
	s.llmProf = p.Name
	s.cfgMu.Unlock()
	s.invalidateProfileAgents() // 让按 profile 缓存的 agent 重建
	log.Printf("[llm-watch] 已切到 %s / %s（profile %q）", cfg.Provider(), cfg.Model, p.Name)
}
