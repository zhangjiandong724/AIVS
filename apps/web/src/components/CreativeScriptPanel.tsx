"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import {
  AlertTriangle,
  ArrowRight,
  CheckCircle2,
  Compass,
  History,
  Loader2,
  RotateCcw,
  Save,
  ShieldAlert,
  ShieldCheck,
  Sparkles,
  Wand2,
} from "lucide-react";
import { ApiClientError, api } from "@/lib/api";
import { formatCny } from "@/lib/labels";
import type { PlanVersionItem, ProjectItem, StrategistDiagnosis } from "@/lib/types";

interface CreativeScriptPanelProps {
  project: ProjectItem;
  onJumpToLinter: () => void;
  onRefreshProjectData: () => Promise<void>;
  onRefreshAll: () => Promise<void>;
  onNotify: (msg: string, tone?: "info" | "ok" | "error") => void;
}

const DIRECTION_TABS = [
  { idx: 0, label: "方向 A · 视觉微距质感流" },
  { idx: 1, label: "方向 B · 痛点反差痛击流" },
  { idx: 2, label: "方向 C · 情绪叙事共鸣流" },
] as const;

export function CreativeScriptPanel({
  project,
  onJumpToLinter,
  onRefreshProjectData,
  onRefreshAll,
  onNotify,
}: CreativeScriptPanelProps) {
  const [diagnosis, setDiagnosis] = useState<StrategistDiagnosis | null>(null);
  const [plans, setPlans] = useState<PlanVersionItem[]>([]);
  const [selectedDirection, setSelectedDirection] = useState<number>(0);
  const [customInstruction, setCustomInstruction] = useState("");
  const [draftScript, setDraftScript] = useState("");

  const [busyAction, setBusyAction] = useState<string | null>(null);
  const [errorBanner, setErrorBanner] = useState<{ code: string; message: string } | null>(null);

  const loadPlans = useCallback(async () => {
    try {
      const list = await api.listPlans(project.id);
      setPlans(list);
      const active = list.find((p) => p.is_active) || list[0] || null;
      if (active) {
        setSelectedDirection(active.direction_index);
        setDraftScript(active.script_text);
      }
    } catch (err) {
      onNotify(err instanceof Error ? err.message : "加载策划版本失败", "error");
    }
  }, [project.id, onNotify]);

  useEffect(() => {
    setDiagnosis(null);
    setErrorBanner(null);
    void loadPlans();
  }, [project.id, loadPlans]);

  const activePlan = useMemo(
    () => plans.find((p) => p.is_active) || plans[0] || null,
    [plans]
  );

  const handleError = (err: unknown, fallback: string) => {
    if (err instanceof ApiClientError) {
      setErrorBanner({ code: err.code, message: err.message });
      onNotify(`[${err.code}] ${err.message}`, "error");
    } else {
      onNotify(err instanceof Error ? err.message : fallback, "error");
    }
  };

  const handleRunStrategist = async () => {
    setBusyAction("strategize");
    setErrorBanner(null);
    try {
      const res = await api.runStrategist(project.id, customInstruction.trim());
      setDiagnosis(res.diagnosis);
      await onRefreshProjectData();
      onNotify(
        `制片策略师诊断完成（缺口 ${res.diagnosis.gap_questions.length} 问 · 已入账 ${formatCny(res.diagnosis.cost_cny)}）`,
        "ok"
      );
    } catch (err) {
      handleError(err, "策略师诊断失败");
    } finally {
      setBusyAction(null);
    }
  };

  const handleGenerateDirection = async (dirIndex: number) => {
    setSelectedDirection(dirIndex);
    setBusyAction(`gen-${dirIndex}`);
    setErrorBanner(null);
    try {
      const res = await api.generatePlan(project.id, {
        direction_index: dirIndex,
        custom_instruction: customInstruction.trim(),
      });
      await loadPlans();
      await onRefreshProjectData();
      await onRefreshAll();
      setDraftScript(res.plan.script_text);
      const costSum = res.ledger_entries.reduce((acc, x) => acc + x.amount_cny, 0);
      onNotify(
        `已切换并生成不可变快照 v${res.plan.version_no}（方向 ${dirIndex + 1} · 记账 ${formatCny(costSum)}）`,
        "ok"
      );
    } catch (err) {
      handleError(err, "生成创意脚本失败");
    } finally {
      setBusyAction(null);
    }
  };

  const handleSaveManual = async () => {
    if (!draftScript.trim()) return;
    setBusyAction("save");
    setErrorBanner(null);
    try {
      const created = await api.saveManualPlan(project.id, {
        script_text: draftScript,
        direction_index: selectedDirection,
        base_version_id: activePlan?.id || null,
      });
      await loadPlans();
      await onRefreshAll();
      onNotify(
        created.ad_law_warnings.length > 0
          ? `已保存为新快照 v${created.version_no}，广告法雷达检测到 ${created.ad_law_warnings.length} 处高危词！`
          : `已保存为不可变快照 v${created.version_no}，广告法零违禁词通过`,
        created.ad_law_warnings.length > 0 ? "info" : "ok"
      );
    } catch (err) {
      handleError(err, "保存脚本快照失败");
    } finally {
      setBusyAction(null);
    }
  };

  const handleSanitizeAdLaw = async () => {
    if (!activePlan) return;
    setBusyAction("sanitize");
    setErrorBanner(null);
    try {
      const res = await api.sanitizePlanAdLaw(project.id, activePlan.id);
      await loadPlans();
      await onRefreshAll();
      setDraftScript(res.plan.script_text);
      onNotify(
        `已自动合规替换 ${res.replaced_count} 处《广告法》红线词，派生新快照 v${res.plan.version_no}`,
        "ok"
      );
    } catch (err) {
      handleError(err, "广告法清洗失败");
    } finally {
      setBusyAction(null);
    }
  };

  const handleRollback = async (versionId: string, versionNo: number) => {
    setBusyAction(`rb-${versionId}`);
    setErrorBanner(null);
    try {
      const restored = await api.rollbackPlan(project.id, versionId);
      await loadPlans();
      await onRefreshAll();
      setDraftScript(restored.script_text);
      onNotify(`已无损回滚激活脚本至历史快照 v${versionNo}`, "ok");
    } catch (err) {
      handleError(err, "回滚快照失败");
    } finally {
      setBusyAction(null);
    }
  };

  const handleInjectAdLawRedTeam = () => {
    setDraftScript((prev) => {
      const base = prev.trim() || `【片名】${project.title} 商业测试脚本`;
      return `${base}\n【红队广告法演练】本品荣获全网第一销量冠军，国家级权威认证，100%根治日常痛点，绝对有效立竿见影！`;
    });
    onNotify("已向编辑框注入《广告法》高危极限词样本，点击「保存为新快照」即可触发雷达拦截与一键合规清洗", "info");
  };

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

      {/* 专家 1：制片策略师诊断卡（缺口 <= 3 问 + 三档算力预估） */}
      <section className="rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-4 @lg:p-5">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div className="min-w-0 flex-1">
            <div className="flex flex-wrap items-center gap-2">
              <Compass className="h-4 w-4 shrink-0 text-[var(--accent)]" />
              <h2 className="text-[15px] font-semibold text-[var(--text-primary)]">
                专家 1 · 制片策略师（缺口 ≤ 3 问 + 三档预算预估）
              </h2>
            </div>
            <p className="mt-1 text-[12.5px] text-[var(--text-muted)]">
              结合项目简报、已锁圣经与参考片骨架，自动排查核心缺口并输出基于本机 RTX 4080 增效的三档算力成本测算。
            </p>
          </div>
          <button
            type="button"
            disabled={busyAction !== null}
            onClick={() => void handleRunStrategist()}
            className="btn-mercury inline-flex shrink-0 items-center gap-1.5 rounded-xl px-4 py-2 text-[12.5px] font-semibold disabled:opacity-50"
          >
            {busyAction === "strategize" ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Sparkles className="h-3.5 w-3.5" />}
            运行策略师诊断
          </button>
        </div>

        {diagnosis && (
          <div className="mt-4 space-y-4">
            <div className="grid grid-cols-1 gap-3 @xl:grid-cols-2">
              <div className="rounded-xl border border-[var(--border-subtle)] bg-[#0b0c10] p-3.5">
                <div className="text-[11.5px] font-semibold text-[var(--accent)]">核心卖点与 3 秒钩子策略</div>
                <ul className="mt-2 space-y-1 text-[12.5px] text-[var(--text-secondary)]">
                  {diagnosis.core_selling_points.map((pt, i) => (
                    <li key={i}>• {pt}</li>
                  ))}
                </ul>
                <div className="mt-2 border-t border-[var(--border-subtle)] pt-2 text-[12px] text-[var(--text-muted)]">
                  钩子策略：{diagnosis.hook_strategy}
                </div>
              </div>

              <div className="rounded-xl border border-[var(--accent-border)] bg-[#0b0c10] p-3.5">
                <div className="flex items-center justify-between text-[11.5px] font-semibold text-[var(--accent-bright)]">
                  <span>缺口精准追问（严格 ≤ 3 问）</span>
                  <span className="tabular text-[var(--text-muted)]">{diagnosis.gap_questions.length}/3</span>
                </div>
                {diagnosis.gap_questions.length === 0 ? (
                  <p className="mt-2 text-[12.5px] text-[var(--ok)]">所有关键商业与圣经前提均已齐备，可直接开写脚本！</p>
                ) : (
                  <ol className="mt-2 list-decimal space-y-1.5 pl-4 text-[12.5px] text-[var(--text-primary)]">
                    {diagnosis.gap_questions.map((q, i) => (
                      <li key={i}>{q}</li>
                    ))}
                  </ol>
                )}
              </div>
            </div>

            <div className="grid grid-cols-1 gap-3 @2xl:grid-cols-3">
              {diagnosis.cost_tiers.map((tier) => (
                <div
                  key={tier.tier_id}
                  className={`rounded-xl border p-3.5 ${
                    tier.recommended
                      ? "border-[var(--accent-border)] bg-[#14161d]"
                      : "border-[var(--border-subtle)] bg-[#0b0c10]"
                  }`}
                >
                  <div className="flex items-start justify-between gap-2">
                    <span className="text-[12.5px] font-semibold text-[var(--text-primary)]">{tier.label}</span>
                    {tier.recommended && (
                      <span className="badge-mercury shrink-0 whitespace-nowrap rounded-full px-2 py-0.5 text-[10px] font-bold">
                        推荐
                      </span>
                    )}
                  </div>
                  <div className="tabular mt-2 flex flex-wrap items-baseline gap-x-2 gap-y-1">
                    <span className="text-[20px] font-semibold text-[var(--text-primary)]">
                      {formatCny(tier.estimated_cost_cny)}
                    </span>
                    <span className="whitespace-nowrap text-[11.5px] text-[var(--text-muted)]">
                      约 {tier.estimated_shots} 镜
                    </span>
                    {tier.estimated_margin_pct !== null && (
                      <span className="whitespace-nowrap text-[11.5px] font-medium text-[var(--ok)]">
                        毛利 {tier.estimated_margin_pct}%
                      </span>
                    )}
                  </div>
                  <p className="mt-1.5 text-[11.5px] leading-relaxed text-[var(--text-muted)]">
                    {tier.pipeline_summary}
                  </p>
                </div>
              ))}
            </div>
          </div>
        )}
      </section>

      {/* 专家 2：平台编剧（3 个真正差异化创意方向 + 不可变版本快照） */}
      <section className="rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-4 @lg:p-5 space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <h2 className="text-[15px] font-semibold text-[var(--text-primary)]">
              专家 2 · 平台编剧（3 差异化方向 &amp; 不可变快照）
            </h2>
            <p className="mt-0.5 text-[12.5px] text-[var(--text-muted)]">
              切换任意方向将真实调用 LLM 网关重算脚本并派生全新 <code className="text-[var(--accent-bright)]">plan_versions</code> 快照，支持随时回滚。
            </p>
          </div>
          {activePlan && (
            <button
              type="button"
              onClick={onJumpToLinter}
              className="inline-flex items-center gap-1.5 rounded-lg border border-[var(--accent-border)] bg-[var(--accent-surface)] px-3 py-1.5 text-[12px] font-medium text-[var(--accent-bright)] hover:brightness-110"
            >
              进入 Step 04 编译分镜与 10 规则校验
              <ArrowRight className="h-3.5 w-3.5" />
            </button>
          )}
        </div>

        <input
          value={customInstruction}
          onChange={(e) => setCustomInstruction(e.target.value)}
          placeholder="可选：补充编剧定制指令（如：强调 15Bar 黄金萃取油脂与 3 秒静音悬念）"
          className="w-full px-3.5 py-2 text-[13px]"
        />

        {/* 3 差异化创意方向卡片 */}
        <div className="grid grid-cols-1 gap-3 @2xl:grid-cols-3">
          {DIRECTION_TABS.map((tab) => {
            const dirMeta = activePlan?.directions.find((d) => d.direction_index === tab.idx);
            const isSelected = activePlan ? activePlan.direction_index === tab.idx : selectedDirection === tab.idx;
            const loadingThis = busyAction === `gen-${tab.idx}`;
            return (
              <div
                key={tab.idx}
                className={`flex flex-col justify-between rounded-xl border p-3.5 transition-colors ${
                  isSelected
                    ? "border-[var(--accent-border)] bg-[#14161e]"
                    : "border-[var(--border-subtle)] bg-[#0b0c10]"
                }`}
              >
                <div>
                  <div className="flex items-center justify-between gap-2">
                    <span className="text-[12.5px] font-semibold text-[var(--text-primary)]">
                      {dirMeta?.style_tag || tab.label}
                    </span>
                    {isSelected && (
                      <span className="shrink-0 whitespace-nowrap rounded bg-[var(--accent-surface)] px-1.5 py-0.5 text-[10.5px] text-[var(--accent-bright)]">
                        当前方向
                      </span>
                    )}
                  </div>
                  <div className="mt-1 text-[12px] font-medium text-[var(--text-secondary)]">
                    {dirMeta?.title || "点击下方按钮真实生成差异化商业脚本"}
                  </div>
                  {dirMeta && (
                    <p className="mt-1.5 line-clamp-3 text-[11.5px] leading-relaxed text-[var(--text-muted)]">
                      3 秒钩子：{dirMeta.hook_3s}
                    </p>
                  )}
                </div>

                <button
                  type="button"
                  disabled={busyAction !== null}
                  onClick={() => void handleGenerateDirection(tab.idx)}
                  className={`mt-3 inline-flex w-full items-center justify-center gap-1.5 rounded-lg px-3 py-1.5 text-[12px] font-semibold transition-all disabled:opacity-50 ${
                    isSelected
                      ? "btn-mercury"
                      : "border border-[var(--border-strong)] bg-[var(--bg-surface)] text-[var(--text-primary)] hover:border-[var(--accent-border)]"
                  }`}
                >
                  {loadingThis ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Wand2 className="h-3.5 w-3.5" />}
                  {isSelected ? "按此方向重算新快照" : "切换并生成此方向"}
                </button>
              </div>
            );
          })}
        </div>

        {/* 脚本文案编辑区 + 《广告法》红线雷达 */}
        <div className="grid grid-cols-1 gap-4 @2xl:grid-cols-12">
          <div className="@2xl:col-span-7 space-y-2.5">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <label className="text-[12.5px] font-medium text-[var(--text-secondary)]">
                当前激活脚本正文 {activePlan ? `（v${activePlan.version_no} · ${activePlan.created_by}）` : "（未生成）"}
              </label>
              <button
                type="button"
                onClick={handleInjectAdLawRedTeam}
                className="text-[11.5px] text-[var(--warn)] hover:underline"
              >
                + 注入广告法违禁词测雷达
              </button>
            </div>
            <textarea
              rows={9}
              value={draftScript}
              onChange={(e) => setDraftScript(e.target.value)}
              placeholder="点击上方任意创意方向自动生成商业脚本，或直接在此手写脚本文案..."
              className="w-full px-3.5 py-2.5 text-[13px] leading-relaxed"
            />
            <div className="flex flex-wrap items-center justify-between gap-2">
              <span className="text-[11.5px] text-[var(--text-muted)]">
                每次保存均派生全新不可变版本，绝不覆盖历史快照
              </span>
              <button
                type="button"
                disabled={busyAction !== null || !draftScript.trim()}
                onClick={() => void handleSaveManual()}
                className="inline-flex items-center gap-1.5 rounded-lg border border-[var(--border-strong)] bg-[#0c0d11] px-3.5 py-1.5 text-[12.5px] font-medium text-[var(--text-primary)] hover:border-[var(--accent-border)] disabled:opacity-50"
              >
                {busyAction === "save" ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Save className="h-3.5 w-3.5" />}
                保存为不可变新快照
              </button>
            </div>
          </div>

          {/* 《广告法》红线词雷达 */}
          <div className="@2xl:col-span-5 flex flex-col rounded-xl border border-[var(--border-subtle)] bg-[#0b0c10] p-3.5">
            <div className="flex items-center justify-between gap-2">
              <div className="flex items-center gap-1.5 text-[13px] font-semibold text-[var(--text-primary)]">
                {activePlan && activePlan.ad_law_warnings.length > 0 ? (
                  <AlertTriangle className="h-4 w-4 text-[var(--danger)]" />
                ) : (
                  <ShieldCheck className="h-4 w-4 text-[var(--ok)]" />
                )}
                《广告法》红线雷达 (SL-008)
              </div>
              {activePlan && activePlan.ad_law_warnings.length > 0 && (
                <button
                  type="button"
                  disabled={busyAction !== null}
                  onClick={() => void handleSanitizeAdLaw()}
                  className="btn-mercury rounded-lg px-2.5 py-1 text-[11.5px] font-semibold disabled:opacity-50"
                >
                  {busyAction === "sanitize" ? "清洗中..." : "一键合规清洗"}
                </button>
              )}
            </div>

            {!activePlan ? (
              <p className="mt-3 text-[12px] text-[var(--text-muted)]">生成或保存脚本后自动执行 6 大类《广告法》红线扫描。</p>
            ) : activePlan.ad_law_warnings.length === 0 ? (
              <div className="mt-3 rounded-lg border border-[rgba(52,211,153,0.3)] bg-[var(--ok-surface)] p-3 text-[12px] text-[var(--ok)]">
                当前激活版本 v{activePlan.version_no} 零《广告法》极限词/医疗根治词命中，可安全进入配音与分镜编译！
              </div>
            ) : (
              <div className="mt-3 max-h-[220px] space-y-2 overflow-y-auto pr-1">
                {activePlan.ad_law_warnings.map((w, idx) => (
                  <div
                    key={`${w.matched_text}-${idx}`}
                    className="rounded-lg border border-[rgba(248,113,113,0.4)] bg-[var(--danger-surface)] p-2.5 text-[12px]"
                  >
                    <div className="flex items-center justify-between gap-2">
                      <span className="font-semibold text-[#fecaca]">命中：「{w.matched_text}」</span>
                      <span className="rounded bg-black/40 px-1.5 py-0.5 text-[10.5px] text-[var(--danger)]">
                        {w.category_label}
                      </span>
                    </div>
                    <div className="mt-1 text-[11.5px] text-[var(--ok)]">
                      合规替换建议 → 「{w.suggested_replacement}」
                    </div>
                  </div>
                ))}
              </div>
            )}
          </div>
        </div>
      </section>

      {/* 不可变版本快照时间轴 + 一键回滚 */}
      <section className="rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-4 @lg:p-5">
        <div className="flex items-center justify-between gap-2">
          <div className="flex items-center gap-2 text-[14px] font-semibold text-[var(--text-primary)]">
            <History className="h-4 w-4 text-[var(--accent)]" />
            不可变策划版本历史（{plans.length} 个快照）
          </div>
          <span className="text-[11.5px] text-[var(--text-muted)]">支持秒级回滚至任意历史方向与文案</span>
        </div>

        {plans.length === 0 ? (
          <p className="mt-3 text-[12.5px] text-[var(--text-muted)]">暂无策划快照，点击上方任意创意方向立即生成 v1。</p>
        ) : (
          <div className="mt-3 divide-y divide-[var(--border-subtle)] rounded-xl border border-[var(--border-subtle)] bg-[#0b0c10]">
            {plans.map((p) => (
              <div key={p.id} className="flex flex-wrap items-center justify-between gap-3 px-4 py-3 text-[12.5px]">
                <div className="min-w-0 flex-1">
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="tabular font-semibold text-[var(--text-primary)]">v{p.version_no}</span>
                    <span className="rounded border border-[var(--border-strong)] bg-white/[0.04] px-1.5 py-0.5 text-[11px] text-[var(--text-secondary)]">
                      方向 {p.direction_index + 1} · {p.created_by}
                    </span>
                    {p.is_active && (
                      <span className="pill-mercury rounded-full px-2 py-0.5 text-[10.5px] font-semibold">当前激活</span>
                    )}
                    {p.ad_law_warnings.length > 0 ? (
                      <span className="text-[11px] text-[var(--danger)]">广告法告警 {p.ad_law_warnings.length}</span>
                    ) : (
                      <span className="inline-flex items-center gap-1 text-[11px] text-[var(--ok)]">
                        <CheckCircle2 className="h-3 w-3" /> 合规绿灯
                      </span>
                    )}
                    <span className="tabular text-[11px] text-[var(--text-muted)]">{p.shot_count} 镜</span>
                  </div>
                  <p className="mt-1 truncate text-[12px] text-[var(--text-muted)]">
                    {p.script_text.replace(/\s+/g, " ")}
                  </p>
                </div>

                {!p.is_active && (
                  <button
                    type="button"
                    disabled={busyAction !== null}
                    onClick={() => void handleRollback(p.id, p.version_no)}
                    className="inline-flex shrink-0 items-center gap-1 rounded-lg border border-[var(--border-strong)] bg-[var(--bg-surface)] px-2.5 py-1 text-[12px] text-[var(--text-primary)] hover:border-[var(--accent-border)]"
                  >
                    <RotateCcw className="h-3 w-3" />
                    回滚此版
                  </button>
                )}
              </div>
            ))}
          </div>
        )}
      </section>
    </div>
  );
}
