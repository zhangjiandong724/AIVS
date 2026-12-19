"use client";

import { Plus } from "lucide-react";
import { api } from "@/lib/api";
import { ORDER_STATUS_LABELS, formatCny } from "@/lib/labels";
import type { ClientOrderItem, OrderStatus, ProjectItem } from "@/lib/types";

interface OrdersViewProps {
  orders: ClientOrderItem[];
  projects: ProjectItem[];
  onOpenNewOrderModal: () => void;
  onOpenProject: (projectId: string) => void;
  onRefreshAll: () => Promise<void>;
  onNotify: (msg: string, tone?: "info" | "ok" | "error") => void;
}

export function OrdersView({
  orders,
  projects,
  onOpenNewOrderModal,
  onOpenProject,
  onRefreshAll,
  onNotify,
}: OrdersViewProps) {
  const projectMap = new Map(projects.map((p) => [p.id, p]));
  const totalQuote = orders.reduce((s, o) => s + o.financials.quote_cny, 0);
  const totalDeposit = orders.reduce((s, o) => s + o.financials.deposit_cny, 0);
  const totalProfit = orders.reduce((s, o) => s + o.financials.gross_profit_cny, 0);

  const handleStatusChange = async (orderId: string, nextStatus: OrderStatus) => {
    try {
      await api.updateOrder(orderId, { status: nextStatus });
      await onRefreshAll();
      onNotify(`订单状态已更新为「${ORDER_STATUS_LABELS[nextStatus]}」`, "ok");
    } catch (err) {
      onNotify(err instanceof Error ? err.message : "更新订单状态失败", "error");
    }
  };

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-end justify-between gap-4 border-b border-[var(--border-subtle)] pb-5">
        <div>
          <h1 className="text-[26px] font-semibold tracking-[-0.02em] text-[var(--text-primary)]">
            商业订单与实时毛利
          </h1>
          <p className="mt-1 text-[14px] text-[var(--text-secondary)]">
            新建商业接单自动锁定报价 25% 为算力硬红线，实时对账毛利与废片损耗。
          </p>
        </div>
        <button
          type="button"
          onClick={onOpenNewOrderModal}
          className="inline-flex items-center gap-2 rounded-lg bg-[var(--accent)] px-4 py-2.5 text-[14px] font-semibold text-[var(--accent-ink)] transition-colors hover:bg-[var(--accent-bright)]"
        >
          <Plus className="h-4 w-4" />
          新建商业订单
        </button>
      </div>

      <div className="grid grid-cols-1 gap-px overflow-hidden rounded-xl border border-[var(--border-subtle)] bg-[var(--border-subtle)] sm:grid-cols-3">
        <div className="bg-[var(--bg-surface)] p-5">
          <div className="text-[13px] text-[var(--text-muted)]">累计商业合同报价</div>
          <div className="tabular mt-2 text-[26px] font-semibold text-[var(--text-primary)]">
            {formatCny(totalQuote)}
          </div>
        </div>
        <div className="bg-[var(--bg-surface)] p-5">
          <div className="text-[13px] text-[var(--text-muted)]">已收商业定金</div>
          <div className="tabular mt-2 text-[26px] font-semibold text-[var(--accent-bright)]">
            {formatCny(totalDeposit)}
          </div>
        </div>
        <div className="bg-[var(--bg-surface)] p-5">
          <div className="text-[13px] text-[var(--text-muted)]">实时毛利总额（扣减实耗算力）</div>
          <div className="tabular mt-2 text-[26px] font-semibold text-[var(--ok)]">
            {formatCny(totalProfit)}
          </div>
        </div>
      </div>

      <div className="overflow-x-auto rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)]">
        <table className="w-full min-w-[780px] border-collapse text-left">
          <thead>
            <tr className="border-b border-[var(--border-subtle)] text-[13px] font-medium text-[var(--text-muted)]">
              <th className="px-5 py-3.5">客户与关联项目</th>
              <th className="px-4 py-3.5 text-right">合同报价</th>
              <th className="px-4 py-3.5 text-right">已收定金</th>
              <th className="px-4 py-3.5 text-right">实耗算力（废片）</th>
              <th className="px-4 py-3.5 text-right">实时毛利 / 毛利率</th>
              <th className="px-5 py-3.5 text-right">交付状态</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-[var(--border-subtle)] text-[14px]">
            {orders.length === 0 ? (
              <tr>
                <td colSpan={6} className="px-5 py-12 text-center text-[13px] text-[var(--text-muted)]">
                  暂无商业订单，点击右上角「新建商业订单」绑定客户报价与 25% 算力红线。
                </td>
              </tr>
            ) : (
              orders.map((o) => {
                const proj = projectMap.get(o.project_id);
                return (
                  <tr key={o.id} className="transition-colors hover:bg-[var(--bg-hover)]">
                    <td className="px-5 py-3.5">
                      <div className="font-semibold text-[var(--text-primary)]">{o.client_name}</div>
                      <button
                        type="button"
                        onClick={() => onOpenProject(o.project_id)}
                        className="mt-0.5 text-[13px] text-[var(--accent-bright)] hover:underline"
                      >
                        {proj?.title || o.project_id}
                      </button>
                    </td>
                    <td className="tabular px-4 py-3.5 text-right font-medium text-[var(--text-primary)]">
                      {formatCny(o.financials.quote_cny)}
                    </td>
                    <td className="tabular px-4 py-3.5 text-right text-[var(--text-secondary)]">
                      {formatCny(o.financials.deposit_cny)}
                    </td>
                    <td className="tabular px-4 py-3.5 text-right text-[var(--text-secondary)]">
                      {formatCny(o.financials.spent_cny)}
                      <span className="ml-1 text-[13px] text-[var(--text-muted)]">
                        (废 {formatCny(o.financials.wasted_take_cny)})
                      </span>
                    </td>
                    <td className="tabular px-4 py-3.5 text-right">
                      <span className="font-semibold text-[var(--ok)]">
                        {formatCny(o.financials.gross_profit_cny)}
                      </span>
                      <span className="ml-1.5 text-[13px] text-[var(--text-secondary)]">
                        {o.financials.gross_margin_pct.toFixed(1)}%
                      </span>
                    </td>
                    <td className="px-5 py-3.5 text-right">
                      <select
                        aria-label={`更新 ${o.client_name} 订单状态`}
                        value={o.status}
                        onChange={(e) => void handleStatusChange(o.id, e.target.value as OrderStatus)}
                        className="px-2.5 py-1.5 text-[13px]"
                      >
                        {(Object.keys(ORDER_STATUS_LABELS) as OrderStatus[]).map((st) => (
                          <option key={st} value={st}>
                            {ORDER_STATUS_LABELS[st]}
                          </option>
                        ))}
                      </select>
                    </td>
                  </tr>
                );
              })
            )}
          </tbody>
        </table>
      </div>
    </div>
  );
}
