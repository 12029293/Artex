package server

import (
	"context"
	"encoding/json"
	"fmt"
	"testing"
	"time"
	"unicode/utf8"

	"github.com/Autumn-27/artex/agent"
	actool "github.com/Autumn-27/norma/tool"
)

// uniqueTaskID produces an id that cannot collide with rows left by earlier runs
// in the shared test database.
func uniqueTaskID(t *testing.T) string {
	t.Helper()
	return fmt.Sprintf("test-%s-%d", t.Name(), time.Now().UnixNano())
}

// jsonRaw marshals a test argument map into the raw JSON tools expect.
func jsonRaw(t *testing.T, v any) json.RawMessage {
	t.Helper()
	b, err := json.Marshal(v)
	if err != nil {
		t.Fatal(err)
	}
	return b
}

// newLearnerServer builds the minimal Server the review path touches.
func newLearnerServer(t *testing.T) *Server {
	t.Helper()
	s, _ := newRetestServer(t)
	if err := s.seedMissionLearner(); err != nil {
		t.Fatal(err)
	}
	s.lessons = &missionLearning{running: map[string]bool{}}
	return s
}

// The learner agent, its tool binding and the lessons table must exist after the
// one-time seed, and the seed must be idempotent (a restart re-runs it).
func TestMissionLearnerSeed(t *testing.T) {
	s := newLearnerServer(t)
	pg := s.m.pg

	a, err := pg.GetAgentByKey(LearnerAgentKey)
	if err != nil || a == nil {
		t.Fatalf("learner agent missing: %v", err)
	}
	if !a.Enabled {
		t.Fatal("learner must be enabled so reviews run by default")
	}
	tool, err := pg.GetTool("record_mission_lesson")
	if err != nil || tool == nil {
		t.Fatalf("record_mission_lesson tool missing: %v", err)
	}
	if !tool.Enabled {
		t.Fatal("record_mission_lesson must be enabled")
	}
	var bound bool
	for _, k := range tool.Agents {
		if k == LearnerAgentKey {
			bound = true
		}
	}
	if !bound {
		t.Fatalf("record_mission_lesson must be bound to %s, got %v", LearnerAgentKey, tool.Agents)
	}

	// Re-running the seed must not duplicate the agent.
	if err := s.seedMissionLearner(); err != nil {
		t.Fatal(err)
	}
	var n int
	if err := pg.QueryRow(`SELECT count(*) FROM agents WHERE key=$1`, LearnerAgentKey).Scan(&n); err != nil {
		t.Fatal(err)
	}
	if n != 1 {
		t.Fatalf("seed not idempotent: %d learner rows", n)
	}
}

// A review happens at most once per task; the watermark is what enforces it.
func TestLessonWatermarkIsOncePerTask(t *testing.T) {
	s := newLearnerServer(t)
	pg := s.m.pg
	// Unique per run: the test DB is reused, and a fixed id would carry over the
	// watermark written by an earlier run.
	taskID := uniqueTaskID(t)

	done, err := s.lessonWatermark(taskID)
	if err != nil {
		t.Fatal(err)
	}
	if done {
		t.Fatal("fresh task must not be marked reviewed")
	}
	if _, err := pg.Exec(`INSERT INTO mission_lessons(task_id,conversation_id) VALUES ($1,1)
ON CONFLICT (task_id) DO NOTHING`, taskID); err != nil {
		t.Fatal(err)
	}
	if err := s.lessonRecord(taskID, 1, 0); err != nil {
		t.Fatal(err)
	}
	done, err = s.lessonWatermark(taskID)
	if err != nil {
		t.Fatal(err)
	}
	if !done {
		t.Fatal("watermark must be set after a review")
	}
	// Recording twice must not fail (unique task_id) — retries are harmless.
	if err := s.lessonRecord(taskID, 1, 0); err != nil {
		t.Fatalf("repeat record must be idempotent: %v", err)
	}
}

// Only one caller may claim a task; a second concurrent claimant must lose, so a
// duplicated terminal transition can't buy two LLM reviews.
func TestClaimLessonAllowsSingleWinner(t *testing.T) {
	s := newLearnerServer(t)
	taskID := uniqueTaskID(t)

	won, err := s.claimLesson(taskID)
	if err != nil {
		t.Fatal(err)
	}
	if !won {
		t.Fatal("first claim must win")
	}
	won, err = s.claimLesson(taskID)
	if err != nil {
		t.Fatal(err)
	}
	if won {
		t.Fatal("second claim must lose while the first is still running")
	}
	done, err := s.lessonWatermark(taskID)
	if err != nil {
		t.Fatal(err)
	}
	if !done {
		t.Fatal("a claimed task must already count as being reviewed")
	}
	// Once finished ('true'), a further claim still loses.
	if err := s.lessonRecord(taskID, 1, 0); err != nil {
		t.Fatal(err)
	}
	won, err = s.claimLesson(taskID)
	if err != nil {
		t.Fatal(err)
	}
	if won {
		t.Fatal("a finished review must not be re-claimable")
	}
}

// record_mission_lesson stores the structured conclusion on the review row.
func TestRecordMissionLessonTool(t *testing.T) {
	s := newLearnerServer(t)
	pg := s.m.pg
	taskID := uniqueTaskID(t)
	if _, err := pg.Exec(`INSERT INTO mission_lessons(task_id,conversation_id) VALUES ($1,7)
ON CONFLICT (task_id) DO NOTHING`, taskID); err != nil {
		t.Fatal(err)
	}
	tool := s.toolRecordLesson()
	res, err := tool.Call(context.Background(),
		jsonRaw(t, map[string]any{
			"task_id": taskID,
			"title":   "JWT 弱密钥可离线爆破",
			"lesson":  "先取 token，再看 alg，none/弱密钥优先试。",
			"tags":    "jwt, bruteforce，api",
			"outcome": "success",
		}), &actool.ToolContext{})
	if err != nil {
		t.Fatal(err)
	}
	if res.IsError {
		t.Fatalf("tool returned error: %+v", res)
	}
	var title, lesson, outcome string
	if err := pg.QueryRow(`SELECT title, lesson, outcome FROM mission_lessons WHERE task_id=$1`, taskID).
		Scan(&title, &lesson, &outcome); err != nil {
		t.Fatal(err)
	}
	if title != "JWT 弱密钥可离线爆破" || outcome != "success" {
		t.Fatalf("lesson not stored: title=%q outcome=%q", title, outcome)
	}
	if lesson == "" {
		t.Fatal("lesson body must be stored")
	}
}

// An invalid outcome is normalised rather than rejected: a review should never
// fail just because the model wrote something unexpected.
func TestRecordMissionLessonNormalisesOutcome(t *testing.T) {
	s := newLearnerServer(t)
	pg := s.m.pg
	taskID := uniqueTaskID(t)
	if _, err := pg.Exec(`INSERT INTO mission_lessons(task_id,conversation_id) VALUES ($1,8)
ON CONFLICT (task_id) DO NOTHING`, taskID); err != nil {
		t.Fatal(err)
	}
	tool := s.toolRecordLesson()
	if _, err := tool.Call(context.Background(), jsonRaw(t, map[string]any{
		"task_id": taskID, "title": "t", "lesson": "l", "outcome": "totally-made-up",
	}), &actool.ToolContext{}); err != nil {
		t.Fatal(err)
	}
	var outcome string
	if err := pg.QueryRow(`SELECT outcome FROM mission_lessons WHERE task_id=$1`, taskID).Scan(&outcome); err != nil {
		t.Fatal(err)
	}
	if outcome != "partial" {
		t.Fatalf("unknown outcome must fall back to partial, got %q", outcome)
	}
}

// splitTags handles both ASCII and CJK commas (models emit either).
func TestSplitTags(t *testing.T) {
	got := splitTags("jwt, bruteforce，api  id")
	want := []string{"jwt", "bruteforce", "api", "id"}
	if len(got) != len(want) {
		t.Fatalf("got %v want %v", got, want)
	}
	for i := range want {
		if got[i] != want[i] {
			t.Fatalf("got %v want %v", got, want)
		}
	}
	if got := splitTags("   "); len(got) != 0 {
		t.Fatalf("blank tags must yield nothing, got %v", got)
	}
}

// The learner must only get knowledge-capture tools (memory / skill / recorder),
// never offensive tooling that could start new scanning during a review.
func TestLearnerToolsAreNonOffensive(t *testing.T) {
	s := newLearnerServer(t)
	tools := s.learnerTools()
	want := map[string]bool{
		"RecordMemory": true, "RecallMemory": true,
		"create_skill": true, "update_skill_file": true,
		"record_mission_lesson": true,
	}
	got := map[string]bool{}
	for _, x := range tools {
		got[x.Name()] = true
		if !want[x.Name()] {
			t.Fatalf("learner 不应拿到工具 %q", x.Name())
		}
	}
	for name := range want {
		if !got[name] {
			t.Fatalf("learner 缺少工具 %q", name)
		}
	}
	// The default prompt must exist so the seeded agent is usable.
	if agent.LearnerDefaultPrompt == "" {
		t.Fatal("learner default prompt must not be empty")
	}
}

// truncate must never split a multi-byte rune.
func TestTruncateKeepsValidUTF8(t *testing.T) {
	s := "中文测试内容很长很长"
	for n := 0; n < len(s); n++ {
		got := truncate(s, n)
		if !utf8.ValidString(got) {
			t.Fatalf("truncate(%q, %d) produced invalid UTF-8: %q", s, n, got)
		}
	}
	if got := truncate("abc", 100); got != "abc" {
		t.Fatalf("short input must pass through, got %q", got)
	}
}
