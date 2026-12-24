"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import {
  ArrowRight,
  BookOpen,
  CheckCircle2,
  Clapperboard,
  Copy,
  ExternalLink,
  Film,
  Globe,
  KeyRound,
  Layers,
  Loader2,
  Lock,
  Play,
  RefreshCw,
  ShieldAlert,
  ShieldCheck,
  Sparkles,
  Users,
  Wand2,
} from "lucide-react";
import { api, mediaAbsoluteUrl } from "@/lib/api";
import { formatCny } from "@/lib/labels";
import type { AutopilotStageId, AutopilotStateRecord, ProjectItem } from "@/lib/types";

interface AutopilotStudioPanelProps {
  project: ProjectItem;
  onOpenKeyVaultDrawer?: () => void;
  onLockAnimaticAndProceed: () => Promise<void>;
  onJumpToHybridV3: () => void;
  onJumpToVideoFactory: () => void;
  onRefreshAll: () => Promise<void>;
  onNotify: (msg: string, tone?: "info" | "ok" | "error") => void;
}

const STAGE_ORDER: AutopilotStageId[] = [
  "stage1_research",
  "stage2_script",
  "stage3_bible",
  "stage4_storyboard",
  "stage5_animatic",
];

export function AutopilotStudioPanel({
  project,
  onOpenKeyVaultDrawer,
  onLockAnimaticAndProceed,
  onJumpToHybridV3,
  onJumpToVideoFactory,
  onRefreshAll,
  onNotify,
}: AutopilotStudioPanelProps) {
  const [state, setState] = useState<AutopilotStateRecord | null>(null);
  const [loading, setLoading] = useState(true);
  const [seedPrompt, setSeedPrompt] = useState(project.brief_text || project.title);
  const [enableWebSearch, setEnableWebSearch] = useState(true);
  const [autoLockBible, setAutoLockBible] = useState(true);
  const [generateBibleImages, setGenerateBibleImages] = useState(true);
  const [activeStageTab, setActiveStageTab] = useState<AutopilotStageId>("stage1_research");

  const [runningJobId, setRunningJobId] = useState<string | null>(null);
  const [progressPct, setProgressPct] = useState(0);
  const [progressMsg, setProgressMsg] = useState("");
  const [locking, setLocking] = useState(false);

  const pollRef = useRef<ReturnType<typeof setInterval> | null>(null);
  const notifyRef = useRef(onNotify);
  const refreshAllRef = useRef(onRefreshAll);
  useEffect(() => {
    notifyRef.current = onNotify;
    refreshAllRef.current = onRefreshAll;
  }, [onNotify, onRefreshAll]);

  const loadState = useCallback(async () => {
    setLoading(true);
    try {
      const data = await api.getAutopilotState(project.id);
      setState(data);
      if (data.seed_prompt) setSeedPrompt(data.seed_prompt);
      // 自动聚焦到最新已完成的阶段，给用户最直观的成果视角
      const lastDone = [...data.stages].reverse().find((s) => s.status === "completed");
      if (lastDone) setActiveStageTab(lastDone.stage_id);
    } catch (err) {
      notifyRef.current(err instanceof Error ? err.message : "加载全自动制片总控状态失败", "error");
    } finally {
      setLoading(false);
    }
  }, [project.id]);

  useEffect(() => {
    void loadState();
    return () => {
      if (pollRef.current) clearInterval(pollRef.current);
    };
  }, [loadState]);

  const startRun = async (
    mode: "full_to_animatic" | "single_stage",
    targetStage?: AutopilotStageId
  ) => {
    if (!seedPrompt.trim()) {
      onNotify("请输入一句话创意或题材提示词（例如：秦始皇的皇帝之路）", "error");
      return;
    }
    try {
      const res = await api.triggerAutopilotRun(project.id, {
        seed_prompt: seedPrompt.trim(),
        mode,
        target_stage: targetStage || null,
        enable_web_search: enableWebSearch,
        auto_lock_bible: autoLockBible,
        generate_bible_images: generateBibleImages,
      });
      setRunningJobId(res.job_id);
      setProgressPct(5);
      setProgressMsg(
        mode === "full_to_animatic"
          ? "已启动 AI 全自动制片流水线（Stage 1 联网搜资料 → Stage 5 动态预演）..."
          : `正在执行单步阶段：${targetStage}...`
      );
      onNotify(
        mode === "full_to_animatic"
          ? "AI 全自动制片已启动！将依次自动搜资料、扩写剧本、建圣经、出分镜 Prompt 与带声动态预演。"
          : "已启动该阶段重跑",
        "ok"
      );

      if (pollRef.current) clearInterval(pollRef.current);
      pollRef.current = setInterval(async () => {
        try {
          const [job, latest] = await Promise.all([
            api.getJob(res.job_id),
            api.getAutopilotState(project.id).catch(() => null),
          ]);
          if (latest) {
            setState(latest);
            const activeSt = latest.stages.find((s) => s.status === "running");
            if (activeSt) {
              setActiveStageTab(activeSt.stage_id);
              setProgressMsg(`正在执行 ${activeSt.title}...`);
            }
          }
          setProgressPct(job.progress_pct || 10);

          if (job.status === "succeeded") {
            if (pollRef.current) clearInterval(pollRef.current);
            setRunningJobId(null);
            setProgressPct(100);
            setProgressMsg("全自动流水线执行完成！已停在付费视频门禁前，请审看产物与预演片。");
            const refreshed = await api.getAutopilotState(project.id);
            setState(refreshed);
            const lastDone = [...refreshed.stages].reverse().find((s) => s.status === "completed");
            if (lastDone) setActiveStageTab(lastDone.stage_id);
            await refreshAllRef.current();
            notifyRef.current(
              "全自动制片完成！考据、完整提示词、角色圣经、分镜与带声动态预演片均已写入项目库。",
              "ok"
            );
          } else if (job.status === "failed" || job.status === "cancelled") {
            if (pollRef.current) clearInterval(pollRef.current);
            setRunningJobId(null);
            setProgressMsg(job.error_message || "流水线执行失败");
            notifyRef.current(`全自动制片中断：${job.error_message || "请检查网络或 API Key"}`, "error");
          }
        } catch {
          // 忽略偶发轮询抖动
        }
      }, 1100);
    } catch (err) {
      onNotify(err instanceof Error ? err.message : "启动全自动制片失败", "error");
    }
  };

  const copyText = (text: string, label: string) => {
    navigator.clipboard?.writeText(text).catch(() => {});
    onNotify(`已复制${label}`, "ok");
  };

  if (loading && !state) {
    return (
      <div className="py-16 text-center text-[13.5px] text-[var(--text-muted)]">
        正在载入 AI 全自动制片总控流水线...
      </div>
    );
  }

  const completedCount = (state?.stages || []).filter((s) => s.status === "completed").length;

  return (
    <div className="space-y-5">
      {/* 顶部：一句话启动全自动制片总控面板 */}
      <section className="rounded-2xl border border-[var(--border-strong)] bg-[#111217] p-5">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div>
            <div className="flex flex-wrap items-center gap-2">
              <span className="inline-flex items-center gap-1.5 rounded-full border border-emerald-500/40 bg-emerald-500/15 px-2.5 py-0.5 text-[11px] font-semibold text-emerald-300">
                <Sparkles className="h-3 w-3" />
                AIVS 3.1 · AI 全自动制片总控（Autopilot）
              </span>
              <span className="rounded-full border border-[var(--border-strong)] bg-[#0b0c0e] px-2.5 py-0.5 text-[11px] text-[var(--text-muted)]">
                已完成 {completedCount}/5 阶段 · 累计实耗 {formatCny(state?.total_cost_cny ?? 0)}
              </span>
            </div>
            <h2 className="mt-2 text-[17px] font-semibold text-[var(--text-primary)]">
              只给一句话，自动走完「联网搜资料 → 扩写完整提示词与剧本 → 建角色圣经定妆 → 分镜 Prompt → 带声预演」
            </h2>
            <p className="mt-1 text-[12.5px] text-[var(--text-muted)]">
              全自动流水线严守 <span className="text-[var(--accent-bright)]">Animatic-First</span> 省钱铁律：自动跑完动态预演后暂停等待你审片锁稿，绝不私自触发昂贵云端视频抽卡。
            </p>
          </div>
          {onOpenKeyVaultDrawer && (
            <button
              type="button"
              onClick={onOpenKeyVaultDrawer}
              className="inline-flex shrink-0 items-center gap-1.5 rounded-full border border-[var(--accent-border)] bg-[var(--accent-surface)] px-3 py-1.5 text-[12px] font-medium text-[var(--accent-bright)] hover:bg-[var(--accent-surface)]/80"
            >
              <KeyRound className="h-3.5 w-3.5" />
              配置聚合站 API 密钥
            </button>
          )}
        </div>

        {/* 一句话提示词输入区 */}
        <div className="mt-4">
          <label className="mb-1.5 block text-[12px] font-medium text-[var(--text-secondary)]">
            项目核心一句话提示词 / 题材想法（AI 将据此自动联网查资料并展开全案）
          </label>
          <textarea
            rows={2}
            value={seedPrompt}
            onChange={(e) => setSeedPrompt(e.target.value)}
            placeholder="例如：秦始皇的皇帝之路，从少年质子到横扫六国称始皇帝，玄黑大秦暗黑电影史诗风..."
            className="w-full rounded-xl border border-[var(--border-strong)] bg-[#0b0c0e] px-3.5 py-2.5 text-[13.5px] leading-relaxed text-[var(--text-primary)] outline-none focus:border-[var(--accent)]"
          />
        </div>

        {/* 控制开关 + 水银启动主按钮 */}
        <div className="mt-3.5 flex flex-wrap items-center justify-between gap-3">
          <div className="flex flex-wrap items-center gap-4 text-[12px] text-[var(--text-secondary)]">
            <label className="inline-flex cursor-pointer items-center gap-1.5">
              <input
                type="checkbox"
                checked={enableWebSearch}
                onChange={(e) => setEnableWebSearch(e.target.checked)}
                className="h-3.5 w-3.5 accent-emerald-400"
              />
              <Globe className="h-3.5 w-3.5 text-sky-400" />
              联网搜考据资料
            </label>
            <label className="inline-flex cursor-pointer items-center gap-1.5">
              <input
                type="checkbox"
                checked={generateBibleImages}
                onChange={(e) => setGenerateBibleImages(e.target.checked)}
                className="h-3.5 w-3.5 accent-emerald-400"
              />
              自动出角色/场景定妆图
            </label>
            <label className="inline-flex cursor-pointer items-center gap-1.5">
              <input
                type="checkbox"
                checked={autoLockBible}
                onChange={(e) => setAutoLockBible(e.target.checked)}
                className="h-3.5 w-3.5 accent-emerald-400"
              />
              自动锁定圣经资产
            </label>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <button
              type="button"
              disabled={Boolean(runningJobId)}
              onClick={() => void startRun("single_stage", "stage1_research")}
              className="inline-flex items-center gap-1.5 rounded-full border border-[var(--border-strong)] bg-[#0b0c0e] px-3.5 py-1.5 text-[12.5px] text-[var(--text-secondary)] hover:border-[var(--accent-border)] hover:text-[var(--text-primary)] disabled:opacity-40"
            >
              <BookOpen className="h-3.5 w-3.5 text-[var(--accent)]" />
              仅先搜资料考据
            </button>
            <button
              type="button"
              data-testid="autopilot-run-full-btn"
              disabled={Boolean(runningJobId)}
              onClick={() => void startRun("full_to_animatic")}
              className="btn-mercury inline-flex items-center gap-1.5 rounded-full px-5 py-2 text-[13px] font-semibold disabled:opacity-50"
            >
              {runningJobId ? (
                <Loader2 className="h-4 w-4 animate-spin" />
              ) : (
                <Wand2 className="h-4 w-4" />
              )}
              {runningJobId ? `全自动制片执行中 ${progressPct}%` : "一键启动全自动制片（Stage 1 → 5）"}
            </button>
          </div>
        </div>

        {/* 翡翠绿渐变进度条 */}
        {(runningJobId || progressPct > 0) && (
          <div className="mt-4 rounded-xl border border-emerald-500/30 bg-[#0b0e0d] p-3">
            <div className="flex items-center justify-between gap-2 text-[12px]">
              <span className="text-emerald-300">{progressMsg || "流水线就绪"}</span>
              <span className="tabular font-mono text-emerald-400">{progressPct}%</span>
            </div>
            <div className="mt-2 h-2 w-full overflow-hidden rounded-full bg-white/10">
              <div
                className="h-full rounded-full transition-all duration-300"
                style={{
                  width: `${Math.max(3, Math.min(100, progressPct))}%`,
                  background: "linear-gradient(90deg, #10B981 0%, #34D399 100%)",
                }}
              />
            </div>
          </div>
        )}
      </section>

      {/* 中部：5 阶段可视化制片节点树（可随时切换查看或单步重跑） */}
      <div className="grid grid-cols-1 gap-2.5 sm:grid-cols-2 lg:grid-cols-5">
        {STAGE_ORDER.map((sid) => {
          const st = state?.stages.find((x) => x.stage_id === sid);
          const isSelected = activeStageTab === sid;
          const status = st?.status || "pending";
          return (
            <div
              key={sid}
              role="button"
              tabIndex={0}
              onClick={() => setActiveStageTab(sid)}
              onKeyDown={(e) => {
                if (e.key === "Enter" || e.key === " ") setActiveStageTab(sid);
              }}
              className={`cursor-pointer rounded-xl border p-3 transition-all ${
                isSelected
                  ? "border-[var(--accent-border)] bg-[var(--accent-surface)]/55 shadow-[0_0_24px_rgba(242,201,76,0.12)]"
                  : status === "completed"
                    ? "border-emerald-500/30 bg-emerald-500/[0.04] hover:border-emerald-500/50"
                    : "border-[var(--border-subtle)] bg-[#101116] hover:border-[var(--border-strong)]"
              }`}
            >
              <div className="flex items-center justify-between gap-1">
                <span
                  className={`inline-flex items-center gap-1 rounded px-1.5 py-0.5 text-[10px] font-semibold ${
                    status === "completed"
                      ? "bg-emerald-500/20 text-emerald-300"
                      : status === "running"
                        ? "bg-sky-500/20 text-sky-300"
                        : status === "failed"
                          ? "bg-rose-500/20 text-rose-300"
                          : "bg-white/[0.06] text-[var(--text-muted)]"
                  }`}
                >
                  {status === "completed" && <CheckCircle2 className="h-3 w-3" />}
                  {status === "running" && <Loader2 className="h-3 w-3 animate-spin" />}
                  {status === "completed"
                    ? "已完成"
                    : status === "running"
                      ? "执行中"
                      : status === "failed"
                        ? "中断"
                        : "待执行"}
                </span>

                <button
                  type="button"
                  disabled={Boolean(runningJobId)}
                  title="单独执行或重跑此阶段"
                  onClick={(e) => {
                    e.stopPropagation();
                    void startRun("single_stage", sid);
                  }}
                  className="rounded p-1 text-[var(--text-muted)] hover:bg-white/[0.08] hover:text-[var(--accent-bright)] disabled:opacity-30"
                >
                  <RefreshCw className="h-3 w-3" />
                </button>
              </div>
              <div className="mt-2 text-[12.5px] font-semibold text-[var(--text-primary)]">
                {st?.title || sid}
              </div>
              <p className="mt-1 line-clamp-2 text-[11px] leading-snug text-[var(--text-muted)]">
                {st?.summary || st?.desc || ""}
              </p>
            </div>
          );
        })}
      </div>

      {/* 下部：当前选中阶段的透明成果展台 */}
      <section className="rounded-2xl border border-[var(--border-subtle)] bg-[#101116] p-5">
        {/* STAGE 1：联网考据与视觉红线 */}
        {activeStageTab === "stage1_research" && (
          <div className="space-y-4">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <h3 className="flex items-center gap-2 text-[15px] font-semibold text-[var(--text-primary)]">
                <Globe className="h-4 w-4 text-sky-400" />
                Stage 1 产物：《题材联网考据与视觉红线白皮书》
              </h3>
              {state?.dossier && (
                <span className="text-[11.5px] text-[var(--text-muted)]">
                  检索词：{state.dossier.search_queries.join(" / ")} · 命中来源 {state.dossier.live_sources_found} 条
                </span>
              )}
            </div>

            {!state?.dossier ? (
              <div className="rounded-xl border border-dashed border-[var(--border-strong)] bg-[#0b0c0e] py-10 text-center text-[13px] text-[var(--text-muted)]">
                尚未执行题材搜资料。点击上方「一键启动全自动制片」或「仅先搜资料考据」即可自动联网整理史实、服化道红线与戏剧冲突。
              </div>
            ) : (
              <div className="space-y-4">
                <div className="rounded-xl border border-[var(--accent-border)]/50 bg-[var(--accent-surface)]/30 p-4">
                  <div className="text-[12px] font-semibold text-[var(--accent-bright)]">核心立意与题材定位</div>
                  <p className="mt-1 text-[13.5px] leading-relaxed text-[var(--text-primary)]">
                    {state.dossier.core_premise}
                  </p>
                </div>

                {/* 史实 / 叙事时间轴 */}
                <div>
                  <div className="mb-2 text-[12.5px] font-semibold text-[var(--text-secondary)]">
                    关键时间轴与短剧高燃冲突节点
                  </div>
                  <div className="grid grid-cols-1 gap-2.5 md:grid-cols-2">
                    {state.dossier.timeline_facts.map((tf, i) => (
                      <div key={i} className="rounded-xl border border-[var(--border-subtle)] bg-[#0c0d11] p-3.5">
                        <div className="text-[12.5px] font-semibold text-[var(--accent-bright)]">{tf.phase}</div>
                        <p className="mt-1 text-[12px] leading-relaxed text-[var(--text-secondary)]">{tf.fact}</p>
                        {tf.dramatic_value && (
                          <div className="mt-1.5 text-[11px] text-emerald-300">戏剧价值：{tf.dramatic_value}</div>
                        )}
                      </div>
                    ))}
                  </div>
                </div>

                {/* 服化道视觉考据红线 + 严禁穿帮清单 */}
                <div className="grid grid-cols-1 gap-3 md:grid-cols-2">
                  <div className="rounded-xl border border-emerald-500/30 bg-emerald-500/[0.04] p-4">
                    <div className="flex items-center gap-1.5 text-[12.5px] font-semibold text-emerald-300">
                      <ShieldCheck className="h-4 w-4" />
                      服化道与视觉考据硬规范（必须遵守）
                    </div>
                    <ul className="mt-2 space-y-1.5 text-[12px] leading-relaxed text-[var(--text-secondary)]">
                      {state.dossier.visual_authenticity_rules.map((r, i) => (
                        <li key={i}>• {r}</li>
                      ))}
                    </ul>
                  </div>

                  <div className="rounded-xl border border-rose-500/30 bg-rose-500/[0.04] p-4">
                    <div className="flex items-center gap-1.5 text-[12.5px] font-semibold text-rose-300">
                      <ShieldAlert className="h-4 w-4" />
                      严禁穿帮与禁用项（反向负面约束）
                    </div>
                    <ul className="mt-2 space-y-1.5 text-[12px] leading-relaxed text-[var(--text-secondary)]">
                      {state.dossier.forbidden_anachronisms.map((f, i) => (
                        <li key={i}>✕ {f}</li>
                      ))}
                    </ul>
                  </div>
                </div>

                {/* 真实检索到的公开网页来源 */}
                {state.dossier.raw_sources.length > 0 && (
                  <div>
                    <div className="mb-2 text-[12px] font-semibold text-[var(--text-muted)]">
                      联网抓取的原始公开资料来源（{state.dossier.raw_sources.length} 条）
                    </div>
                    <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
                      {state.dossier.raw_sources.map((src, i) => (
                        <a
                          key={i}
                          href={src.url}
                          target="_blank"
                          rel="noreferrer"
                          className="group rounded-lg border border-[var(--border-subtle)] bg-[#0c0d11] p-3 transition-colors hover:border-[var(--accent-border)]"
                        >
                          <div className="flex items-center justify-between gap-2 text-[12px] font-medium text-[var(--text-primary)] group-hover:text-[var(--accent-bright)]">
                            <span className="truncate">{src.title}</span>
                            <ExternalLink className="h-3 w-3 shrink-0 opacity-60" />
                          </div>
                          <p className="mt-1 line-clamp-2 text-[11px] text-[var(--text-muted)]">{src.snippet}</p>
                        </a>
                      ))}
                    </div>
                  </div>
                )}
              </div>
            )}
          </div>
        )}

        {/* STAGE 2：完整导演提示词与剧本 */}
        {activeStageTab === "stage2_script" && (
          <div className="space-y-4">
            <h3 className="flex items-center gap-2 text-[15px] font-semibold text-[var(--text-primary)]">
              <BookOpen className="h-4 w-4 text-[var(--accent)]" />
              Stage 2 产物：完整电影总风格提示词 & 戏剧剧本
            </h3>
            {!state?.script_package ? (
              <div className="rounded-xl border border-dashed border-[var(--border-strong)] bg-[#0b0c0e] py-10 text-center text-[13px] text-[var(--text-muted)]">
                尚未生成扩写剧本与完整导演提示词。请点击上方启动全自动制片。
              </div>
            ) : (
              <div className="space-y-4">
                <div className="rounded-xl border border-[var(--border-strong)] bg-[#0c0d11] p-4">
                  <div className="flex items-center justify-between gap-2">
                    <span className="text-[14px] font-semibold text-[var(--text-primary)]">
                      {state.script_package.episode_title}（剧本快照 v{state.script_package.version_no}）
                    </span>
                    <button
                      type="button"
                      onClick={() => copyText(state.script_package!.master_director_prompt, "电影总风格 Prompt")}
                      className="inline-flex items-center gap-1 rounded-full border border-[var(--border-strong)] px-2.5 py-1 text-[11px] text-[var(--text-secondary)] hover:border-[var(--accent-border)] hover:text-[var(--accent-bright)]"
                    >
                      <Copy className="h-3 w-3" />
                      复制全片风格总 Prompt
                    </button>
                  </div>
                  <p className="mt-1.5 text-[12.5px] text-[var(--accent-bright)]">{state.script_package.logline}</p>
                  <div className="mt-3 rounded-lg border border-[var(--border-subtle)] bg-[#07080a] p-3 font-mono text-[11.5px] leading-relaxed text-emerald-200/90">
                    {state.script_package.master_director_prompt}
                  </div>
                </div>

                <div className="grid grid-cols-1 gap-2.5 md:grid-cols-3">
                  {state.script_package.three_act_beats.map((b, i) => (
                    <div key={i} className="rounded-xl border border-[var(--border-subtle)] bg-[#0c0d11] p-3 text-[12px] leading-relaxed text-[var(--text-secondary)]">
                      {b}
                    </div>
                  ))}
                </div>

                <div className="rounded-xl border border-[var(--border-subtle)] bg-[#0c0d11] p-4">
                  <div className="mb-2 flex items-center justify-between">
                    <span className="text-[12.5px] font-semibold text-[var(--text-secondary)]">
                      纯净可配音台词 / 旁白剧本（已自动写入正式 PlanVersion）
                    </span>
                    <button
                      type="button"
                      onClick={() => copyText(state.script_package!.script_text, "完整剧本")}
                      className="inline-flex items-center gap-1 text-[11.5px] text-[var(--accent)] hover:underline"
                    >
                      <Copy className="h-3 w-3" />
                      复制剧本
                    </button>
                  </div>
                  <pre className="whitespace-pre-wrap font-sans text-[13px] leading-7 text-[var(--text-primary)]">
                    {state.script_package.script_text}
                  </pre>
                </div>
              </div>
            )}
          </div>
        )}

        {/* STAGE 3：自动建圣经与定妆照 */}
        {activeStageTab === "stage3_bible" && (
          <div className="space-y-4">
            <h3 className="flex items-center gap-2 text-[15px] font-semibold text-[var(--text-primary)]">
              <Users className="h-4 w-4 text-[var(--accent)]" />
              Stage 3 产物：自动入库的角色 / 场景 / 道具资产圣经（{state?.bible_assets.length ?? 0} 项）
            </h3>
            {!state || state.bible_assets.length === 0 ? (
              <div className="rounded-xl border border-dashed border-[var(--border-strong)] bg-[#0b0c0e] py-10 text-center text-[13px] text-[var(--text-muted)]">
                尚未自动创建角色与场景圣经。运行全自动流水线后，系统会自动建档并生成跨镜锁脸/锁服化道定妆照。
              </div>
            ) : (
              <div className="grid grid-cols-1 gap-3 md:grid-cols-2">
                {state.bible_assets.map((b) => (
                  <div
                    key={b.bible_asset_id}
                    className="flex gap-3.5 rounded-xl border border-[var(--border-subtle)] bg-[#0c0d11] p-3.5"
                  >
                    <div className="h-28 w-20 shrink-0 overflow-hidden rounded-lg border border-[var(--border-strong)] bg-[#151720]">
                      {b.anchor_stream_url ? (
                        <img
                          src={mediaAbsoluteUrl(b.anchor_stream_url) || undefined}
                          alt={b.name}
                          className="h-full w-full object-cover"
                        />
                      ) : (
                        <div className="grid h-full w-full place-items-center text-[11px] text-[var(--text-muted)]">
                          无锚图
                        </div>
                      )}
                    </div>
                    <div className="min-w-0 flex-1">
                      <div className="flex flex-wrap items-center justify-between gap-1">
                        <span className="text-[13.5px] font-semibold text-[var(--text-primary)]">{b.name}</span>
                        <span
                          className={`inline-flex items-center gap-1 rounded px-1.5 py-0.5 text-[10px] font-semibold ${
                            b.locked
                              ? "bg-emerald-500/20 text-emerald-300"
                              : "bg-white/[0.06] text-[var(--text-muted)]"
                          }`}
                        >
                          <Lock className="h-2.5 w-2.5" />
                          {b.locked ? "已锁定" : b.asset_type}
                        </span>
                      </div>
                      <p className="mt-1.5 line-clamp-3 font-mono text-[11px] leading-relaxed text-[var(--text-muted)]">
                        {b.canonical_prompt}
                      </p>
                      <button
                        type="button"
                        onClick={() => copyText(b.canonical_prompt, `${b.name} 圣经锚定词`)}
                        className="mt-2 inline-flex items-center gap-1 text-[11px] text-[var(--accent)] hover:underline"
                      >
                        <Copy className="h-3 w-3" />
                        复制角色/场景定妆 Prompt
                      </button>
                    </div>
                  </div>
                ))}
              </div>
            )}
          </div>
        )}

        {/* STAGE 4：完整分镜表 + 每镜生图/视频完整提示词 */}
        {activeStageTab === "stage4_storyboard" && (
          <div className="space-y-4">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <h3 className="flex items-center gap-2 text-[15px] font-semibold text-[var(--text-primary)]">
                <Clapperboard className="h-4 w-4 text-[var(--accent)]" />
                Stage 4 产物：电影级分镜表 & 逐镜完整生图 / 视频提示词（{state?.storyboard_shots.length ?? 0} 镜）
              </h3>
              <button
                type="button"
                onClick={onJumpToHybridV3}
                className="text-[12px] text-emerald-300 hover:underline"
              >
                去 3.0 创意混剪台逐镜混搭实拍/AI →
              </button>
            </div>
            {!state || state.storyboard_shots.length === 0 ? (
              <div className="rounded-xl border border-dashed border-[var(--border-strong)] bg-[#0b0c0e] py-10 text-center text-[13px] text-[var(--text-muted)]">
                尚未生成分镜与四模型完整提示词。
              </div>
            ) : (
              <div className="space-y-3">
                {state.storyboard_shots.map((sh) => (
                  <div
                    key={sh.shot_id}
                    className="rounded-xl border border-[var(--border-subtle)] bg-[#0c0d11] p-4"
                  >
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <div className="flex flex-wrap items-center gap-2">
                        <span className="tabular rounded bg-white/[0.08] px-2 py-0.5 font-mono text-[11.5px] font-bold text-[var(--text-primary)]">
                          镜 #{sh.order_index + 1}
                        </span>
                        <span className="text-[13.5px] font-semibold text-[var(--text-primary)]">{sh.beat_label}</span>
                        <span className="tabular text-[11.5px] text-[var(--text-muted)]">
                          {(sh.duration_ms / 1000).toFixed(1)}s · {sh.shot_size} · {sh.camera_motion}
                        </span>
                        {sh.bound_bible_names.map((bn) => (
                          <span
                            key={bn}
                            className="rounded border border-[var(--accent-border)]/50 bg-[var(--accent-surface)] px-1.5 py-0.5 text-[10.5px] text-[var(--accent-bright)]"
                          >
                            锚定：{bn}
                          </span>
                        ))}
                      </div>
                    </div>

                    <p className="mt-2 text-[12.5px] text-[var(--text-secondary)]">{sh.visual_desc}</p>
                    {sh.narration_text && (
                      <div className="mt-1.5 rounded-lg bg-[#12141c] px-3 py-1.5 text-[12px] text-[var(--text-primary)]">
                        <span className="text-[var(--accent)]">台词/旁白：</span>
                        {sh.narration_text}
                      </div>
                    )}

                    <div className="mt-3 grid grid-cols-1 gap-2.5 lg:grid-cols-2">
                      <div className="rounded-lg border border-[var(--border-subtle)] bg-[#08090c] p-2.5">
                        <div className="mb-1 flex items-center justify-between text-[11px] text-sky-300">
                          <span>首帧生图 Prompt（Flux / Nano Banana / Seedream）</span>
                          <button
                            type="button"
                            onClick={() => copyText(sh.image_prompt, `镜 #${sh.order_index + 1} 生图 Prompt`)}
                            className="inline-flex items-center gap-1 hover:underline"
                          >
                            <Copy className="h-3 w-3" />
                            复制
                          </button>
                        </div>
                        <div className="font-mono text-[11px] leading-relaxed text-[var(--text-muted)]">
                          {sh.image_prompt}
                        </div>
                      </div>

                      <div className="rounded-lg border border-[var(--border-subtle)] bg-[#08090c] p-2.5">
                        <div className="mb-1 flex items-center justify-between text-[11px] text-emerald-300">
                          <span>视频运镜 Prompt（Seedance / Kling / Veo 3）</span>
                          <button
                            type="button"
                            onClick={() => copyText(sh.video_prompt, `镜 #${sh.order_index + 1} 视频 Prompt`)}
                            className="inline-flex items-center gap-1 hover:underline"
                          >
                            <Copy className="h-3 w-3" />
                            复制
                          </button>
                        </div>
                        <div className="font-mono text-[11px] leading-relaxed text-[var(--text-muted)]">
                          {sh.video_prompt}
                        </div>
                      </div>
                    </div>
                  </div>
                ))}
              </div>
            )}
          </div>
        )}

        {/* STAGE 5：带声动态预演片 + 人工终审锁稿门禁 */}
        {activeStageTab === "stage5_animatic" && (
          <div className="space-y-4">
            <h3 className="flex items-center gap-2 text-[15px] font-semibold text-[var(--text-primary)]">
              <Film className="h-4 w-4 text-emerald-400" />
              Stage 5 产物：配音毫秒对齐 & 带声动态预演片（人工终审门禁）
            </h3>

            {!state?.animatic ? (
              <div className="rounded-xl border border-dashed border-[var(--border-strong)] bg-[#0b0c0e] py-10 text-center text-[13px] text-[var(--text-muted)]">
                尚未生成动态故事板预演片。请运行全自动制片流水线直至 Stage 5。
              </div>
            ) : (
              <div className="grid grid-cols-1 gap-5 lg:grid-cols-[300px_1fr]">
                <div className="overflow-hidden rounded-xl border border-emerald-500/40 bg-black">
                  <video
                    src={mediaAbsoluteUrl(state.animatic.video_stream_url) || undefined}
                    controls
                    playsInline
                    className="max-h-[460px] w-full bg-black object-contain"
                  />
                </div>

                <div className="flex flex-col justify-between gap-4 rounded-xl border border-[var(--border-strong)] bg-[#0c0d11] p-5">
                  <div className="space-y-3">
                    <div className="inline-flex items-center gap-2 rounded-full border border-[var(--accent-border)] bg-[var(--accent-surface)] px-3 py-1 text-[12px] font-semibold text-[var(--accent-bright)]">
                      <Layers className="h-3.5 w-3.5" />
                      {state.animatic_locked
                        ? "已通过人工终审锁稿 · 允许进入视频工厂"
                        : "已自动停在付费门禁前 · 等待你审看预演并确认锁稿"}
                    </div>

                    <div className="grid grid-cols-2 gap-2.5 sm:grid-cols-3">
                      <div className="rounded-lg border border-[var(--border-subtle)] bg-[#11131a] p-3">
                        <div className="text-[11px] text-[var(--text-muted)]">预演成片时长</div>
                        <div className="tabular mt-1 text-[16px] font-bold text-[var(--text-primary)]">
                          {(state.animatic.video_duration_ms / 1000).toFixed(2)}s
                        </div>
                      </div>
                      <div className="rounded-lg border border-[var(--border-subtle)] bg-[#11131a] p-3">
                        <div className="text-[11px] text-[var(--text-muted)]">音画同步误差</div>
                        <div className="tabular mt-1 text-[16px] font-bold text-emerald-400">
                          {state.animatic.sync_delta_ms} ms
                        </div>
                      </div>
                      <div className="rounded-lg border border-[var(--border-subtle)] bg-[#11131a] p-3">
                        <div className="text-[11px] text-[var(--text-muted)]">原子分镜数</div>
                        <div className="tabular mt-1 text-[16px] font-bold text-[var(--text-primary)]">
                          {state.animatic.shot_count} 镜
                        </div>
                      </div>
                    </div>

                    <p className="text-[12.5px] leading-relaxed text-[var(--text-secondary)]">
                      请先点击左侧播放器完整预览画面节奏、人物服化道与配音台词。若某一步（如考据重点、剧本台词或单镜提示词）想调整，可点击上方对应阶段卡片单独重跑；若满意，点击下方按钮即可正式锁稿放行视频生产！
                    </p>
                  </div>

                  <div className="flex flex-wrap items-center gap-2.5 border-t border-[var(--border-subtle)] pt-4">
                    {!state.animatic_locked ? (
                      <button
                        type="button"
                        disabled={locking}
                        onClick={async () => {
                          setLocking(true);
                          try {
                            await onLockAnimaticAndProceed();
                            await loadState();
                          } finally {
                            setLocking(false);
                          }
                        }}
                        className="btn-mercury inline-flex items-center gap-1.5 rounded-full px-5 py-2 text-[13px] font-semibold disabled:opacity-50"
                      >
                        <Lock className="h-3.5 w-3.5" />
                        {locking ? "锁稿中..." : "确认预演满意 · 锁稿并进入视频工厂"}
                        <ArrowRight className="h-3.5 w-3.5" />
                      </button>
                    ) : (
                      <button
                        type="button"
                        onClick={onJumpToVideoFactory}
                        className="btn-mercury inline-flex items-center gap-1.5 rounded-full px-5 py-2 text-[13px] font-semibold"
                      >
                        <Play className="h-3.5 w-3.5" />
                        前往 Step 5 视频工厂批量出片
                        <ArrowRight className="h-3.5 w-3.5" />
                      </button>
                    )}

                    <button
                      type="button"
                      onClick={onJumpToHybridV3}
                      className="inline-flex items-center gap-1.5 rounded-full border border-[var(--border-strong)] bg-[#0b0c0e] px-4 py-2 text-[12.5px] text-[var(--text-secondary)] hover:border-[var(--accent-border)] hover:text-[var(--text-primary)]"
                    >
                      进入 3.0 四源混剪台微调
                    </button>
                  </div>
                </div>
              </div>
            )}
          </div>
        )}
      </section>
    </div>
  );
}
