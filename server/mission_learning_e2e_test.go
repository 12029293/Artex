package server

import (
	"context"
	"encoding/json"
	"iter"
	"strconv"
	"strings"
	"sync/atomic"
	"testing"

	"github.com/Autumn-27/artex/agent"
	"github.com/Autumn-27/artex/db"
	"github.com/Autumn-27/norma/llm"
	actool "github.com/Autumn-27/norma/tool"
)

// scriptedProvider answers each LLM call with a message chosen by onCall, so the
// review agent can be driven deterministically without a real model.
type scriptedProvider struct {
	calls  atomic.Int32
	onCall func(n int32) llm.Message
}

func (p *scriptedProvider) Complete(context.Context, llm.CompletionRequest) (llm.Message, string, llm.Usage, error) {
	return p.onCall(p.calls.Add(1)), "stop", llm.Usage{}, nil
}

func (p *scriptedProvider) Stream(context.Context, llm.CompletionRequest) iter.Seq2[llm.StreamEvent, error] {
	return func(yield func(llm.StreamEvent, error) bool) {
		msg := p.onCall(p.calls.Add(1))
		// Replay the message as the normalized event sequence a real adapter emits:
		// message_start → (text | tool_use_start + input JSON) → message_delta → stop.
		if !yield(llm.StreamEvent{Type: llm.SEMessageStart}, nil) {
			return
		}
		for _, b := range msg.Content {
			switch b.Type {
			case "text":
				if !yield(llm.StreamEvent{Type: llm.SETextDelta, Text: b.Text}, nil) {
					return
				}
			case "tool_use":
				if !yield(llm.StreamEvent{Type: llm.SEToolUseStart, ToolID: b.ID, ToolName: b.Name}, nil) {
					return
				}
				if !yield(llm.StreamEvent{Type: llm.SEToolInputJSON, Text: string(b.Input)}, nil) {
					return
				}
			}
		}
		if !yield(llm.StreamEvent{Type: llm.SEMessageDelta, StopReason: "stop"}, nil) {
			return
		}
		yield(llm.StreamEvent{Type: llm.SEMessageStop}, nil)
	}
}

func textMessage(s string) llm.Message {
	return llm.Message{Role: "assistant", Content: []llm.ContentBlock{{Type: "text", Text: s}}}
}

func toolCallMessage(name string, input map[string]any) llm.Message {
	b, _ := json.Marshal(input)
	return llm.Message{Role: "assistant", Content: []llm.ContentBlock{{
		Type: "tool_use", Name: name, ID: "tu-" + name, Input: b,
	}}}
}

// learnerServerWith builds a Server whose learner agent talks to prov and whose
// tool wiring exposes exactly the learner tool set.
func learnerServerWith(t *testing.T, prov llm.Provider) *Server {
	t.Helper()
	s, _ := newRetestServer(t)
	if err := s.seedMissionLearner(); err != nil {
		t.Fatal(err)
	}
	s.lessons = &missionLearning{running: map[string]bool{}}
	// The shared test DB may carry a disabled learner from an earlier test; every
	// review test needs it enabled, and leaves it enabled for the next one.
	if _, err := s.m.pg.Exec(`UPDATE agents SET enabled=true WHERE key=$1`, LearnerAgentKey); err != nil {
		t.Fatal(err)
	}

	oldAugment, oldResolve, oldPrompt := agent.ToolAugment, agent.ToolResolve, agent.PromptOverride
	t.Cleanup(func() {
		agent.ToolAugment, agent.ToolResolve, agent.PromptOverride = oldAugment, oldResolve, oldPrompt
	})
	agent.ToolAugment = func(context.Context, string) ([]actool.CoreTool, agent.DeferredInfo, func()) {
		return s.learnerTools(), agent.DeferredInfo{}, func() {}
	}
	agent.ToolResolve = func(_ context.Context, _ string, base []actool.CoreTool) []actool.CoreTool {
		return base
	}
	agent.PromptOverride = func(string) (string, bool) { return "", false }

	s.chatAgent = agent.NewChatAgent(prov, "test", s.m.dir, nil, 10000)
	return s
}

// seedDoneTask creates a real finished task via the app's own creation path (so the
// exploration/NOT NULL wiring matches production), records one activity, and returns
// its numeric id.
func seedDoneTask(t *testing.T, s *Server) (int64, string) {
	t.Helper()
	task, err := s.m.CreateTask("复盘测试任务", "验证越权", nil, 0, 300)
	if err != nil {
		t.Fatal(err)
	}
	id, err := parseTaskID(task.ID)
	if err != nil {
		t.Fatal(err)
	}
	if _, err := s.m.pg.Exec(`INSERT INTO activity(exploration_id, worker, kind, summary)
VALUES ((SELECT exploration_id FROM tasks WHERE id=$1),'worker','text','发现 /api/user/1001 可直接读取他人数据')`, id); err != nil {
		t.Fatal(err)
	}
	// Drive it to a terminal state through the same guarded chokepoint the engine uses.
	if _, err := s.m.SetTaskStatusGuarded(task.ID, "done"); err != nil {
		t.Fatal(err)
	}
	return id, task.ID
}

// A full review must call RecordMemory, persist the lesson, and stamp the
// once-only watermark — through the real tools, not stubs.
func TestReviewMissionEndToEnd(t *testing.T) {
	var sawMemory atomic.Bool
	var taskID string
	prov := &scriptedProvider{onCall: func(n int32) llm.Message {
		switch n {
		case 1:
			return toolCallMessage("RecordMemory", map[string]any{
				"name":        "e2e-idor",
				"description": "越权测试先用相邻 ID 试探",
				"type":        "feedback",
				"content":     "看到 /api/x/1001 这类接口，先用相邻 ID 判断对象级授权是否缺失。",
			})
		case 2:
			sawMemory.Store(true)
			return toolCallMessage("record_mission_lesson", map[string]any{
				"task_id": taskID, "title": "相邻 ID 越权",
				"lesson": "对自增 ID 接口先做相邻值对比。", "tags": "idor,api", "outcome": "success",
			})
		default:
			return textMessage("复盘完成")
		}
	}}
	s := learnerServerWith(t, prov)
	_, taskID = seedDoneTask(t, s)

	s.reviewMission(taskID)
	t.Logf("total LLM rounds: %d", prov.calls.Load())

	if !sawMemory.Load() {
		// Dump what actually happened so a failure is diagnosable, not opaque.
		var conv int64
		_ = s.m.pg.QueryRow(`SELECT COALESCE(conversation_id,0) FROM mission_lessons WHERE task_id=$1`, taskID).Scan(&conv)
		t.Logf("LLM calls=%d conversation=%d", prov.calls.Load(), conv)
		if conv > 0 {
			rows, err := s.m.pg.Query(`SELECT COALESCE(worker,''), COALESCE(kind,''), COALESCE(tool,''), is_error, COALESCE(summary,'')
FROM conversation_activities WHERE conversation_id=$1 ORDER BY id`, conv)
			if err == nil {
				defer rows.Close()
				for rows.Next() {
					var w, k, tool, sum string
					var isErr bool
					if rows.Scan(&w, &k, &tool, &isErr, &sum) == nil {
						t.Logf("  act: worker=%s kind=%s tool=%s err=%v summary=%s", w, k, tool, isErr, truncate(sum, 200))
					}
				}
			}
		}
		if all, err := s.memoryStore().list(); err == nil {
			t.Logf("memories on disk: %d", len(all))
		}
		t.Fatal("复盘应调用 RecordMemory 沉淀记忆")
	}
	mems := s.memoryStore().relevant("越权 相邻 ID", 5)
	if len(mems) == 0 || mems[0].Name != "e2e-idor" {
		t.Fatalf("记忆未写入或中文召回失败: %+v", mems)
	}
	var title, outcome string
	if err := s.m.pg.QueryRow(`SELECT title, outcome FROM mission_lessons WHERE task_id=$1`, taskID).
		Scan(&title, &outcome); err != nil {
		t.Fatalf("lesson 未落库: %v", err)
	}
	if title != "相邻 ID 越权" || outcome != "success" {
		t.Fatalf("lesson 内容不对: title=%q outcome=%q", title, outcome)
	}
	done, err := s.lessonWatermark(taskID)
	if err != nil {
		t.Fatal(err)
	}
	if !done {
		t.Fatal("复盘后水位应置位")
	}
}

// A second review of the same task must be a no-op (no extra LLM spend).
func TestReviewMissionIsOncePerTask(t *testing.T) {
	prov := &scriptedProvider{onCall: func(n int32) llm.Message {
		return textMessage("完成")
	}}
	s := learnerServerWith(t, prov)
	_, taskID := seedDoneTask(t, s)

	s.reviewMission(taskID)
	first := prov.calls.Load()
	s.reviewMission(taskID)
	if got := prov.calls.Load(); got != first {
		t.Fatalf("第二次复盘不应再调用 LLM: first=%d now=%d", first, got)
	}
}

// A disabled learner is a silent no-op and must NOT set the watermark, so
// re-enabling it later still reviews the task.
func TestReviewMissionSkipsWhenLearnerDisabled(t *testing.T) {
	var calls atomic.Int32
	prov := &scriptedProvider{onCall: func(int32) llm.Message {
		calls.Add(1)
		return textMessage("x")
	}}
	s := learnerServerWith(t, prov)
	_, taskID := seedDoneTask(t, s)

	if _, err := s.m.pg.Exec(`UPDATE agents SET enabled=false WHERE key=$1`, LearnerAgentKey); err != nil {
		t.Fatal(err)
	}
	// Restore on cleanup: the test DB is shared across the suite, so a leaked
	// "disabled" row would silently neuter every later review test.
	t.Cleanup(func() {
		_, _ = s.m.pg.Exec(`UPDATE agents SET enabled=true WHERE key=$1`, LearnerAgentKey)
	})
	s.reviewMission(taskID)

	if calls.Load() != 0 {
		t.Fatalf("停用后不应调用 LLM, got %d", calls.Load())
	}
	done, err := s.lessonWatermark(taskID)
	if err != nil {
		t.Fatal(err)
	}
	if done {
		t.Fatal("跳过的复盘不应写水位")
	}
}

// The digest carries the mission's goal and trail, and respects the size cap even
// when the trail is huge.
func TestBuildMissionDigestContentAndCap(t *testing.T) {
	s := learnerServerWith(t, &scriptedProvider{onCall: func(int32) llm.Message { return textMessage("x") }})
	id, _ := seedDoneTask(t, s)
	taskID := strconv.FormatInt(id, 10)

	for i := 0; i < 400; i++ {
		if _, err := s.m.pg.Exec(`INSERT INTO activity(exploration_id, worker, kind, summary)
VALUES ((SELECT exploration_id FROM tasks WHERE id=$1),'planner','text',$2)`, id, strings.Repeat("长轨迹内容", 40)); err != nil {
			t.Fatal(err)
		}
	}

	digest, err := s.buildMissionDigest(taskID)
	if err != nil {
		t.Fatal(err)
	}
	if !strings.Contains(digest, "验证越权") {
		t.Fatal("摘要应包含任务目标")
	}
	if len(digest) > maxLessonInputChars+16 {
		t.Fatalf("摘要超出上限: %d > %d", len(digest), maxLessonInputChars)
	}
}

// nb builds a user-message activity the way the server records one (kind='user').
func nb(worker, summary string) db.Activity {
	return db.Activity{Worker: worker, Kind: "user", Summary: summary, Detail: summary}
}

// The memory block is only injected on a conversation's first turn.
func TestFirstTurnPendingDetectsAgentOutput(t *testing.T) {
	s := learnerServerWith(t, &scriptedProvider{onCall: func(int32) llm.Message { return textMessage("x") }})
	pg := s.m.pg
	conv, err := pg.CreateConversation("learner", "首轮回填测试", nil)
	if err != nil {
		t.Fatal(err)
	}
	fresh, err := pg.FirstTurnPending(conv.ID)
	if err != nil {
		t.Fatal(err)
	}
	if !fresh {
		t.Fatal("新会话应视为首轮")
	}
	// A user message alone still counts as the first turn (the agent hasn't run).
	if _, err := pg.AppendConvActivity(conv.ID, nb("user", "请复盘")); err != nil {
		t.Fatal(err)
	}
	fresh, err = pg.FirstTurnPending(conv.ID)
	if err != nil {
		t.Fatal(err)
	}
	if !fresh {
		t.Fatal("只有用户消息时仍属首轮")
	}
	// Once the agent produced anything, it is no longer the first turn.
	if _, err := pg.AppendConvActivity(conv.ID, db.Activity{Worker: "assistant", Kind: "text", Summary: "好的"}); err != nil {
		t.Fatal(err)
	}
	fresh, err = pg.FirstTurnPending(conv.ID)
	if err != nil {
		t.Fatal(err)
	}
	if fresh {
		t.Fatal("agent 已有输出后不应再算首轮")
	}
}
