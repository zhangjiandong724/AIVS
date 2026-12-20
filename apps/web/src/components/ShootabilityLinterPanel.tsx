"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import {
  AlertTriangle,
  CheckCircle2,
  Cpu,
  Flame,
  Loader2,
  ShieldAlert,
  ShieldCheck,
  Sparkles,
  Wrench,
} from "lucide-react";
import { ApiClientError, api } from "@/lib/api";
import { formatCny } from "@/lib/labels";
import type {
  LintPreviewResponse,
  PlanVersionItem,
  ProjectItem,
  ShootabilityLintReport,
  ShotItem,
} from "@/lib/types";

interface ShootabilityLinterPanelProps {
  project: ProjectItem;
  onRefreshProjectData: () => Promise<void>;
  onNotify: (msg: string, tone?: "info" | "ok" | "error") => void;
}

const DIALECT_TABS = [
  { id: "flux", label: "Flux 关键帧" },
  { id: "kling", label: "可灵 Kling" },
  { id: "seedance", label: "即梦 Seedance" },
  { id: "veo", label: "Google Veo" },
] as const;

export function ShootabilityLinterPanel({
  project,
  onRefreshProjectData,
  onNotify,
}: ShootabilityLinterPanelProps) {
  const [activePlan, setActivePlan] = useState<PlanVersionItem | null>(null);
  const [shots, setShots] = useState<ShotItem[]>([]);
  const [report, setReport] = useState<ShootabilityLintReport | null>(null);
  const [fixLog, setFixLog] = useState<string[]>([]);
  const [dialect, setDialect] = useState<"flux" | "kling" | "seedance" | "veo">("flux");
  const [redTeamPreview, setRedTeamPreview] = useState<LintPreviewResponse | null>(null);

  const [busy, setBusy] = useState<string | null>(null);
  const [errorBanner, setErrorBanner] = useState<{ code: string; message: string } | null>(null);

  const loadData = useCallback(async () => {
    try {
      const plans = await api.listPlans(project.id);
      const act = plans.find((p) => p.is_active) || plans[0] || null;
      setActivePlan(act);
      if (act) {
        const res = await api.listPlanShots(project.id, act.id);
        setShots(res.shots);
        setReport(res.lint_report);
      } else {
        setShots([]);
        setReport(null);
      }
    } catch (err) {
      onNotify(err instanceof Error ? err.message : "加载分镜与可拍性报告失败", "error");
    }
  }, [project.id, onNotify]);

  useEffect(() => {
    setRedTeamPreview(null);
    setFixLog([]);
    setErrorBanner(null);
    void loadData();
  }, [project.id, loadData]);

  const handleCompile = async (autoFix: boolean) => {
    if (!activePlan) {
      onNotify("请先在 Step 03「脚本与广告法」生成策划脚本后再编译分镜", "error");
      return;
    }
    setBusy("compile");
    setErrorBanner(null);
    try {
      const res = await api.compilePlanShots(project.id, activePlan.id, autoFix);
      setShots(res.shots);
      setReport(res.lint_report);
      setFixLog(res.fix_actions);
      await onRefreshProjectData();
      const cost = res.ledger_entries.reduce((a, b) => a + b.amount_cny, 0);
      onNotify(
        `视觉导演已编译 ${res.shots.length} 个原子镜头（总时长误差 ${res.lint_report.duration_delta_ms}ms · 记账 ${formatCny(cost)}）`,
        "ok"
      );
    } catch (err) {
      if (err instanceof ApiClientError) {
        setErrorBanner({ code: err.code, message: err.message });
        onNotify(`[${err.code}] ${err.message}`, "error");
      } else {
        onNotify(err instanceof Error ? err.message : "编译分镜失败", "error");
      }
    } finally {
      setBusy(null);
    }
  };

  const handleAutoFix = async () => {
    if (!activePlan) return;
    setBusy("autofix");
    setErrorBanner(null);
    try {
      const res = await api.autofixPlanShots(project.id, activePlan.id);
      setShots(res.shots);
      setReport(res.lint_report);
      setFixLog(res.fix_actions);
      onNotify(`一键修复完成：当前 ERROR=${res.lint_report.error_count}，总镜数 ${res.shots.length}`, "ok");
    } catch (err) {
      onNotify(err instanceof Error ? err.message : "自动修复失败", "error");
    } finally {
      setBusy(null);
    }
  };

  // 红队演练：故意输入“15 秒一镜到底五人同时打麻将 + 全网第一根治 + 未绑产品圣经”
  const handleRunRedTeamDrill = async () => {
    setBusy("redteam");
    setErrorBanner(null);
    try {
      const res = await api.lintPreview(project.id, {
        script_text: "全网第一神器，100%根治所有难题，绝对有效！",
        target_duration_ms: 15000,
        apply_auto_fix: true,
        shots: [
          {
            beat_label: "违规超长高败率镜",
            duration_ms: 15000,
            shot_size: "中景",
            camera_motion: "一镜到底狂甩",
            visual_desc: "15秒一镜到底五人同时打麻将，同时桌上展示产品包装细节，特写手指穿针引线",
            narration_text: "本产品全网第一，100%根治，绝对有效！",
            bible_asset_ids: [],
            model_prompts: {},
          },
        ],
      });
      setRedTeamPreview(res);
      onNotify(
        `红队拦截命中 ${res.lint_report_before.error_count} 项 ERROR → 一键修复后降至 ${res.lint_report_after?.error_count ?? 0} 项 ERROR`,
        "ok"
      );
    } catch (err) {
      onNotify(err instanceof Error ? err.message : "红队沙盒运行失败", "error");
    } finally {
      setBusy(null);
    }
  };

  const activeMatrix = useMemo(() => report?.rule_matrix || [], [report]);

  return (
    <div className="@container w-full max-w-5xl min-w-0 space-y-5">
      {errorBanner && (
        <div
          role="alert"
          className="flex items-start gap-2.5 rounded-xl border border-[rgba(248,113,113,0.45)] bg-[var(--danger-surface)] px-4 py-3 text-[12.5px] text-[#fecaca]"
        >
          <ShieldAlert className="mt-0.5 h-4 w-4 shrink-0 text-[var(--danger)]" />
          <div>
            <span className="font-semibold text-[var(--danger)]">[{errorBanner.code}] </span>
            <span>{errorBanner.message}</span>
          </div>
        </div>
      )}

      {/* 顶栏控制卡 */}
      <section className="rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-4 @lg:p-5">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div className="min-w-0 flex-1">
            <div className="flex flex-wrap items-center gap-2">
              <Cpu className="h-4 w-4 shrink-0 text-[var(--accent)]" />
              <h2 className="text-[15px] font-semibold text-[var(--text-primary)]">
                专家 3 · 视觉导演与 10 条可拍性编译器（SL-001 ~ SL-010）
              </h2>
            </div>
            <p className="mt-1 text-[12.5px] text-[var(--text-muted)]">
              将激活脚本 {activePlan ? `v${activePlan.version_no}` : "（待生成）"} 编译为 2–5 秒原子分镜 + Flux/Kling/Seedance/Veo 四方言 Prompt，硬拦截不可拍动作、超长镜与违禁词。
            </p>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <button
              type="button"
              disabled={busy !== null}
              onClick={() => void handleRunRedTeamDrill()}
              className="inline-flex items-center gap-1.5 rounded-xl border border-[rgba(245,158,11,0.45)] bg-[var(--warn-surface)] px-3 py-2 text-[12px] font-medium text-[var(--warn)] hover:brightness-110 disabled:opacity-50"
            >
              {busy === "redteam" ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Flame className="h-3.5 w-3.5" />}
              红队爆破演练
            </button>
            <button
              type="button"
              disabled={busy !== null || !activePlan}
              onClick={() => void handleCompile(true)}
              className="btn-mercury inline-flex items-center gap-1.5 rounded-xl px-4 py-2 text-[12.5px] font-semibold disabled:opacity-50"
            >
              {busy === "compile" ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Sparkles className="h-3.5 w-3.5" />}
              编译原子分镜 &amp; 全检
            </button>
          </div>
        </div>

        {/* 10 条可拍性规则矩阵 */}
        {activeMatrix.length > 0 && (
          <div className="mt-4 space-y-3">
            <div className="flex flex-wrap items-center justify-between gap-2 text-[12px]">
              <div className="flex items-center gap-2">
                {report?.passed ? (
                  <span className="inline-flex items-center gap-1.5 font-semibold text-[var(--ok)]">
                    <ShieldCheck className="h-4 w-4" />
                    10 条可拍性硬红线全部绿灯（{report.total_shots} 镜 · 总长 {(report.total_duration_ms / 1000).toFixed(2)}s · 误差 {report.duration_delta_ms}ms）
                  </span>
                ) : (
                  <span className="inline-flex items-center gap-1.5 font-semibold text-[var(--danger)]">
                    <AlertTriangle className="h-4 w-4" />
                    拦截 {report?.error_count} 项 ERROR / {report?.warning_count} 项 WARN
                  </span>
                )}
              </div>
              {report && !report.passed && (
                <button
                  type="button"
                  disabled={busy !== null}
                  onClick={() => void handleAutoFix()}
                  className="btn-mercury inline-flex items-center gap-1 rounded-lg px-3 py-1 text-[12px] font-semibold"
                >
                  <Wrench className="h-3.5 w-3.5" />
                  一键自动修复
                </button>
              )}
            </div>

            <div className="grid grid-cols-1 gap-2 @md:grid-cols-2 @2xl:grid-cols-5">
              {activeMatrix.map((rule) => (
                <div
                  key={rule.rule_id}
                  className={`rounded-lg border px-2.5 py-2 text-[11.5px] ${
                    rule.passed
                      ? "border-[var(--border-subtle)] bg-[#0b0c10]"
                      : rule.severity === "ERROR"
                        ? "border-[rgba(248,113,113,0.45)] bg-[var(--danger-surface)]"
                        : "border-[rgba(245,158,11,0.4)] bg-[var(--warn-surface)]"
                  }`}
                >
                  <div className="flex items-center justify-between">
                    <span className="font-mono font-semibold text-[var(--text-primary)]">{rule.rule_id}</span>
                    {rule.passed ? (
                      <CheckCircle2 className="h-3.5 w-3.5 text-[var(--ok)]" />
                    ) : (
                      <span className="tabular font-semibold text-[var(--danger)]">{rule.hit_count} 命中</span>
                    )}
                  </div>
                  <div className="mt-1 truncate text-[11px] text-[var(--text-muted)]" title={rule.title}>
                    {rule.title}
                  </div>
                </div>
              ))}
            </div>
          </div>
        )}
      </section>

      {/* 红队爆破演练结果对比卡 */}
      {redTeamPreview && (
        <section className="rounded-2xl border border-[rgba(245,158,11,0.4)] bg-[#13110c] p-4 @lg:p-5 space-y-3">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex items-center gap-2 text-[13.5px] font-semibold text-[var(--warn)]">
              <Flame className="h-4 w-4" />
              红队负面用例实爆对比（「15 秒一镜到底五人同时打麻将 + 全网第一根治」）
            </div>
            <span className="tabular text-[12px] text-[var(--ok)]">
              拦截 {redTeamPreview.lint_report_before.error_count} ERROR → 修复后 {redTeamPreview.lint_report_after?.error_count ?? 0} ERROR（拆为 {redTeamPreview.fixed_shots?.length ?? 0} 个原子镜）
            </span>
          </div>
          <div className="grid grid-cols-1 gap-3 @xl:grid-cols-2">
            <div className="rounded-xl border border-[rgba(248,113,113,0.35)] bg-black/40 p-3 space-y-1.5">
              <div className="text-[11.5px] font-semibold text-[var(--danger)]">修复前 Linter 拦截清单</div>
              {redTeamPreview.lint_report_before.issues.map((iss, i) => (
                <div key={i} className="text-[11.5px] text-[#fecaca]">
                  <span className="font-mono font-semibold">[{iss.rule_id}]</span> {iss.title}
                </div>
              ))}
            </div>
            <div className="rounded-xl border border-[rgba(52,211,153,0.35)] bg-black/40 p-3 space-y-1.5">
              <div className="text-[11.5px] font-semibold text-[var(--ok)]">一键自动修复动作日志</div>
              {redTeamPreview.fix_actions.map((act, i) => (
                <div key={i} className="text-[11.5px] text-[var(--text-secondary)]">
                  • {act}
                </div>
              ))}
            </div>
          </div>
        </section>
      )}

      {/* 原子分镜与 4 模型方言 Prompt 面板 */}
      {shots.length > 0 && (
        <section className="space-y-3">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h3 className="text-[14px] font-semibold text-[var(--text-primary)]">
              已编译原子分镜与多模型方言 Prompt（共 {shots.length} 镜）
            </h3>
            <div className="flex flex-wrap gap-1.5">
              {DIALECT_TABS.map((t) => (
                <button
                  key={t.id}
                  type="button"
                  onClick={() => setDialect(t.id)}
                  className={`rounded-full px-2.5 py-1 text-[11.5px] font-medium ${
                    dialect === t.id
                      ? "pill-mercury"
                      : "border border-[var(--border-subtle)] bg-[var(--bg-surface)] text-[var(--text-secondary)]"
                  }`}
                >
                  {t.label}
                </button>
              ))}
            </div>
          </div>

          {fixLog.length > 0 && (
            <div className="rounded-xl border border-[var(--border-subtle)] bg-[#0b0c10] px-3.5 py-2.5 text-[11.5px] text-[var(--text-muted)]">
              最近自动修复：{fixLog.slice(0, 4).join(" · ")}
            </div>
          )}

          <div className="space-y-2.5">
            {shots.map((s) => (
              <div
                key={s.id}
                className="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-3.5 space-y-2"
              >
                <div className="flex flex-wrap items-center justify-between gap-2 text-[12.5px]">
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="tabular rounded bg-white/[0.08] px-1.5 py-0.5 font-mono text-[11px] font-semibold text-white">
                      #{s.order_index + 1}
                    </span>
                    <span className="font-semibold text-[var(--text-primary)]">{s.beat_label}</span>
                    <span className="text-[11.5px] text-[var(--accent-bright)]">
                      {s.shot_size} · {s.camera_motion}
                    </span>
                  </div>
                  <span className="tabular text-[11.5px] text-[var(--text-muted)]">
                    {(s.start_ms / 1000).toFixed(2)}s – {((s.start_ms + s.duration_ms) / 1000).toFixed(2)}s (
                    {(s.duration_ms / 1000).toFixed(2)}s)
                  </span>
                </div>
                <p className="text-[12.5px] text-[var(--text-secondary)]">{s.visual_desc}</p>
                {s.narration_text && (
                  <div className="text-[12px] text-[var(--text-muted)]">旁白：「{s.narration_text}」</div>
                )}
                <div className="rounded-lg border border-[var(--border-subtle)] bg-[#090a0d] px-3 py-2 font-mono text-[11px] leading-relaxed text-[var(--text-secondary)]">
                  <span className="mr-1.5 font-semibold uppercase text-[var(--accent)]">[{dialect}]</span>
                  {s.model_prompts[dialect] || "未编译方言"}
                </div>
              </div>
            ))}
          </div>
        </section>
      )}
    </div>
  );
}
