package server

// 课后复盘(lessons learned):任务终态落库后,由一个独立的学习 agent 回顾本次任务
// 的执行轨迹,把「可复用的经验」沉淀成长期资产——记忆(memory)、技能(skill)、
// 提示词改进建议。设计要点:
//
//  1. 幂等、异步、可失败。复盘不阻塞任务收尾,失败只记日志,绝不影响任务状态。
//  2. 每个任务至多复盘一次(settings 里记水位 mission_learning_done:<taskID>),
//     重启/重复终态写入不会重复烧 LLM。
//  3. 学习 agent 是内置 agent(learner),提示词可在后台改,工具按需绑定。
//     它拿到的是「复盘工具」+ 平台工具(建 skill / 加记忆),不是渗透工具——
//     避免它自作主张去打靶。
//  4. 结论落库(mission_lessons)以便在 UI/接口里查看与追溯;可复用的内容
//     再写进 memory 与 skill 目录,下次任务真的能用上。

import (
	"context"
	"database/sql"
	"encoding/json"
	"errors"
	"fmt"
	"log"
	"net/http"
	"strconv"
	"strings"
	"sync"
	"time"
	"unicode/utf8"

	"github.com/Autumn-27/artex/agent"
	"github.com/Autumn-27/artex/db"
	"github.com/Autumn-27/norma/memory"
	actool "github.com/Autumn-27/norma/tool"
)

// LearnerAgentKey is the built-in agent that performs post-mission review.
const LearnerAgentKey = "learner"

// learnerSeedFlag guards the one-time seed of the learner agent row.
const learnerSeedFlag = "mission_learner_seed_v1"

// maxLessonInputChars caps how much task history is fed to the review prompt, so
// a very long mission cannot blow the context window (and the bill).
const maxLessonInputChars = 24000

// missionLearning tracks in-flight reviews so a task is reviewed at most once
// concurrently, and so shutdown can wait for a clean stop.
type missionLearning struct {
	mu      sync.Mutex
	running map[string]bool
	wg      sync.WaitGroup
}

// maybeReviewMission is called from the single terminal-status chokepoint. It
// spawns the review in the background; callers never block on it.
func (s *Server) maybeReviewMission(taskID string) {
	if s.m == nil || s.m.pg == nil {
		return
	}
	// 任务到终态 → 清掉在线停滞计数。重跑同一任务必须从干净状态开始，否则
	// 上一轮遗留的 streak 会让新任务一开局就被判停滞、注入不该有的提示。
	if s.retro != nil {
		s.retro.forget(taskID)
	}
	// 自主学习结课:自建任务到终态就评分并把结果折回课程表(弱课加练、强课让位)。
	// 放在复盘之前——评分只读图状态,不依赖复盘产出,也不应该被复盘失败拖住。
	s.recordLessonOutcome(taskID)
	if s.lessons == nil {
		return
	}
	if strings.TrimSpace(taskID) == "" {
		return
	}
	s.lessons.mu.Lock()
	if s.lessons.running[taskID] {
		s.lessons.mu.Unlock()
		return
	}
	s.lessons.running[taskID] = true
	s.lessons.mu.Unlock()

	s.lessons.wg.Add(1)
	go func() {
		defer s.lessons.wg.Done()
		defer func() {
			s.lessons.mu.Lock()
			delete(s.lessons.running, taskID)
			s.lessons.mu.Unlock()
			if r := recover(); r != nil {
				log.Printf("[learner] task %s 复盘 panic: %v", taskID, r)
			}
		}()
		s.reviewMission(taskID)
	}()
}

// reviewMission runs one review end-to-end. Every failure path is logged and
// swallowed: a review must never change task state or crash the server.
func (s *Server) reviewMission(taskID string) {
	pg := s.m.pg
	// Idempotence: one review per task, ever.
	done, err := s.lessonWatermark(taskID)
	if err != nil {
		log.Printf("[learner] task %s 读取水位失败: %v", taskID, err)
		return
	}
	if done {
		return
	}
	a, err := pg.GetAgentByKey(LearnerAgentKey)
	if err != nil || a == nil || !a.Enabled {
		return // learner disabled → silent no-op (user's choice)
	}
	if s.resolveChatAgent(&db.Conversation{AgentKey: LearnerAgentKey}) == nil {
		log.Printf("[learner] 跳过任务 %s 复盘：LLM 未就绪", taskID)
		return
	}
	digest, err := s.buildMissionDigest(taskID)
	if err != nil || strings.TrimSpace(digest) == "" {
		return
	}
	// Claim the task BEFORE spending an LLM round. Two writers can win the terminal
	// transition in different code paths; claiming first (a single UPDATE guarded by
	// the watermark) means only one of them ever creates a review conversation.
	claimed, err := s.claimLesson(taskID)
	if err != nil || !claimed {
		return
	}
	start := time.Now()
	conv, err := pg.CreateConversation(LearnerAgentKey, "复盘 · 任务 "+taskID, nil)
	if err != nil {
		log.Printf("[learner] 创建复盘会话失败: %v", err)
		// Release the claim so a later attempt can retry.
		_, _ = pg.Exec(`DELETE FROM settings WHERE key=$1`, "mission_learning_done:"+taskID)
		return
	}
	// Create the lesson row BEFORE the review runs: the record_mission_lesson tool
	// updates this row, so without it the tool's UPDATE would match nothing and the
	// structured conclusion would be silently lost.
	if _, err := pg.Exec(`INSERT INTO mission_lessons(task_id,conversation_id)
VALUES ($1,$2) ON CONFLICT (task_id) DO UPDATE SET conversation_id=EXCLUDED.conversation_id`,
		taskID, conv.ID); err != nil {
		log.Printf("[learner] 预建复盘记录失败: %v", err)
	}
	busyKey := s.convBusyKey(conv.ID)
	s.chatMu.Lock()
	s.chatBusy[busyKey] = true
	s.chatMu.Unlock()

	// Blocking run on our own goroutine: we want to know when it ends so the
	// watermark is only written after a completed review.
	s.runConversationSync(conv, digest, busyKey)

	if err := s.lessonRecord(taskID, conv.ID, time.Since(start)); err != nil {
		log.Printf("[learner] 任务 %s 复盘结论落库失败: %v", taskID, err)
	}
	log.Printf("[learner] 任务 %s 复盘完成,会话 #%d,耗时 %s", taskID, conv.ID, time.Since(start).Truncate(time.Second))
}

// claimLesson atomically marks a task as "review in progress". Returns true only
// for the caller that actually won the claim, so concurrent terminal writers cannot
// both start a review. The watermark is overwritten to 'true' by lessonRecord when
// the review finishes; a crash mid-review leaves it claimed (no duplicate spend),
// which is the safer failure mode for a background LLM job.
func (s *Server) claimLesson(taskID string) (bool, error) {
	key := "mission_learning_done:" + taskID
	// Try to insert the claim row; if it already exists, update it only when it is
	// not already claimed/finished. In both cases the winner is whoever changed a
	// row — ON CONFLICT DO NOTHING reports 0 affected rows for the loser, and the
	// guarded UPDATE reports 0 when the WHERE clause fails.
	res, err := s.m.pg.Exec(`INSERT INTO settings(key,value) VALUES ($1,'claimed')
ON CONFLICT (key) DO NOTHING`, key)
	if err != nil {
		return false, err
	}
	if n, _ := res.RowsAffected(); n > 0 {
		return true, nil
	}
	res, err = s.m.pg.Exec(`UPDATE settings SET value='claimed'
WHERE key=$1 AND value NOT IN ('claimed','true')`, key)
	if err != nil {
		return false, err
	}
	n, _ := res.RowsAffected()
	return n > 0, nil
}

// lessonWatermark reports whether the task already has a review in progress or
// finished ('claimed' or 'true'). Any such state means "do not start another one".
func (s *Server) lessonWatermark(taskID string) (bool, error) {
	var v string
	err := s.m.pg.QueryRow(`SELECT value FROM settings WHERE key=$1`, "mission_learning_done:"+taskID).Scan(&v)
	if err != nil {
		if errors.Is(err, sql.ErrNoRows) {
			return false, nil
		}
		return false, err
	}
	return v == "true" || v == "claimed", nil
}

// lessonRecord stamps the watermark and finishes the lesson row. It only writes the
// bookkeeping columns — title/lesson/tags/outcome belong to the record_mission_lesson
// tool and must never be clobbered here, or a real review would lose its conclusion.
func (s *Server) lessonRecord(taskID string, convID int64, took time.Duration) error {
	if _, err := s.m.pg.Exec(`INSERT INTO settings(key,value) VALUES ($1,'true')
ON CONFLICT(key) DO UPDATE SET value='true'`, "mission_learning_done:"+taskID); err != nil {
		return err
	}
	_, err := s.m.pg.Exec(`INSERT INTO mission_lessons(task_id,conversation_id,duration_ms)
VALUES ($1,$2,$3)
ON CONFLICT (task_id) DO UPDATE SET
  conversation_id = COALESCE(mission_lessons.conversation_id, EXCLUDED.conversation_id),
  duration_ms     = EXCLUDED.duration_ms`, taskID, convID, took.Milliseconds())
	return err
}

// buildMissionDigest assembles the evidence the learner reviews: objectives,
// findings, and the condensed activity trail. Kept to plain text so the review
// prompt stays cheap and deterministic.
func (s *Server) buildMissionDigest(taskID string) (string, error) {
	pg := s.m.pg
	id, err := parseTaskID(taskID)
	if err != nil {
		return "", err
	}
	var b strings.Builder
	fmt.Fprintf(&b, "任务 #%s 已结束。请复盘这次授权渗透测试,沉淀可复用经验。\n\n", taskID)

	var name, goal, status string
	row := pg.QueryRow(`SELECT COALESCE(name,''), COALESCE(goal,''), COALESCE(status,'') FROM tasks WHERE id=$1`, id)
	if err := row.Scan(&name, &goal, &status); err != nil {
		return "", err
	}
	fmt.Fprintf(&b, "## 任务\n- 名称: %s\n- 终态: %s\n- 目标: %s\n", name, status, truncate(goal, 2000))

	// Findings carry the real payoff: what worked, on what asset, via what.
	if rows, err := pg.Query(`SELECT COALESCE(NULLIF(name,''), NULLIF(vulnclass,''), '未分类'), COALESCE(severity,''), COALESCE(route,'')
FROM findings WHERE task_id=$1 ORDER BY id LIMIT 60`, id); err == nil {
		defer rows.Close()
		b.WriteString("\n## 已确认漏洞\n")
		n := 0
		for rows.Next() {
			var fname, sev, route string
			if rows.Scan(&fname, &sev, &route) == nil {
				fmt.Fprintf(&b, "- [%s] %s (路径: %s)\n", sev, truncate(fname, 160), truncate(route, 160))
				n++
			}
		}
		if n == 0 {
			b.WriteString("(无)\n")
		}
	}

	// Activity trail: the cheapest signal for "where did time go". The table is
	// `activity` (singular) and hangs off the task's exploration, not the task id.
	if rows, err := pg.Query(`SELECT COALESCE(worker,''), COALESCE(kind,''), COALESCE(summary,'')
FROM activity WHERE exploration_id=(SELECT exploration_id FROM tasks WHERE id=$1)
ORDER BY id DESC LIMIT 200`, id); err == nil {
		defer rows.Close()
		var lines []string
		for rows.Next() {
			var w, k, sum string
			if rows.Scan(&w, &k, &sum) == nil && strings.TrimSpace(sum) != "" {
				lines = append(lines, fmt.Sprintf("- %s/%s: %s", w, k, truncate(sum, 220)))
			}
		}
		// Reverse so the chronological order reads top-down.
		for i, j := 0, len(lines)-1; i < j; i, j = i+1, j-1 {
			lines[i], lines[j] = lines[j], lines[i]
		}
		b.WriteString("\n## 执行轨迹(由早到晚)\n")
		if len(lines) == 0 {
			b.WriteString("(无)\n")
		}
		b.WriteString(strings.Join(lines, "\n"))
		b.WriteString("\n")
	}
	// 沉淀要求：把「这次到底有没有新东西」量化给 learner。
	//
	// 为什么要量化：复盘提示词原来只说「沉淀可复用经验」，是句软话。实测 219 次
	// 复盘只建出 4 个系统技能——learner 不知道这次算不算有产出，就倾向于不建。
	// 而另一边 158 条记忆里又堆着 12 条 range-8899、9 条 PowerShell 这类重复簇，
	// 说明它并非不写，而是【没区分"新方法"和"又一次同样的发现"】。
	//
	// 所以这里用去重评分给出的新颖度做判据：新方法多 → 必须沉淀一条可复用方法；
	// 全是旧方法 → 明确不要新建，只记 lesson。把这道选择题从"看心情"变成"看数据"。
	//
	// 用【方法级】新颖度（不是实例级）：同一个洞换个受害者 id 打通不算新方法，
	// 不该触发"沉淀一条新方法"——那只会让技能库堆满同质内容。
	nv := s.novelFindingCount(taskID)
	if sec := socraticDepositSection(nv.method, nv.total); sec != "" {
		b.WriteString(sec)
	}

	return truncate(b.String(), maxLessonInputChars), nil
}

// socraticDepositSection builds the "what to distil" section of a review
// prompt from the task's novelty.
//
// novel = how many findings this task produced that were NOT seen before
// (deduped by endpoint + vulnerability class); total = how many it produced.
//
// Pure function so the wording contract is testable without a database.
func socraticDepositSection(novel, total int) string {
	if total <= 0 {
		return ""
	}
	var b strings.Builder
	if novel > 0 {
		fmt.Fprintf(&b, "\n## 沉淀要求（本次有 %d/%d 个新发现）\n", novel, total)
		b.WriteString("本次任务确认了**此前没有的**发现。请用 create_skill **沉淀一条可复用的方法**：\n")
		b.WriteString("- name：英文小写连字符，概括【方法】本身（如 `jwt-secret-bruteforce-workflow`），")
		b.WriteString("**不要**带端口号、任务号、日期——那些是这次的坐标，不是方法的名字。\n")
		b.WriteString("- description：写清【什么场景下用、解决什么问题】，让后来的 agent 能据此判断是否适用。\n")
		b.WriteString("- instructions：写成可执行步骤：先做什么、判据是什么、踩过什么坑。\n")
		b.WriteString("若这批发现其实只是重复了已有技能的做法，就**不要**新建技能，")
		b.WriteString("改用 update_skill_file 补充已有技能，或在 lesson 里说明「本轮无新增」。\n")
		return b.String()
	}
	fmt.Fprintf(&b, "\n## 沉淀要求（本轮 %d 个发现全是旧发现）\n", total)
	b.WriteString("本次任务【没有产生新方法】——确认的发现此前都记录过。\n")
	b.WriteString("请**不要**新建 skill，也不要写新记忆（避免同质内容越堆越多）。\n")
	b.WriteString("只需在 lesson 里说明「本轮为已知方法的重复验证」即可。\n")
	return b.String()
}

// ---- learner tools ----

// learnerTools are the tools the review agent gets: memory (write/recall), the
// platform skill tools (so it can turn a method into a reusable skill), and the
// structured lesson recorder. Deliberately no offensive tooling — the review
// must not start new scanning.
func (s *Server) learnerTools() []actool.CoreTool {
	return []actool.CoreTool{
		s.toolRecordMemory(),
		s.toolRecallMemory(),
		s.toolCreateSkill(),
		s.toolUpdateSkillFile(),
		s.toolRecordLesson(),
	}
}

// toolRecordMemory saves a durable fact to the long-term memory store.
func (s *Server) toolRecordMemory() actool.CoreTool {
	return wrTool("RecordMemory",
		"把一条【可复用】的长期记忆写入记忆库,跨任务保留。\n"+
			"type 取值:project(目标/环境稳定事实)、feedback(以后该怎么干)、"+
			"reference(外部资源指针)、user(使用者偏好)。\n"+
			"name 要短且唯一(同名会覆盖);description 一句话;content 用 Markdown 写清"+
			"「适用场景 + 具体做法 + 何时失效」。不要写一次性战果、具体 IP、临时凭证。",
		objSchema(map[string]any{
			"name":        strParam("短标题,同名会覆盖,如 jwt-weak-key"),
			"description": strParam("一句话摘要"),
			"type":        strParam("project | feedback | reference | user"),
			"content":     strParam("记忆正文(Markdown)"),
		}, "name", "content"),
		func(_ context.Context, in json.RawMessage) (actool.Result, error) {
			var a struct {
				Name        string `json:"name"`
				Description string `json:"description"`
				Type        string `json:"type"`
				Content     string `json:"content"`
			}
			if err := json.Unmarshal(in, &a); err != nil {
				return actool.Errorf("参数解析失败: " + err.Error()), nil
			}
			if strings.TrimSpace(a.Name) == "" || strings.TrimSpace(a.Content) == "" {
				return actool.Errorf("name 与 content 必填"), nil
			}
			ms := s.memoryStore()
			if ms == nil {
				return actool.Errorf("记忆库未初始化"), nil
			}
			t := memory.Type(strings.TrimSpace(a.Type))
			switch t {
			case memory.TypeUser, memory.TypeFeedback, memory.TypeProject, memory.TypeReference:
			default:
				t = memory.TypeProject // unknown/missing → most useful default
			}
			mem := memory.Memory{Name: a.Name, Description: a.Description, Type: t, Content: a.Content}
			if err := ms.save(mem); err != nil {
				return actool.Errorf("保存记忆失败: " + err.Error()), nil
			}
			return actool.Text("已记住: " + a.Name), nil
		})
}

// toolRecallMemory searches the memory store (CJK-aware ranking).
func (s *Server) toolRecallMemory() actool.CoreTool {
	return wrTool("RecallMemory",
		"按关键词检索长期记忆,返回命中的完整正文(支持中文)。写复盘结论前先查一下,避免重复沉淀。",
		objSchema(map[string]any{
			"query": strParam("检索词,中英文均可"),
			"max":   strParam("最多返回条数(可选,默认 5,上限 20)"),
		}, "query"),
		func(_ context.Context, in json.RawMessage) (actool.Result, error) {
			var a struct {
				Query string `json:"query"`
				Max   int    `json:"max"`
			}
			if err := json.Unmarshal(in, &a); err != nil {
				return actool.Errorf("参数解析失败: " + err.Error()), nil
			}
			ms := s.memoryStore()
			if ms == nil {
				return actool.Errorf("记忆库未初始化"), nil
			}
			n := a.Max
			if n <= 0 {
				n = 5
			}
			if n > 20 {
				n = 20
			}
			mems := ms.relevant(a.Query, n)
			if len(mems) == 0 {
				return actool.Text("没有命中相关记忆。"), nil
			}
			return actool.Text(renderForInjection(mems)), nil
		})
}

// toolRecordLesson persists the structured outcome of a review: what was learnt
// and which assets it touched. The free-form write still goes to memory/skills.
func (s *Server) toolRecordLesson() actool.CoreTool {
	return wrTool("record_mission_lesson",
		"保存本次任务复盘的结构化结论(必调一次,在写完记忆/技能之后)。\n"+
			"title 一句话概括;lesson 为可复用的方法/坑;tags 便于将来检索。",
		objSchema(map[string]any{
			"task_id": strParam("复盘的任务 ID"),
			"title":   strParam("一句话标题,如「JWT 弱密钥可离线爆破」"),
			"lesson":  strParam("可复用经验正文(Markdown):适用场景、具体做法、失效条件"),
			"tags":    strParam("逗号分隔标签,如 jwt,bruteforce,api"),
			"outcome": strParam("outcome: success | partial | failed"),
		}, "task_id", "title", "lesson"),
		func(ctx context.Context, in json.RawMessage) (actool.Result, error) {
			var a struct {
				TaskID  string `json:"task_id"`
				Title   string `json:"title"`
				Lesson  string `json:"lesson"`
				Tags    string `json:"tags"`
				Outcome string `json:"outcome"`
			}
			if err := json.Unmarshal(in, &a); err != nil {
				return actool.Errorf("参数解析失败: " + err.Error()), nil
			}
			if strings.TrimSpace(a.TaskID) == "" || strings.TrimSpace(a.Title) == "" {
				return actool.Errorf("task_id 与 title 必填"), nil
			}
			tags := splitTags(a.Tags)
			outcome := strings.TrimSpace(a.Outcome)
			switch outcome {
			case "success", "partial", "failed":
			default:
				outcome = "partial"
			}
			tagJSON, _ := json.Marshal(tags)
			_, err := s.m.pg.Exec(`UPDATE mission_lessons
SET title=$2, lesson=$3, tags=$4, outcome=$5 WHERE task_id=$1`,
				strings.TrimSpace(a.TaskID), a.Title, a.Lesson, tagJSON, outcome)
			if err != nil {
				return actool.Errorf("保存失败: " + err.Error()), nil
			}
			return actool.Text("已保存复盘结论: " + a.Title), nil
		})
}

func splitTags(s string) []string {
	var out []string
	for _, p := range strings.FieldsFunc(s, func(r rune) bool { return r == ',' || r == '，' || r == ' ' }) {
		p = strings.TrimSpace(p)
		if p != "" && len(out) < 20 {
			out = append(out, p)
		}
	}
	return out
}

// truncate cuts s to at most n bytes without splitting a rune, so every slice we
// feed the prompt (and every snippet we store) stays valid UTF-8.
func truncate(s string, n int) string {
	s = strings.ToValidUTF8(s, "\uFFFD")
	if n <= 0 {
		return ""
	}
	if len(s) <= n {
		return s
	}
	end := n
	for end > 0 && !utf8.ValidString(s[:end]) {
		end--
	}
	return s[:end] + "…"
}

// ---- HTTP API ----

// registerLearningRoutes exposes review results and the memory index.
func (s *Server) registerLearningRoutes(mux *http.ServeMux) {
	mux.HandleFunc("GET /api/lessons", s.listLessons)
	mux.HandleFunc("GET /api/lessons/{task_id}", s.getLesson)
	mux.HandleFunc("GET /api/memory", s.listMemories)
}

// lessonRow is one review record as returned to the UI.
type lessonRow struct {
	TaskID         string          `json:"task_id"`
	ConversationID int64           `json:"conversation_id"`
	Title          string          `json:"title"`
	Lesson         string          `json:"lesson"`
	Tags           json.RawMessage `json:"tags"`
	Outcome        string          `json:"outcome"`
	DurationMS     int64           `json:"duration_ms"`
	CreatedAt      time.Time       `json:"created_at"`
}

const lessonCols = `task_id, COALESCE(conversation_id,0), title, lesson, tags, outcome,
COALESCE(duration_ms,0), created_at`

func scanLesson(row interface{ Scan(...any) error }) (lessonRow, error) {
	var x lessonRow
	err := row.Scan(&x.TaskID, &x.ConversationID, &x.Title, &x.Lesson, &x.Tags,
		&x.Outcome, &x.DurationMS, &x.CreatedAt)
	return x, err
}

// listLessons returns the most recent reviews (newest first).
func (s *Server) listLessons(w http.ResponseWriter, r *http.Request) {
	pg := s.pg(w)
	if pg == nil {
		return
	}
	limit := 50
	if v := r.URL.Query().Get("limit"); v != "" {
		if n, err := strconv.Atoi(v); err == nil && n > 0 && n <= 500 {
			limit = n
		}
	}
	rows, err := pg.Query(`SELECT `+lessonCols+` FROM mission_lessons
ORDER BY created_at DESC LIMIT $1`, limit)
	if err != nil {
		writeErr(w, 500, err.Error())
		return
	}
	defer rows.Close()
	out := []lessonRow{}
	for rows.Next() {
		x, err := scanLesson(rows)
		if err != nil {
			writeErr(w, 500, err.Error())
			return
		}
		out = append(out, x)
	}
	writeJSON(w, 200, map[string]any{"lessons": out})
}

// getLesson returns one task's review, or 404 when that task hasn't been reviewed.
func (s *Server) getLesson(w http.ResponseWriter, r *http.Request) {
	pg := s.pg(w)
	if pg == nil {
		return
	}
	x, err := scanLesson(pg.QueryRow(`SELECT `+lessonCols+` FROM mission_lessons WHERE task_id=$1`,
		r.PathValue("task_id")))
	if errors.Is(err, sql.ErrNoRows) {
		writeErr(w, 404, "该任务还没有复盘记录")
		return
	}
	if err != nil {
		writeErr(w, 500, err.Error())
		return
	}
	writeJSON(w, 200, x)
}

// memRow is one memory entry as returned to the UI.
type memRow struct {
	Name        string    `json:"name"`
	Description string    `json:"description"`
	Type        string    `json:"type"`
	ModTime     time.Time `json:"mod_time"`
	Content     string    `json:"content"`
}

// listMemories returns every long-term memory plus the store directory.
func (s *Server) listMemories(w http.ResponseWriter, r *http.Request) {
	ms := s.memoryStore()
	if ms == nil {
		writeJSON(w, 200, map[string]any{"memories": []memRow{}, "dir": ""})
		return
	}
	mems, err := ms.list()
	if err != nil {
		writeErr(w, 500, err.Error())
		return
	}
	out := make([]memRow, 0, len(mems))
	for _, m := range mems {
		out = append(out, memRow{Name: m.Name, Description: m.Description,
			Type: string(m.Type), ModTime: m.ModTime, Content: m.Content})
	}
	writeJSON(w, 200, map[string]any{"memories": out, "dir": ms.Dir()})
}

// ---- seeding ----

// seedMissionLearner installs the learner agent (once) and its tools. Mirrors
// seedFindingRetester: user edits survive restarts, tools are idempotent.
func (s *Server) seedMissionLearner() error {
	pg := s.m.pg
	if _, err := pg.Exec(`CREATE TABLE IF NOT EXISTS mission_lessons (
		task_id           text PRIMARY KEY,
		conversation_id   bigint,
		title             text NOT NULL DEFAULT '',
		lesson            text NOT NULL DEFAULT '',
		tags              jsonb NOT NULL DEFAULT '[]'::jsonb,
		outcome           text NOT NULL DEFAULT 'partial',
		duration_ms       bigint NOT NULL DEFAULT 0,
		created_at        timestamptz NOT NULL DEFAULT now()
	)`); err != nil {
		return err
	}
	for _, t := range s.learnerTools() {
		schema, _ := json.Marshal(t.InputSchema())
		bindings, _ := json.Marshal([]string{LearnerAgentKey})
		if err := pg.SeedTool(t.Name(), t.Description(), schema, bindings); err != nil {
			return err
		}
	}
	// create_skill / update_skill_file are seeded for the Auto agent only, so on a
	// fresh install the learner cannot write skills. Bind them explicitly — the
	// review is supposed to turn a method into a reusable skill.
	learnerSkillKeys := []string{"create_skill", "update_skill_file"}
	if err := pg.AddAgentToToolBinding(LearnerAgentKey, learnerSkillKeys); err != nil {
		return err
	}

	tx, err := pg.Begin()
	if err != nil {
		return err
	}
	defer tx.Rollback()
	if _, err = tx.Exec(`SELECT pg_advisory_xact_lock(7337741011)`); err != nil {
		return err
	}
	var done string
	err = tx.QueryRow(`SELECT value FROM settings WHERE key=$1`, learnerSeedFlag).Scan(&done)
	if err != nil && !errors.Is(err, sql.ErrNoRows) {
		return err
	}
	if done == "true" {
		return nil
	}
	var id int64
	err = tx.QueryRow(`INSERT INTO agents(key,name,description,role,builtin,enabled)
VALUES ($1,'课后复盘','任务结束后自动运行：回顾执行轨迹，把可复用经验写进长期记忆与技能库。','assistant',false,true)
ON CONFLICT (key) DO NOTHING RETURNING id`, LearnerAgentKey).Scan(&id)
	if err != nil && !errors.Is(err, sql.ErrNoRows) {
		return err
	}
	if id > 0 {
		var pid int64
		if err = tx.QueryRow(`INSERT INTO agent_prompts(agent_id,version,template_text,note,updated_by)
VALUES ($1,1,$2,'内置默认','system') RETURNING id`, id, agent.LearnerDefaultPrompt).Scan(&pid); err != nil {
			return err
		}
		if _, err = tx.Exec(`UPDATE agents SET current_prompt_id=$1 WHERE id=$2`, pid, id); err != nil {
			return err
		}
	}
	if _, err = tx.Exec(`INSERT INTO settings(key,value) VALUES ($1,'true')
ON CONFLICT(key) DO UPDATE SET value='true'`, learnerSeedFlag); err != nil {
		return err
	}
	return tx.Commit()
}
