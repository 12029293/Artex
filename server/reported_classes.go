package server

// 已确认漏洞清单（reported classes）：告诉 worker「这个靶场的哪几类洞已经报过了」。
//
// 为什么需要：实测 768 条 finding 里 379 条（49%）是重复——同一个 xff|/admin
// 被写了 72 次报告，每次 1.5 万 token。重复烧掉的不是"多发现了什么"，而是白写
// 的篇幅：agent 挖到了真东西，但它不知道别人（或者它自己上一轮）已经报过，于是
// 把同一份报告又写一遍。
//
// 放在【回灌块】里而不是【拒绝上报】是有意的：报告是 agent 花 output token
// 写出来的，等它写完再拦，token 已经烧掉了。提前告诉它"这类已报过"，它才会
// 转向没报过的洞——省下的是整篇报告的篇幅，不只是一次写入。

import (
	"fmt"
	"sort"
	"strings"
)

// maxReportedClasses 清单里最多列多少类。多于此说明这个靶场已经很透了，
// 剩下的价值在"补充证据"而不是"再写一份"。
const maxReportedClasses = 12

// reportedVulnClasses renders the "already reported" block for one task.
//
// The scope is the WHOLE self-study history, not just this task: the point is
// to stop the same class being re-reported across tasks, which is where the
// 72x duplication came from.
func (s *Server) reportedVulnClasses(taskID string) string {
	if s.m == nil || s.m.pg == nil {
		return ""
	}
	// 任务上下文只用来取目标标识，让清单更贴近本任务；清单本体覆盖全历史。
	rows, err := s.m.pg.Query(`
		SELECT n.payload->>'name', n.payload->>'summary'
		FROM exploration_nodes n
		JOIN tasks t ON t.exploration_id = n.exploration_id
		WHERE n.kind='finding' AND n.state='confirmed'
		  AND t.name LIKE '[自学]%'
		ORDER BY t.id DESC
		LIMIT 4000`)
	if err != nil {
		return ""
	}
	defer rows.Close()

	// 统计每个方法键被报过多少次，按次数降序。
	type entry struct {
		key  string
		kind string
		eps  string
		n    int
	}
	counts := map[string]*entry{}
	for rows.Next() {
		var nm, sm sqlNullString
		if rows.Scan(&nm, &sm) != nil {
			continue
		}
		key := findingMethodKey(nm.s, sm.s)
		if key == "" {
			continue
		}
		e := counts[key]
		if e == nil {
			kind, eps := splitMethodKey(key)
			e = &entry{key: key, kind: kind, eps: eps}
			counts[key] = e
		}
		e.n++
	}
	if len(counts) == 0 {
		return ""
	}

	list := make([]*entry, 0, len(counts))
	for _, e := range counts {
		list = append(list, e)
	}
	sort.Slice(list, func(i, j int) bool {
		if list[i].n != list[j].n {
			return list[i].n > list[j].n
		}
		return list[i].key < list[j].key
	})
	if len(list) > maxReportedClasses {
		list = list[:maxReportedClasses]
	}

	var b strings.Builder
	b.WriteString("━━ 这个靶场已经确认过的漏洞（不要重复写报告）━━\n")
	b.WriteString("以下漏洞类型此前已被确认并写过报告。**再发现同一类洞时不要重新写一份报告**——\n")
	b.WriteString("改去挖【没出现过的类型】，或用 update_finding_report 给已有那条补充新证据/新影响面。\n")
	for _, e := range list {
		label := e.kind
		if label == "" {
			label = "未分类"
		}
		if e.eps != "" {
			label += " @ " + e.eps
		}
		fmt.Fprintf(&b, "- %s（已报 %d 次）\n", label, e.n)
	}
	b.WriteString("\n")
	return b.String()
}

// splitMethodKey splits "idor|/api/orders/{id}" into its type and endpoint part.
func splitMethodKey(key string) (kind, eps string) {
	i := strings.Index(key, "|")
	if i < 0 {
		return key, ""
	}
	return key[:i], key[i+1:]
}

// sqlNullString is a tiny local alias so this file doesn't need the sql import
// in two places.
type sqlNullString struct {
	s string
	v bool
}

func (n *sqlNullString) Scan(src any) error {
	switch t := src.(type) {
	case nil:
		n.s, n.v = "", false
	case []byte:
		n.s, n.v = string(t), true
	case string:
		n.s, n.v = t, true
	default:
		n.s, n.v = fmt.Sprint(t), true
	}
	return nil
}
