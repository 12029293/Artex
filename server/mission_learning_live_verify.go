package server

// This file documents the manual end-to-end verification path that needs a real
// LLM endpoint. It is not a test: it is a compile-time-checked recipe used when a
// live deployment must prove the review loop works against the real provider.
//
// Covered by tests instead (no live model needed):
//   - TestReviewMissionEndToEnd          full review: memory + lesson + watermark
//   - TestReviewMissionIsOncePerTask     no duplicate spend per task
//   - TestReviewMissionSkipsWhenLearnerDisabled  disabled learner is a no-op
//   - TestBuildMissionDigestContentAndCap        digest content and size cap
//   - TestClaimLessonAllowsSingleWinner          concurrent claim safety
//
// Manual live check (on the deployed instance):
//  1. Configure a provider under 系统 → LLM 配置 and activate it.
//  2. Create a task and let it reach a terminal status (done/failed/timeout).
//  3. Watch the log for: `[learner] 任务 <id> 复盘完成,会话 #<conv>`
//  4. Open 系统 → 学习中心: the lesson appears under 复盘结论, and any memory the
//     learner wrote appears under 长期记忆.
//  5. Start a NEW conversation mentioning the same topic and confirm the memory is
//     injected at the top of the first user message (see withRecalledMemory).
