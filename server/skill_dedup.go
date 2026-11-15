package server

// 技能查重(skill dedup):建新技能之前，先看看是不是已经有讲同一件事的。
//
// 为什么需要：沉淀能力一旦好使，最先出现的不是"建得太少"，而是"建得太重复"。
// 生产数据里 158 条记忆堆着 12 条 range-8899、9 条 PowerShell 这类簇——每条
// 单看都"对"，堆起来就是噪声，还白占召回名额（召回一次只放 3 条）。
//
// 判据用同一套强词/弱词打分（见 scoreFields）：英文/数字词是语义锚点逐个计分，
// 中文 bigram 按同字段成组计分。名称+描述都算，避免"名字不同讲同一件事"漏网。

import (
	"sort"
	"strings"

	"github.com/Autumn-27/norma/skill"
)

const (
	// skillDupThreshold 是「讲的是同一件事」的分数线。取 6：强词同时命中名称
	// 与描述就能到 5-7 分，够判重；单个巧合 bigram 组（2 分）远不到。
	skillDupThreshold = 6
	// maxSkillDupCandidates 是查重时最多比对的技能数。技能目录现在是 8 个量级，
	// 全部比一遍的成本可以忽略；上限只是为了防止目录长到几千个时 O(n²) 拖慢创建。
	maxSkillDupCandidates = 200
)

// findSimilarSkill looks for an existing skill that covers the same ground as
// the one being created.
//
// Returns the duplicate's name and a human hint, or ("", "") when nothing
// similar exists.
func (s *Server) findSimilarSkill(name, description string) (string, string) {
	if strings.TrimSpace(s.skillDir) == "" {
		return "", ""
	}
	reg, err := skill.LoadDir(s.skillDir)
	if err != nil || reg == nil {
		return "", ""
	}
	skills := reg.List()
	if len(skills) == 0 {
		return "", ""
	}
	if len(skills) > maxSkillDupCandidates {
		skills = skills[:maxSkillDupCandidates]
	}
	strong, weak := tokenize(name + " " + description)
	if len(strong) == 0 && len(weak) == 0 {
		return "", ""
	}
	type cand struct {
		name  string
		score int
	}
	var ranked []cand
	for _, sk := range skills {
		if strings.EqualFold(sk.Name, name) {
			continue // 同名会被 os.Stat 拦掉，不重复报告
		}
		ranked = append(ranked, cand{sk.Name, scoreFields(strong, weak, sk.Name, sk.Description, "")})
	}
	sort.SliceStable(ranked, func(i, j int) bool {
		if ranked[i].score != ranked[j].score {
			return ranked[i].score > ranked[j].score
		}
		return ranked[i].name < ranked[j].name
	})
	for _, c := range ranked {
		if c.score < skillDupThreshold {
			break
		}
		// 把已有技能的一句话描述带回去，让 agent 自己判断是不是真重复。
		var desc string
		for _, sk := range skills {
			if sk.Name == c.name {
				desc = strings.TrimSpace(sk.Description)
				break
			}
		}
		hint := ""
		if desc != "" {
			hint = "它现在讲的是：" + oneLine(desc, 200) + "。"
		}
		return c.name, hint
	}
	return "", ""
}
