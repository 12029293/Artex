"use client";

import * as React from "react";
import { toast } from "sonner";
import {
  Bot,
  Brain,
  GraduationCap,
  RefreshCw,
  Sparkles,
  Tag,
  TrendingUp,
} from "lucide-react";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { ScrollArea } from "@/components/ui/scroll-area";
import { Skeleton } from "@/components/ui/skeleton";
import { Switch } from "@/components/ui/switch";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { api } from "@/lib/api";
import type { AutoLearnPayload, AutoLearnRuntime, MemoryItem, MissionLesson } from "@/lib/types";
import { cn } from "@/lib/utils";

// 学习中心：展示「课后复盘」产出的结论与长期记忆库。
// 复盘由后端在任务进入终态时自动触发（learner agent），这里只做只读展示，
// 让沉淀下来的经验可查、可追溯，而不是黑盒地躺在 agent 的上下文里。
//
// 页首另有「自主开关」一栏：自主学习（自己排课跑课）与自主进化（复读后自动升靶场
// 难度）两个手动按钮。这两个能力原来只能改 API 才能关，现在给了界面开关——
// 尤其是进化，它改的是靶场难度，必须能被人单独关掉而不牵连自主学习。

const OUTCOME_META: Record<string, { label: string; className: string }> = {
  success: { label: "成功", className: "bg-emerald-500/15 text-emerald-600 dark:text-emerald-400" },
  partial: { label: "部分达成", className: "bg-amber-500/15 text-amber-600 dark:text-amber-400" },
  failed: { label: "未达成", className: "bg-rose-500/15 text-rose-600 dark:text-rose-400" },
};

const TYPE_META: Record<string, { label: string; className: string }> = {
  project: { label: "目标", className: "bg-sky-500/15 text-sky-600 dark:text-sky-400" },
  feedback: { label: "方法", className: "bg-violet-500/15 text-violet-600 dark:text-violet-400" },
  reference: { label: "参考", className: "bg-slate-500/15 text-slate-600 dark:text-slate-400" },
  user: { label: "偏好", className: "bg-teal-500/15 text-teal-600 dark:text-teal-400" },
};

function fmtTime(ts: string | number | undefined) {
  if (!ts) return "-";
  const d = new Date(ts);
  if (Number.isNaN(d.getTime())) return "-";
  return d.toLocaleString("zh-CN", {
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
  });
}

function fmtDuration(ms: number) {
  if (!ms || ms < 0) return "-";
  const s = Math.round(ms / 1000);
  if (s < 60) return `${s}s`;
  return `${Math.floor(s / 60)}m${s % 60}s`;
}

export default function LearningPage() {
  const [lessons, setLessons] = React.useState<MissionLesson[]>([]);
  const [memories, setMemories] = React.useState<MemoryItem[]>([]);
  const [memDir, setMemDir] = React.useState("");
  const [loading, setLoading] = React.useState(true);
  const [refreshing, setRefreshing] = React.useState(false);
  // 自主学习 / 自主进化 的开关状态。null=还没拿到，按钮先禁用，避免用户
  // 在一个「其实是开着的」开关上误点一次关。
  const [autolearnOn, setAutolearnOn] = React.useState<boolean | null>(null);
  const [evolveOn, setEvolveOn] = React.useState<boolean | null>(null);
  const [rangeLevel, setRangeLevel] = React.useState(0);
  const [evolveMaxLevel, setEvolveMaxLevel] = React.useState(0);
  const [evolveReason, setEvolveReason] = React.useState("");
  const [savingAuto, setSavingAuto] = React.useState(false);
  const [savingEvolve, setSavingEvolve] = React.useState(false);

  const applyAutoState = React.useCallback((s: AutoLearnRuntime) => {
    setAutolearnOn(!!s.enabled);
    setEvolveOn(!!s.evolve_enabled);
    setRangeLevel(s.range_level ?? 0);
    setEvolveMaxLevel(s.evolve_max_level ?? 0);
    setEvolveReason(s.evolve_last_decision ?? "");
  }, []);

  const load = React.useCallback(
    async (silent = false) => {
      if (!silent) setLoading(true);
      else setRefreshing(true);
      try {
        // 三个请求并行：复盘结论 / 长期记忆 / 自主开关状态。自主学习状态拿不到
        // 不该拖垮整个页面（老版本后端没有这个字段），所以它单独兜底。
        const [ls, mem, auto] = await Promise.all([
          api.lessons(100),
          api.memories(),
          api.autolearn().catch(() => null),
        ]);
        setLessons(ls);
        setMemories(mem.memories ?? []);
        setMemDir(mem.dir ?? "");
        if (auto?.state) applyAutoState(auto.state);
      } catch (e) {
        // A brand-new install has neither endpoint populated yet; surface it softly.
        toast.error(`加载失败：${(e as Error).message}`);
      } finally {
        setLoading(false);
        setRefreshing(false);
      }
    },
    [applyAutoState],
  );

  React.useEffect(() => {
    void load();
  }, [load]);

  // 开关都是「乐观更新 + 失败回滚」：点下去立刻变，请求失败再弹回去并提示。
  const toggleAutoLearn = (v: boolean) => {
    setAutolearnOn(v); // optimistic
    setSavingAuto(true);
    api
      .setSettings({ autolearn_enabled: v })
      .then(() => {
        toast.success(v ? "已开启自主学习：空闲时自动排课跑课" : "已关闭自主学习：不再开新课，在跑的任务会自然跑完");
      })
      .catch((e) => {
        setAutolearnOn(!v); // revert
        toast.error(`保存失败：${(e as Error).message}`);
      })
      .finally(() => setSavingAuto(false));
  };

  const toggleEvolve = (v: boolean) => {
    setEvolveOn(v); // optimistic
    setSavingEvolve(true);
    api
      .setSettings({ evolve_enabled: v })
      .then(() => {
        toast.success(
          v
            ? "已开启自主进化：判定为复读后会自动提升靶场难度"
            : "已关闭自主进化：不再自动升档，当前靶场难度保持不变",
        );
        // 与后端保持一致：开启时不要留着「已关闭」的旧理由，否则开关是开的、
        // 说明却写着已关闭，用户会以为没生效。真正的判据文案由下一次 tick 覆盖。
        setEvolveReason(v ? "已开启，等待下一次决策" : "自主进化已关闭");
      })
      .catch((e) => {
        setEvolveOn(!v); // revert
        toast.error(`保存失败：${(e as Error).message}`);
      })
      .finally(() => setSavingEvolve(false));
  };

  return (
    <div className="flex h-full flex-col">
      <div className="flex items-center justify-between gap-4 border-b px-6 py-4">
        <div className="min-w-0">
          <h1 className="flex items-center gap-2 text-lg font-semibold">
            <GraduationCap className="size-5" />
            学习中心
          </h1>
          <p className="mt-1 truncate text-sm text-muted-foreground">
            每次任务结束后，复盘 Agent 会自动回顾执行轨迹，把可复用经验写进长期记忆与技能库。
          </p>
        </div>
        <Button
          variant="outline"
          size="sm"
          disabled={refreshing}
          onClick={() => void load(true)}
        >
          <RefreshCw className={cn("size-4", refreshing && "animate-spin")} />
          刷新
        </Button>
      </div>

      {/* 自主开关栏：两个能力各一个手动按钮，独立可控。
          进化只改「会不会自动升档」，不碰当前难度——关掉不等于降档。 */}
      <div className="flex flex-wrap items-stretch gap-3 border-b px-6 py-3">
        <div className="flex min-w-0 flex-1 items-center justify-between gap-3 rounded-lg border bg-card px-3 py-2">
          <div className="min-w-0">
            <p className="flex items-center gap-1.5 text-sm font-medium">
              <Bot className="size-4 shrink-0" />
              自主学习
            </p>
            <p className="mt-0.5 truncate text-xs text-muted-foreground">
              {autolearnOn === null
                ? "读取中…"
                : autolearnOn
                  ? "已开启 · 空闲时自己排课、跑课、评分"
                  : "已关闭 · 不再自动开新课"}
            </p>
          </div>
          <Switch
            id="autolearn-toggle"
            aria-label="自主学习开关"
            checked={!!autolearnOn}
            disabled={autolearnOn === null || savingAuto}
            onCheckedChange={toggleAutoLearn}
          />
        </div>

        <div className="flex min-w-0 flex-1 items-center justify-between gap-3 rounded-lg border bg-card px-3 py-2">
          <div className="min-w-0">
            <p className="flex items-center gap-1.5 text-sm font-medium">
              <TrendingUp className="size-4 shrink-0" />
              自主进化
              {rangeLevel > 0 ? (
                <Badge variant="outline" className="h-5 px-1.5 text-xs">
                  靶场 L{rangeLevel}
                  {evolveMaxLevel > 0 ? `/${evolveMaxLevel}` : ""}
                </Badge>
              ) : null}
            </p>
            <p className="mt-0.5 truncate text-xs text-muted-foreground">
              {evolveOn === null
                ? "读取中…"
                : evolveOn
                  ? evolveReason || "已开启 · 判定复读后自动升靶场难度"
                  : "已关闭 · 不会自动升档"}
            </p>
          </div>
          <Switch
            id="evolve-toggle"
            aria-label="自主进化开关"
            checked={!!evolveOn}
            disabled={evolveOn === null || savingEvolve}
            onCheckedChange={toggleEvolve}
          />
        </div>
      </div>

      <Tabs defaultValue="lessons" className="flex min-h-0 flex-1 flex-col">
        <div className="border-b px-6 py-2">
          <TabsList>
            <TabsTrigger value="lessons">
              <Sparkles className="size-4" />
              复盘结论
              <Badge variant="secondary" className="ml-1 h-5 px-1.5 text-xs">
                {lessons.length}
              </Badge>
            </TabsTrigger>
            <TabsTrigger value="memory">
              <Brain className="size-4" />
              长期记忆
              <Badge variant="secondary" className="ml-1 h-5 px-1.5 text-xs">
                {memories.length}
              </Badge>
            </TabsTrigger>
          </TabsList>
        </div>

        <TabsContent value="lessons" className="mt-0 min-h-0 flex-1">
          <ScrollArea className="h-full">
            <div className="space-y-3 p-6">
              {loading ? (
                <Skeleton className="h-28 w-full" />
              ) : lessons.length === 0 ? (
                <EmptyHint
                  title="还没有复盘记录"
                  hint="任意任务跑到结束（达成目标 / 失败 / 超时）后，系统会自动复盘一次。也可以在「Agent」页确认 learner 已启用。"
                />
              ) : (
                lessons.map((l) => <LessonCard key={l.task_id} lesson={l} />)
              )}
            </div>
          </ScrollArea>
        </TabsContent>

        <TabsContent value="memory" className="mt-0 min-h-0 flex-1">
          <ScrollArea className="h-full">
            <div className="space-y-3 p-6">
              {memDir ? (
                <p className="text-xs text-muted-foreground">
                  记忆库目录：<code className="rounded bg-muted px-1.5 py-0.5">{memDir}</code>
                  （Markdown 文件，可直接备份或手工编辑）
                </p>
              ) : null}
              {loading ? (
                <Skeleton className="h-28 w-full" />
              ) : memories.length === 0 ? (
                <EmptyHint
                  title="记忆库还是空的"
                  hint="复盘 Agent 会通过 RecordMemory 写入可复用经验；对话中遇到相关任务时会被自动召回并注入上下文。"
                />
              ) : (
                memories.map((m) => <MemoryCard key={m.name} mem={m} />)
              )}
            </div>
          </ScrollArea>
        </TabsContent>
      </Tabs>
    </div>
  );
}

function EmptyHint({ title, hint }: { title: string; hint: string }) {
  return (
    <div className="flex flex-col items-center justify-center gap-2 rounded-lg border border-dashed py-16 text-center">
      <p className="text-sm font-medium">{title}</p>
      <p className="max-w-md text-xs text-muted-foreground">{hint}</p>
    </div>
  );
}

function LessonCard({ lesson }: { lesson: MissionLesson }) {
  const meta = OUTCOME_META[lesson.outcome] ?? OUTCOME_META.partial;
  const tags = Array.isArray(lesson.tags) ? lesson.tags : [];
  return (
    <div className="rounded-lg border bg-card p-4">
      <div className="flex flex-wrap items-center gap-2">
        <Badge className={cn("border-0", meta.className)}>{meta.label}</Badge>
        <span className="text-sm font-medium">{lesson.title || "（未填写标题）"}</span>
        <span className="text-xs text-muted-foreground">任务 #{lesson.task_id}</span>
        <span className="ml-auto text-xs text-muted-foreground">
          {fmtTime(lesson.created_at)} · 耗时 {fmtDuration(lesson.duration_ms)}
        </span>
      </div>
      {tags.length > 0 ? (
        <div className="mt-2 flex flex-wrap items-center gap-1">
          <Tag className="size-3 text-muted-foreground" />
          {tags.map((t) => (
            <Badge key={t} variant="outline" className="h-5 px-1.5 text-xs">
              {t}
            </Badge>
          ))}
        </div>
      ) : null}
      <p className="mt-3 whitespace-pre-wrap text-sm leading-relaxed text-muted-foreground">
        {lesson.lesson || "（复盘未填写正文，可在对应会话中查看完整过程）"}
      </p>
    </div>
  );
}

function MemoryCard({ mem }: { mem: MemoryItem }) {
  const meta = TYPE_META[mem.type] ?? TYPE_META.project;
  return (
    <div className="rounded-lg border bg-card p-4">
      <div className="flex flex-wrap items-center gap-2">
        <Badge className={cn("border-0", meta.className)}>{meta.label}</Badge>
        <span className="font-mono text-sm font-medium">{mem.name}</span>
        <span className="ml-auto text-xs text-muted-foreground">{fmtTime(mem.mod_time)}</span>
      </div>
      {mem.description ? (
        <p className="mt-2 text-sm text-muted-foreground">{mem.description}</p>
      ) : null}
      <p className="mt-2 whitespace-pre-wrap text-sm leading-relaxed">{mem.content}</p>
    </div>
  );
}
