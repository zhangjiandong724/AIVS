"use client";

import { useCallback, useEffect, useState } from "react";
import {
  BadgeCheck,
  ChevronDown,
  ChevronUp,
  FileSpreadsheet,
  Plus,
  RefreshCw,
  ShieldAlert,
  ShieldCheck,
  Sparkles,
  TrendingUp,
  Wallet,
} from "lucide-react";
import { ApiClientError, api } from "@/lib/api";
import { BLUEPRINT_META, ORDER_STATUS_LABELS, formatCny } from "@/lib/labels";
import type {
  AigcCompliancePolicyItem,
  ClientOrderItem,
  CommercialDashboardResponse,
  OrderStatus,
  ProjectCommercialMetricsItem,
  ProjectItem,
  ProjectReconciliationDetailResponse,
} from "@/lib/types";

interface OrdersViewProps {
  orders: ClientOrderItem[];
  projects: ProjectItem[];
  onOpenNewOrderModal: () => void;
  onOpenProject: (projectId: string) => void;
  onRefreshAll: () => Promise<void>;
  onNotify: (msg: string, tone?: "info" | "ok" | "error") => void;
}

const ADAPTER_LABELS: Record<string, string> = {
  video: "视频生成",
  image: "商业静帧",
  tts: "语音合成",
  llm: "策划分镜",
  bgm: "配乐音频",
};

export function OrdersView({
  orders,
  projects,
  onOpenNewOrderModal,
  onOpenProject,
  onRefreshAll,
  onNotify,
}: OrdersViewProps) {
  const [dashboard, setDashboard] = useState<CommercialDashboardResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [expandedProjectId, setExpandedProjectId] = useState<string | null>(null);
  const [reconcileMap, setReconcileMap] = useState<Record<string, ProjectReconciliationDetailResponse>>({});
  const [loadingDetailId, setLoadingDetailId] = useState<string | null>(null);
  const [savingAigcId, setSavingAigcId] = useState<string | null>(null);

  const loadDashboard = useCallback(async () => {
    setLoading(true);
    try {
      const data = await api.getCommercialDashboard();
      setDashboard(data);
    } catch (err) {
      onNotify(err instanceof ApiClientError ? err.message : "加载商业 OS 经营大盘失败", "error");
    } finally {
      setLoading(false);
    }
  }, [onNotify]);

  useEffect(() => {
    void loadDashboard();
  }, [loadDashboard, orders.length, projects.length]);

  const handleToggleExpand = async (projectId: string) => {
    if (expandedProjectId === projectId) {
      setExpandedProjectId(null);
      return;
    }
    setExpandedProjectId(projectId);
    setLoadingDetailId(projectId);
    try {
      const detail = await api.getProjectReconcile(projectId);
      setReconcileMap((prev) => ({ ...prev, [projectId]: detail }));
    } catch (err) {
      onNotify(err instanceof ApiClientError ? err.message : "加载逐笔 cost_ledger 对账明细失败", "error");
    } finally {
      setLoadingDetailId(null);
    }
  };

  const handleStatusChange = async (orderId: string, nextStatus: OrderStatus) => {
    try {
      await api.updateOrder(orderId, { status: nextStatus });
      await onRefreshAll();
      await loadDashboard();
      onNotify(`订单状态已更新为「${ORDER_STATUS_LABELS[nextStatus]}」`, "ok");
    } catch (err) {
      onNotify(err instanceof Error ? err.message : "更新订单状态失败", "error");
    }
  };

  const handleToggleAigcField = async (
    row: ProjectCommercialMetricsItem,
    patch: Partial<Pick<AigcCompliancePolicyItem, "explicit_badge_enabled" | "end_card_disclosure_enabled" | "implicit_metadata_enabled" | "badge_text">>
  ) => {
    setSavingAigcId(row.project_id);
    try {
      const next = await api.updateAigcPolicy(row.project_id, {
        explicit_badge_enabled: patch.explicit_badge_enabled ?? row.aigc_policy.explicit_badge_enabled,
        badge_text: patch.badge_text ?? row.aigc_policy.badge_text,
        end_card_disclosure_enabled:
          patch.end_card_disclosure_enabled ?? row.aigc_policy.end_card_disclosure_enabled,
        implicit_metadata_enabled:
          patch.implicit_metadata_enabled ?? row.aigc_policy.implicit_metadata_enabled,
        provider_label: row.aigc_policy.provider_label,
      });
      setDashboard((prev) =>
        prev
          ? {
              ...prev,
              projects: prev.projects.map((p) =>
                p.project_id === row.project_id ? { ...p, aigc_policy: next } : p
              ),
            }
          : prev
      );
      setReconcileMap((prev) => {
        const cur = prev[row.project_id];
        if (!cur) return prev;
        return {
          ...prev,
          [row.project_id]: {
            ...cur,
            metrics: { ...cur.metrics, aigc_policy: next },
          },
        };
      });
      onNotify(`已更新「${row.project_title}」AIGC 合规标识策略`, "ok");
    } catch (err) {
      onNotify(err instanceof ApiClientError ? err.message : "保存 AIGC 合规配置失败", "error");
    } finally {
      setSavingAigcId(null);
    }
  };

  const adapterEntries = Object.entries(dashboard?.cost_by_adapter || {}).sort((a, b) => b[1] - a[1]);
  const totalAdapterCost = adapterEntries.reduce((s, [, v]) => s + v, 0);

  return (
    <div className="space-y-6">
      {/* 顶部大盘标题与水银 CTA */}
      <div className="flex flex-wrap items-end justify-between gap-4 border-b border-[var(--border-subtle)] pb-5">
        <div>
          <div className="mb-1.5 flex flex-wrap items-center gap-2">
            <span className="inline-flex items-center gap-1.5 rounded-full border border-emerald-500/35 bg-emerald-500/10 px-2.5 py-0.5 text-[11.5px] font-medium text-emerald-300">
              <BadgeCheck className="h-3.5 w-3.5" />
              {dashboard
                ? `cost_ledger 逐笔核对误差 ¥${dashboard.global_reconciliation_diff_cny.toFixed(2)} · ${
                    dashboard.global_reconciled_zero_error ? "ZERO ERROR PASS" : "待核查"
                  }`
                : "正在核对 cost_ledger 账本..."}
            </span>
            <span className="inline-flex items-center gap-1 rounded-full border border-[var(--accent-border)] bg-[var(--accent-surface)] px-2.5 py-0.5 text-[11.5px] text-[var(--accent-bright)]">
              <Sparkles className="h-3 w-3" />
              AIVS 2.0 单人商业制片 OS · 经营与合规总控
            </span>
          </div>
          <h1 className="text-[26px] font-semibold tracking-[-0.02em] text-[var(--text-primary)]">
            商业订单、实时毛利与合规门禁大盘
          </h1>
          <p className="mt-1 text-[13.5px] text-[var(--text-secondary)]">
            Decimal 精确逐笔对账合同报价、真实 API 算力、废片损耗率与净毛利，统筹物理级版权水印门禁与 AIGC 显式/隐式内容标识。
          </p>
        </div>

        <div className="flex items-center gap-2.5">
          <button
            type="button"
            onClick={() => void loadDashboard()}
            className="inline-flex items-center gap-1.5 rounded-xl border border-[var(--border-strong)] bg-[#121317] px-3.5 py-2 text-[13px] text-[var(--text-secondary)] transition-colors hover:border-[var(--accent-border)] hover:text-[var(--text-primary)]"
          >
            <RefreshCw className={`h-3.5 w-3.5 ${loading ? "animate-spin text-[var(--accent)]" : ""}`} />
            重新对账
          </button>
          <button
            type="button"
            onClick={onOpenNewOrderModal}
            className="btn-mercury inline-flex items-center gap-2 rounded-xl px-4 py-2 text-[13.5px] font-semibold"
          >
            <Plus className="h-4 w-4" />
            新建商业订单
          </button>
        </div>
      </div>

      {/* 5 张核心经营与合规 KPI 卡片 */}
      <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 xl:grid-cols-5">
        <div className="rounded-2xl border border-[var(--border-subtle)] bg-[#101116] p-4">
          <div className="flex items-center justify-between text-[12px] text-[var(--text-muted)]">
            <span>累计商业合同报价</span>
            <Wallet className="h-3.5 w-3.5 text-[var(--accent)]" />
          </div>
          <div className="tabular mt-2 text-[24px] font-semibold text-[var(--text-primary)]">
            {formatCny(dashboard?.total_quote_cny ?? 0)}
          </div>
          <div className="tabular mt-1.5 flex items-center justify-between text-[11.5px] text-[var(--text-secondary)]">
            <span>已收定金 {formatCny(dashboard?.total_deposit_cny ?? 0)}</span>
            <span className="text-[var(--accent-bright)]">
              尾款 {formatCny(dashboard?.total_balance_due_cny ?? 0)}
            </span>
          </div>
          {(dashboard?.total_change_order_cny ?? 0) > 0 && (
            <div className="tabular mt-1 text-[11px] text-amber-300">
              含超次改稿变更单 +{formatCny(dashboard?.total_change_order_cny ?? 0)}
            </div>
          )}
        </div>

        <div className="rounded-2xl border border-[var(--border-subtle)] bg-[#101116] p-4">
          <div className="flex items-center justify-between text-[12px] text-[var(--text-muted)]">
            <span>真实 API 累计算力</span>
            <FileSpreadsheet className="h-3.5 w-3.5 text-emerald-400" />
          </div>
          <div className="tabular mt-2 text-[24px] font-semibold text-[var(--text-primary)]">
            {formatCny(dashboard?.total_spent_cny ?? 0)}
          </div>
          <div className="tabular mt-1.5 text-[11.5px] text-emerald-300">
            账本校验和 {formatCny(dashboard?.total_ledger_sum_cny ?? 0)} · 误差 ¥
            {(dashboard?.global_reconciliation_diff_cny ?? 0).toFixed(2)}
          </div>
        </div>

        <div className="rounded-2xl border border-[var(--border-subtle)] bg-[#101116] p-4">
          <div className="flex items-center justify-between text-[12px] text-[var(--text-muted)]">
            <span>废片损耗 / 全局废片率</span>
            <span className="rounded bg-white/5 px-1.5 py-0.5 text-[10.5px] text-[var(--text-secondary)]">
              ShotTake
            </span>
          </div>
          <div className="tabular mt-2 text-[24px] font-semibold text-amber-300">
            {formatCny(dashboard?.total_wasted_take_cny ?? 0)}
          </div>
          <div className="tabular mt-1.5 flex items-center justify-between text-[11.5px] text-[var(--text-secondary)]">
            <span>废片率 {(dashboard?.global_wasted_take_rate_pct ?? 0).toFixed(1)}%</span>
            <span className="text-[var(--text-muted)]">25% 预算硬熔断护航</span>
          </div>
        </div>

        <div className="rounded-2xl border border-emerald-500/25 bg-[#0e1513] p-4">
          <div className="flex items-center justify-between text-[12px] text-emerald-200/80">
            <span>实时净毛利 / 综合毛利率</span>
            <TrendingUp className="h-3.5 w-3.5 text-emerald-400" />
          </div>
          <div className="tabular mt-2 text-[24px] font-semibold text-emerald-300">
            {formatCny(dashboard?.total_gross_profit_cny ?? 0)}
          </div>
          <div className="mt-2 h-1.5 overflow-hidden rounded-full bg-black/60">
            <div
              className="h-full rounded-full bg-gradient-to-r from-emerald-600 via-emerald-400 to-emerald-300"
              style={{
                width: `${Math.max(0, Math.min(100, dashboard?.global_gross_margin_pct ?? 0))}%`,
              }}
            />
          </div>
          <div className="tabular mt-1 text-[11.5px] text-emerald-300/90">
            综合毛利率 {(dashboard?.global_gross_margin_pct ?? 0).toFixed(2)}%
          </div>
        </div>

        <div className="rounded-2xl border border-[var(--border-subtle)] bg-[#101116] p-4">
          <div className="flex items-center justify-between text-[12px] text-[var(--text-muted)]">
            <span>版权门禁 & AIGC 合规</span>
            <ShieldCheck className="h-3.5 w-3.5 text-[var(--accent)]" />
          </div>
          <div className="tabular mt-2 flex items-baseline gap-2">
            <span className="text-[24px] font-semibold text-emerald-300">
              {dashboard?.clean_copyright_projects ?? 0}
            </span>
            <span className="text-[12px] text-[var(--text-muted)]">
              可直出无水印 / {dashboard?.watermarked_projects ?? 0} 拦停水印
            </span>
          </div>
          <div className="tabular mt-1.5 text-[11.5px] text-[var(--accent-bright)]">
            AIGC 显/隐式合规已启：{dashboard?.aigc_enabled_projects ?? 0} / {dashboard?.total_projects ?? 0} 项目
          </div>
        </div>
      </div>

      {/* 算力成本按模态分布条 */}
      {adapterEntries.length > 0 && (
        <div className="rounded-2xl border border-[var(--border-subtle)] bg-[#0f1015] p-4">
          <div className="flex flex-wrap items-center justify-between gap-2 text-[12.5px]">
            <span className="font-semibold text-[var(--text-primary)]">
              全工作区 API 算力成本结构（源自 cost_ledger 真实流水）
            </span>
            <span className="tabular text-[12px] text-[var(--text-muted)]">
              合计 {formatCny(totalAdapterCost)}
            </span>
          </div>
          <div className="mt-3 grid grid-cols-2 gap-2.5 sm:grid-cols-5">
            {adapterEntries.map(([adapter, amt]) => {
              const pct = totalAdapterCost > 0 ? (amt / totalAdapterCost) * 100 : 0;
              return (
                <div
                  key={adapter}
                  className="rounded-xl border border-[var(--border-subtle)] bg-[#0b0c0f] p-2.5"
                >
                  <div className="flex items-center justify-between text-[11.5px] text-[var(--text-secondary)]">
                    <span>{ADAPTER_LABELS[adapter] || adapter}</span>
                    <span className="tabular text-[var(--text-muted)]">{pct.toFixed(1)}%</span>
                  </div>
                  <div className="tabular mt-1 text-[15px] font-semibold text-[var(--text-primary)]">
                    {formatCny(amt)}
                  </div>
                  <div className="mt-1.5 h-1 overflow-hidden rounded-full bg-zinc-800">
                    <div
                      className="h-full rounded-full bg-gradient-to-r from-emerald-600 to-emerald-400"
                      style={{ width: `${Math.max(4, Math.min(100, pct))}%` }}
                    />
                  </div>
                </div>
              );
            })}
          </div>
        </div>
      )}

      {/* 项目级精细对账、版权门禁与 AIGC 合规总表 */}
      <div className="overflow-hidden rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-surface)]">
        <div className="flex flex-wrap items-center justify-between gap-2 border-b border-[var(--border-subtle)] bg-[#0e0f14] px-5 py-3.5">
          <div className="text-[14px] font-semibold text-[var(--text-primary)]">
            项目经营核算、cost_ledger 零误差审计 & AIGC 合规策略总表
          </div>
          <div className="text-[12px] text-[var(--text-muted)]">
            点击任意项目行右侧「对账与合规」展开逐笔流水与 AIGC 显/隐式开关
          </div>
        </div>

        <div className="overflow-x-auto">
          <table className="w-full min-w-[980px] border-collapse text-left">
            <thead>
              <tr className="border-b border-[var(--border-subtle)] text-[12px] font-medium text-[var(--text-muted)]">
                <th className="px-5 py-3">客户与制片项目</th>
                <th className="px-3 py-3 text-right">合同报价 / 定金</th>
                <th className="px-3 py-3 text-right">真实算力 (流水)</th>
                <th className="px-3 py-3 text-right">废片损耗 / 废片率</th>
                <th className="px-3 py-3 text-right">实时毛利 / 毛利率</th>
                <th className="px-3 py-3 text-center">版权与 AIGC 合规</th>
                <th className="px-5 py-3 text-right">订单态 / 穿透审计</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-[var(--border-subtle)] text-[13.5px]">
              {!dashboard || dashboard.projects.length === 0 ? (
                <tr>
                  <td colSpan={7} className="px-5 py-12 text-center text-[13px] text-[var(--text-muted)]">
                    暂无制片项目，点击右上角「新建商业订单」启动首单商业制作。
                  </td>
                </tr>
              ) : (
                dashboard.projects.map((row) => {
                  const isExpanded = expandedProjectId === row.project_id;
                  const detail = reconcileMap[row.project_id];
                  return (
                    <FragmentRow
                      key={row.project_id}
                      row={row}
                      isExpanded={isExpanded}
                      loadingDetail={loadingDetailId === row.project_id}
                      savingAigc={savingAigcId === row.project_id}
                      detail={detail}
                      onOpenProject={onOpenProject}
                      onToggleExpand={handleToggleExpand}
                      onStatusChange={handleStatusChange}
                      onToggleAigc={handleToggleAigcField}
                    />
                  );
                })
              )}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
}

interface FragmentRowProps {
  row: ProjectCommercialMetricsItem;
  isExpanded: boolean;
  loadingDetail: boolean;
  savingAigc: boolean;
  detail?: ProjectReconciliationDetailResponse;
  onOpenProject: (projectId: string) => void;
  onToggleExpand: (projectId: string) => Promise<void>;
  onStatusChange: (orderId: string, nextStatus: OrderStatus) => Promise<void>;
  onToggleAigc: (
    row: ProjectCommercialMetricsItem,
    patch: Partial<Pick<AigcCompliancePolicyItem, "explicit_badge_enabled" | "end_card_disclosure_enabled" | "implicit_metadata_enabled" | "badge_text">>
  ) => Promise<void>;
}

function FragmentRow({
  row,
  isExpanded,
  loadingDetail,
  savingAigc,
  detail,
  onOpenProject,
  onToggleExpand,
  onStatusChange,
  onToggleAigc,
}: FragmentRowProps) {
  return (
    <>
      <tr className="transition-colors hover:bg-[var(--bg-hover)]">
        <td className="px-5 py-3.5">
          <div className="flex items-center gap-2">
            <span className="font-semibold text-[var(--text-primary)]">
              {row.client_name || "内部样片 / 未绑定客户单"}
            </span>
            <span className="rounded border border-[var(--border-subtle)] bg-[#0b0c0e] px-1.5 py-0.5 text-[10.5px] text-[var(--text-muted)]">
              {BLUEPRINT_META[row.blueprint_type]?.name || row.blueprint_type}
            </span>
          </div>
          <button
            type="button"
            onClick={() => onOpenProject(row.project_id)}
            className="mt-0.5 text-[12.5px] text-[var(--accent-bright)] hover:underline"
          >
            {row.project_title}
          </button>
        </td>

        <td className="tabular px-3 py-3.5 text-right">
          <div className="font-medium text-[var(--text-primary)]">
            {row.quote_cny > 0 ? formatCny(row.quote_cny) : "—"}
          </div>
          {row.quote_cny > 0 && (
            <div className="text-[11.5px] text-[var(--text-muted)]">
              定金 {formatCny(row.deposit_cny)}
            </div>
          )}
        </td>

        <td className="tabular px-3 py-3.5 text-right">
          <div className="font-medium text-[var(--text-primary)]">{formatCny(row.spent_cny)}</div>
          <div className="text-[11px] text-emerald-300">
            {row.ledger_entry_count} 笔 · 误差 ¥{row.reconciliation_diff_cny.toFixed(2)}
          </div>
        </td>

        <td className="tabular px-3 py-3.5 text-right">
          <div className="text-[var(--text-secondary)]">{formatCny(row.wasted_take_cny)}</div>
          <div className="text-[11.5px] text-[var(--text-muted)]">
            废片率 {row.wasted_take_rate_pct.toFixed(1)}% ({row.wasted_takes_count}/{row.total_takes_count})
          </div>
        </td>

        <td className="tabular px-3 py-3.5 text-right">
          {row.quote_cny > 0 ? (
            <>
              <div className="font-semibold text-emerald-300">{formatCny(row.gross_profit_cny)}</div>
              <div className="text-[11.5px] text-[var(--text-secondary)]">
                毛利率 {row.gross_margin_pct.toFixed(1)}%
              </div>
            </>
          ) : (
            <span className="text-[12px] text-[var(--text-muted)]">无商业报价</span>
          )}
        </td>

        <td className="px-3 py-3.5 text-center">
          <div className="flex flex-col items-center gap-1">
            {row.watermark_enforced ? (
              <span className="inline-flex items-center gap-1 rounded-full border border-red-500/40 bg-red-500/15 px-2 py-0.5 text-[11px] font-medium text-red-300">
                <ShieldAlert className="h-3 w-3" />
                未核验拦停 ({row.blocked_license_count})
              </span>
            ) : (
              <span className="inline-flex items-center gap-1 rounded-full border border-emerald-500/35 bg-emerald-500/10 px-2 py-0.5 text-[11px] font-medium text-emerald-300">
                <ShieldCheck className="h-3 w-3" />
                版权已核验
              </span>
            )}
            <span className="text-[10.5px] text-[var(--text-muted)]">
              AIGC: {row.aigc_policy.explicit_badge_enabled ? "显标开" : "显标关"} ·{" "}
              {row.aigc_policy.implicit_metadata_enabled ? "隐式元数据开" : "隐式关"}
            </span>
          </div>
        </td>

        <td className="px-5 py-3.5 text-right">
          <div className="flex items-center justify-end gap-2">
            {row.order_id && row.order_status && (
              <select
                aria-label={`更新 ${row.client_name || row.project_title} 订单状态`}
                value={row.order_status}
                onChange={(e) => void onStatusChange(row.order_id!, e.target.value as OrderStatus)}
                className="px-2 py-1 text-[12px]"
              >
                {(Object.keys(ORDER_STATUS_LABELS) as OrderStatus[]).map((st) => (
                  <option key={st} value={st}>
                    {ORDER_STATUS_LABELS[st]}
                  </option>
                ))}
              </select>
            )}
            <button
              type="button"
              onClick={() => void onToggleExpand(row.project_id)}
              className={`inline-flex items-center gap-1 rounded-lg border px-2.5 py-1.5 text-[12px] font-medium transition-colors ${
                isExpanded
                  ? "border-[var(--accent-border)] bg-[var(--accent-surface)] text-[var(--accent-bright)]"
                  : "border-[var(--border-strong)] bg-[#121318] text-[var(--text-secondary)] hover:text-[var(--text-primary)]"
              }`}
            >
              对账与合规
              {isExpanded ? <ChevronUp className="h-3.5 w-3.5" /> : <ChevronDown className="h-3.5 w-3.5" />}
            </button>
          </div>
        </td>
      </tr>

      {isExpanded && (
        <tr className="bg-[#0b0c10]">
          <td colSpan={7} className="px-5 py-4">
            <div className="grid grid-cols-1 gap-4 lg:grid-cols-12">
              {/* 左侧：AIGC 显式角标 & 隐式元数据合规配置 */}
              <div className="rounded-xl border border-[var(--border-subtle)] bg-[#111319] p-4 lg:col-span-5">
                <div className="flex items-center justify-between">
                  <div className="text-[13px] font-semibold text-[var(--text-primary)]">
                    AIGC 内容标识合规策略（国家网信办显式 + 隐式双标）
                  </div>
                  {savingAigc && (
                    <span className="text-[11px] text-[var(--accent-bright)]">保存中...</span>
                  )}
                </div>
                <p className="mt-1 text-[11.5px] text-[var(--text-muted)]">
                  开启后在多比例商用母版渲染时自动烧录安全区显式角标，并将 CN-AIGC-2025-LABEL 写入 MP4 容器 format_tags。
                </p>

                <div className="mt-3 space-y-2.5 text-[12.5px]">
                  <label className="flex cursor-pointer items-center justify-between rounded-lg border border-[var(--border-subtle)] bg-[#0b0c0f] px-3 py-2">
                    <span className="text-[var(--text-secondary)]">
                      1. 画面右上安全区显式角标（{row.aigc_policy.badge_text}）
                    </span>
                    <input
                      type="checkbox"
                      disabled={savingAigc}
                      checked={row.aigc_policy.explicit_badge_enabled}
                      onChange={(e) =>
                        void onToggleAigc(row, { explicit_badge_enabled: e.target.checked })
                      }
                      className="h-4 w-4 accent-[#10B981]"
                    />
                  </label>

                  <label className="flex cursor-pointer items-center justify-between rounded-lg border border-[var(--border-subtle)] bg-[#0b0c0f] px-3 py-2">
                    <span className="text-[var(--text-secondary)]">
                      2. 品牌尾版 Packshot 片尾 AIGC 声明条
                    </span>
                    <input
                      type="checkbox"
                      disabled={savingAigc}
                      checked={row.aigc_policy.end_card_disclosure_enabled}
                      onChange={(e) =>
                        void onToggleAigc(row, { end_card_disclosure_enabled: e.target.checked })
                      }
                      className="h-4 w-4 accent-[#10B981]"
                    />
                  </label>

                  <label className="flex cursor-pointer items-center justify-between rounded-lg border border-[var(--border-subtle)] bg-[#0b0c0f] px-3 py-2">
                    <span className="text-[var(--text-secondary)]">
                      3. MP4 容器隐式元数据（FFprobe format_tags 可查）
                    </span>
                    <input
                      type="checkbox"
                      disabled={savingAigc}
                      checked={row.aigc_policy.implicit_metadata_enabled}
                      onChange={(e) =>
                        void onToggleAigc(row, { implicit_metadata_enabled: e.target.checked })
                      }
                      className="h-4 w-4 accent-[#10B981]"
                    />
                  </label>
                </div>
              </div>

              {/* 右侧：cost_ledger 逐笔零误差对账审计明细 */}
              <div className="rounded-xl border border-[var(--border-subtle)] bg-[#111319] p-4 lg:col-span-7">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="text-[13px] font-semibold text-[var(--text-primary)]">
                    cost_ledger 逐笔算力流水对账审计（共 {row.ledger_entry_count} 笔）
                  </div>
                  <span className="tabular rounded-full border border-emerald-500/35 bg-emerald-500/10 px-2.5 py-0.5 text-[11px] font-semibold text-emerald-300">
                    账本实耗 ¥{row.spent_cny.toFixed(4)} = 逐笔校验 ¥{row.ledger_sum_cny.toFixed(4)} · 误差 ¥
                    {row.reconciliation_diff_cny.toFixed(4)}
                  </span>
                </div>

                {loadingDetail && !detail ? (
                  <div className="py-6 text-center text-[12px] text-[var(--text-muted)]">
                    正在从 SQLite WAL 读取逐笔 cost_ledger 流水...
                  </div>
                ) : detail && detail.ledger_items.length > 0 ? (
                  <div className="mt-3 max-h-[210px] overflow-y-auto rounded-lg border border-[var(--border-subtle)] bg-[#0a0b0e]">
                    <table className="w-full border-collapse text-left text-[11.5px]">
                      <thead>
                        <tr className="border-b border-[var(--border-subtle)] text-[var(--text-muted)]">
                          <th className="px-3 py-2">工序 / 模态</th>
                          <th className="px-3 py-2">渠道与模型</th>
                          <th className="px-3 py-2 text-right">用量</th>
                          <th className="px-3 py-2 text-right">入账金额 (CNY)</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-[var(--border-subtle)]">
                        {detail.ledger_items.map((item) => (
                          <tr key={item.id}>
                            <td className="px-3 py-1.5 text-[var(--text-secondary)]">
                              <span className="font-medium text-[var(--text-primary)]">
                                {ADAPTER_LABELS[item.adapter_type] || item.adapter_type}
                              </span>
                              <span className="ml-1.5 text-[10.5px] text-[var(--text-muted)]">
                                {item.stage}
                              </span>
                            </td>
                            <td className="px-3 py-1.5 text-[var(--text-secondary)]">
                              {item.provider} / {item.model_name}
                            </td>
                            <td className="tabular px-3 py-1.5 text-right text-[var(--text-muted)]">
                              {item.usage_units} {item.unit_name}
                            </td>
                            <td className="tabular px-3 py-1.5 text-right font-semibold text-emerald-300">
                              ¥{item.amount_cny.toFixed(4)}
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                ) : (
                  <div className="mt-3 rounded-lg border border-dashed border-[var(--border-subtle)] py-5 text-center text-[12px] text-[var(--text-muted)]">
                    该项目当前累计云端 API 算力消耗为 ¥0.0000（纯本地 RTX 4080 零成本执行）。
                  </div>
                )}
              </div>
            </div>
          </td>
        </tr>
      )}
    </>
  );
}
