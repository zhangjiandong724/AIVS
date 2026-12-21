"use client";

import { useCallback, useEffect, useState } from "react";
import {
  AlertTriangle,
  CheckCircle2,
  Flame,
  Loader2,
  PenLine,
  ShieldAlert,
  ShieldCheck,
  Wallet,
} from "lucide-react";
import { ApiClientError, api } from "@/lib/api";
import { formatCny } from "@/lib/labels";
import type { BudgetCircuitBreakerReport, CostLedgerItem, ProjectItem, ProjectStage } from "@/lib/types";

interface BudgetBreakerPanelProps {
  project: ProjectItem;
  costs: CostLedgerItem[];
  refreshNonce: number;
  onOpenRaiseBudgetModal: (project: ProjectItem) => void;
  onOpenAddCostModal: (projectId: string, stage: ProjectStage) => void;
  onOpenNewOrderModal: () => void;
  onNotify: (msg: string, tone?: "info" | "ok" | "error") => void;
}

const ADAPTER_LABELS: Record<string, string> = {
  video: "视频工厂抽卡",
  image: "关键帧与生图",
  llm: "策划与编剧 LLM",
  vision: "参考片视觉拆解",
  tts: "神经网络配音",
  bgm: "商业配乐 BGM",
  sfx: "拟音 SFX",
  manual: "人工/手工记账",
};

export function BudgetBreakerPanel({
  project,
  costs,
  refreshNonce,
  onOpenRaiseBudgetModal,
  onOpenAddCostModal,
  onOpenNewOrderModal,
  onNotify,
}: BudgetBreakerPanelProps) {
  const [report, setReport] = useState<BudgetCircuitBreakerReport | null>(null);
  const [drilling, setDrilling] = useState(false);
  const [drillResult, setDrillResult] = useState<{ code: string; message: string } | null>(null);

  const loadReport = useCallback(async () => {
    try {
      const data = await api.getBudgetBreaker(project.id);
      setReport(data);
    } catch (err) {
      onNotify(err instanceof Error ? err.message : "加载预算熔断器状态失败", "error");
    }
  }, [project.id, onNotify]);

  useEffect(() => {
    void loadReport();
  }, [loadReport, refreshNonce, project.budget_cap_cny, costs.length]);

  const handleRedTeamDrill = async () => {
    setDrilling(true);
    setDrillResult(null);
    try {
      await api.drillBudgetBreaker(project.id, {
        simulated_cap_cny: 1.0,
        probe_video_cost_cny: 1.2,
      });
      onNotify("演练未触发熔断（当前模拟额度足够）", "info");
    } catch (err) {
      if (err instanceof ApiClientError) {
        setDrillResult({ code: err.code, message: err.message });
        onNotify(`红队 ¥1.00 硬熔断生效 [${err.code}]：已物理拒绝视频生成！`, "ok");
      } else {
        onNotify(err instanceof Error ? err.message : "熔断演练异常", "error");
      }
    } finally {
      setDrilling(false);
    }
  };

  if (!report) {
    return (
      <div className="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-6 text-center text-[13px] text-[var(--text-muted)]">
        正在加载实时预算熔断器账本...
      </div>
    );
  }

  const snap = report.snapshot;
  const fin = report.order_financials;
  const barPct = Math.min(100, Math.max(0, snap.usage_pct));

  return (
    <div className="@container w-full max-w-4xl space-y-5">
      {/* 1. 预算熔断器核心监控卡（0% -> 80% 黄牌预警 -> 100% 硬熔断） */}
      <section className="rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-5 space-y-4">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div className="min-w-0 flex-1">
            <div className="flex flex-wrap items-center gap-2">
              <Wallet className="h-4 w-4 text-[var(--accent)]" />
              <h2 className="text-[15px] font-semibold text-[var(--text-primary)]">
                预算熔断器（Budget Circuit Breaker · 默认报价 25% 红线）
              </h2>
              <span
                className={`inline-flex items-center gap-1 rounded-full border px-2.5 py-0.5 text-[11px] font-medium ${
                  report.status_level === "circuit_broken"
                    ? "border-[rgba(248,113,113,0.5)] bg-[var(--danger-surface)] text-[var(--danger)]"
                    : report.status_level === "warning_80"
                      ? "border-[rgba(245,158,11,0.5)] bg-[var(--warn-surface)] text-[var(--warn)]"
                      : "border-[rgba(52,211,153,0.45)] bg-[var(--ok-surface)] text-[var(--ok)]"
                }`}
              >
                {report.status_level === "circuit_broken" ? (
                  <ShieldAlert className="h-3 w-3" />
                ) : report.status_level === "warning_80" ? (
                  <AlertTriangle className="h-3 w-3" />
                ) : (
                  <ShieldCheck className="h-3 w-3" />
                )}
                {report.status_label}
              </span>
            </div>
            <p className="mt-1 text-[12.5px] text-[var(--text-muted)]">
              全链路付费生成入口均挂载并发预占守卫：实耗达 {report.warning_threshold_pct}% 触发黄牌预警，达 100% 物理熔断返回 HTTP 402，仅允许负责人填理由并签字提额放行。
            </p>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <button
              type="button"
              disabled={drilling}
              onClick={() => void handleRedTeamDrill()}
              className="inline-flex items-center gap-1.5 rounded-xl border border-[rgba(245,158,11,0.45)] bg-[var(--warn-surface)] px-3 py-1.5 text-[12px] font-medium text-[var(--warn)] hover:brightness-110 disabled:opacity-50"
            >
              {drilling ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Flame className="h-3.5 w-3.5" />}
              红队测 ¥1.00 硬熔断 (402)
            </button>
            <button
              type="button"
              onClick={() => onOpenAddCostModal(project.id, project.stage)}
              className="rounded-xl border border-[var(--border-strong)] bg-[#0b0c10] px-3 py-1.5 text-[12px] text-[var(--text-secondary)] hover:text-white"
            >
              手工记账
            </button>
            <button
              type="button"
              onClick={() => onOpenRaiseBudgetModal(project)}
              className="btn-mercury inline-flex items-center gap-1.5 rounded-xl px-4 py-1.5 text-[12.5px] font-semibold"
            >
              <PenLine className="h-3.5 w-3.5" />
              负责人签字提额
            </button>
          </div>
        </div>

        {/* 4 项财务经营核心指标 */}
        <div className="grid grid-cols-1 gap-3 @md:grid-cols-2 @3xl:grid-cols-4">
          <div className="rounded-xl border border-[var(--border-subtle)] bg-[#0b0c10] p-3.5">
            <div className="text-[11.5px] text-[var(--text-muted)]">累计实耗 / 熔断红线</div>
            <div className="tabular mt-1 text-[18px] font-semibold text-[var(--text-primary)]">
              {formatCny(snap.spent_cny)}{" "}
              <span className="text-[12px] font-normal text-[var(--text-muted)]">/ {formatCny(snap.budget_cap_cny)}</span>
            </div>
            <div className="tabular mt-0.5 text-[11px] text-[var(--text-secondary)]">
              已用 {snap.usage_pct.toFixed(1)}% · 剩余 {formatCny(snap.remaining_cny)}
            </div>
          </div>

          <div className="rounded-xl border border-[var(--border-subtle)] bg-[#0b0c10] p-3.5">
            <div className="text-[11.5px] text-[var(--text-muted)]">在途预占 &amp; 废片损耗</div>
            <div className="tabular mt-1 text-[18px] font-semibold text-[var(--warn)]">
              {formatCny(snap.wasted_take_cny)}
            </div>
            <div className="tabular mt-0.5 text-[11px] text-[var(--text-secondary)]">
              并发预占 {formatCny(snap.reserved_cny)} · 重试损耗 {formatCny(snap.retry_cost_cny)}
            </div>
          </div>

          <div className="rounded-xl border border-[var(--border-subtle)] bg-[#0b0c10] p-3.5">
            <div className="text-[11.5px] text-[var(--text-muted)]">商业报价 &amp; 25% 标准红线</div>
            <div className="tabular mt-1 text-[18px] font-semibold text-[var(--accent-bright)]">
              {fin ? formatCny(fin.quote_cny) : "未绑订单"}
            </div>
            <div className="tabular mt-0.5 text-[11px] text-[var(--text-muted)]">
              {report.default_25pct_cap_cny != null
                ? `25% 标准上限 ${formatCny(report.default_25pct_cap_cny)}`
                : "可绑定商业订单自动锁定 25% 红线"}
            </div>
          </div>

          <div className="rounded-xl border border-[var(--border-subtle)] bg-[#0b0c10] p-3.5">
            <div className="text-[11.5px] text-[var(--text-muted)]">实时毛利 &amp; 毛利率</div>
            <div className="tabular mt-1 text-[18px] font-semibold text-[var(--ok)]">
              {fin ? `${fin.gross_margin_pct.toFixed(1)}%` : "—"}
            </div>
            <div className="tabular mt-0.5 text-[11px] text-[var(--text-secondary)]">
              {fin ? `毛利 ${formatCny(fin.gross_profit_cny)}（算力占比 ${fin.compute_cost_ratio_pct.toFixed(2)}%）` : "等待绑定合同报价"}
            </div>
          </div>
        </div>

        {/* 带 80% 黄牌刻度线的熔断进度条 */}
        <div className="space-y-1.5">
          <div className="flex items-center justify-between text-[11.5px] text-[var(--text-secondary)]">
            <span>熔断水位进度（{snap.usage_pct.toFixed(2)}%）</span>
            <span className="text-[var(--text-muted)]">80% 黄牌预警线 · 100% 物理熔断线</span>
          </div>
          <div className="relative h-2.5 w-full overflow-hidden rounded-full bg-white/[0.06]">
            <div
              className={`h-full rounded-full transition-all duration-300 ${
                report.status_level === "circuit_broken"
                  ? "bg-[var(--danger)]"
                  : report.status_level === "warning_80"
                    ? "bg-[var(--warn)]"
                    : "bg-[var(--ok)]"
              }`}
              style={{ width: `${Math.max(2, barPct)}%` }}
            />
            <div
              className="absolute bottom-0 top-0 w-[2px] bg-amber-400/90"
              style={{ left: `${report.warning_threshold_pct}%` }}
              title="80% 黄牌预警线"
            />
          </div>
        </div>

        {drillResult && (
          <div
            role="alert"
            className="flex items-start gap-2.5 rounded-xl border border-[rgba(248,113,113,0.45)] bg-[var(--danger-surface)] px-4 py-3 text-[12.5px] text-[#fecaca]"
          >
            <ShieldAlert className="mt-0.5 h-4 w-4 shrink-0 text-[var(--danger)]" />
            <div>
              <span className="font-semibold text-[var(--danger)]">[{drillResult.code}] </span>
              <span>{drillResult.message}（红队无损演练：已验证 ¥1.00 红线 100% 拦截新视频生成，未改动原项目预算）</span>
            </div>
          </div>
        )}
      </section>

      {/* 2. 分模态算力占比 + 负责人签字提额审计凭证 */}
      <div className="grid grid-cols-1 gap-4 @xl:grid-cols-2">
        <section className="rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-4 space-y-3">
          <div className="flex items-center justify-between">
            <h3 className="text-[13.5px] font-semibold text-[var(--text-primary)]">
              分模态算力消耗结构（与 cost_ledger 零误差对账）
            </h3>
            <button
              type="button"
              onClick={onOpenNewOrderModal}
              className="text-[12px] text-[var(--accent)] hover:underline"
            >
              + 绑定新订单
            </button>
          </div>
          {report.breakdown_by_adapter.length === 0 ? (
            <div className="py-4 text-[12.5px] text-[var(--text-muted)]">暂无算力消耗明细</div>
          ) : (
            <div className="space-y-2.5">
              {report.breakdown_by_adapter.map((b) => (
                <div key={b.adapter_type} className="space-y-1">
                  <div className="flex items-center justify-between text-[12px]">
                    <span className="text-[var(--text-secondary)]">
                      {ADAPTER_LABELS[b.adapter_type] || b.adapter_type}
                    </span>
                    <span className="tabular font-medium text-[var(--text-primary)]">
                      {formatCny(b.amount_cny)}（{b.share_pct.toFixed(1)}%）
                    </span>
                  </div>
                  <div className="h-1.5 w-full overflow-hidden rounded-full bg-white/[0.06]">
                    <div
                      className="h-full rounded-full bg-[var(--accent)]"
                      style={{ width: `${Math.max(4, b.share_pct)}%` }}
                    />
                  </div>
                </div>
              ))}
            </div>
          )}
        </section>

        <section className="rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-4 space-y-3">
          <div className="flex items-center justify-between">
            <h3 className="text-[13.5px] font-semibold text-[var(--text-primary)]">
              负责人签字提额审计凭证（{report.overrides.length} 笔）
            </h3>
            <span className="text-[11px] text-[var(--ok)]">SHA-256 不可篡改</span>
          </div>
          {report.overrides.length === 0 ? (
            <div className="rounded-xl border border-dashed border-[var(--border-subtle)] bg-[#0b0c10] p-4 text-[12px] text-[var(--text-muted)]">
              尚无提额放行记录。触发预算熔断或需扩容额度时，点击上方「负责人签字提额」写入签字理由与审计哈希。
            </div>
          ) : (
            <div className="max-h-[210px] space-y-2 overflow-y-auto pr-1">
              {report.overrides.map((ov) => (
                <div
                  key={ov.override_id}
                  className="rounded-xl border border-[var(--border-subtle)] bg-[#0b0c10] p-3 text-[12px]"
                >
                  <div className="flex items-center justify-between gap-2">
                    <span className="inline-flex items-center gap-1 font-semibold text-[var(--ok)]">
                      <CheckCircle2 className="h-3.5 w-3.5" />
                      {ov.signed_by}
                    </span>
                    <span className="tabular text-[var(--accent-bright)]">
                      {formatCny(ov.previous_cap_cny)} → {formatCny(ov.new_cap_cny)}
                    </span>
                  </div>
                  <p className="mt-1 text-[var(--text-secondary)]">{ov.reason}</p>
                  <div className="mt-1 flex items-center justify-between text-[10.5px] text-[var(--text-muted)]">
                    <span>凭证 {ov.signature_sha256.slice(0, 14)}…</span>
                    <span>{ov.signed_at.slice(0, 19).replace("T", " ")}</span>
                  </div>
                </div>
              ))}
            </div>
          )}
        </section>
      </div>
    </div>
  );
}
