"use client";

import { ArrowRight, Cpu, Film, FolderOpen, Layers, Plus, ShieldCheck, Sparkles, Video } from "lucide-react";
import { BLUEPRINT_META, STAGE_LABELS, formatBytes, formatCny } from "@/lib/labels";
import type {
  BlueprintType,
  ClientOrderItem,
  HealthResponse,
  JobQueueStatus,
  MediaFileItem,
  ProjectItem,
} from "@/lib/types";

interface OverviewViewProps {
  health: HealthResponse | null;
  projects: ProjectItem[];
  media: MediaFileItem[];
  orders: ClientOrderItem[];
  queueStatus: JobQueueStatus | null;
  onCreateProjectWithBlueprint: (bp: BlueprintType) => void;
  onOpenProject: (id: string) => void;
  onNavigate: (tab: "overview" | "projects" | "media" | "orders" | "jobs") => void;
}

const BLUEPRINT_ORDER: BlueprintType[] = ["product_ad", "talking_head", "short_drama", "viral_ab"];

export function OverviewView({
  health,
  projects,
  media,
  orders,
  queueStatus,
  onCreateProjectWithBlueprint,
  onOpenProject,
  onNavigate,
}: OverviewViewProps) {
  const totalQuote = orders.reduce((acc, o) => acc + o.financials.quote_cny, 0);
  const totalSpent = orders.reduce((acc, o) => acc + o.financials.spent_cny, 0);
  const totalProfit = totalQuote - totalSpent;
  const avgMargin = totalQuote > 0 ? ((totalProfit / totalQuote) * 100).toFixed(1) : "0.0";
  const totalMediaBytes = media.reduce((acc, m) => acc + m.size_bytes, 0);
  const unverifiedMediaCount = media.filter((m) => m.license_status === "unverified").length;

  const gpu = health?.toolchain.gpu;
  const activeJobs = (queueStatus?.counts_by_status.running || 0) + (queueStatus?.counts_by_status.queued || 0);

  return (
    <div className="space-y-8">
      {/* 顶部标题与唯一主操作 */}
      <div className="flex flex-wrap items-end justify-between gap-4 border-b border-[var(--border-subtle)] pb-5">
        <div>
          <h1 className="text-[26px] font-semibold tracking-[-0.02em] text-[var(--text-primary)]">
            制片驾驶舱
          </h1>
          <p className="mt-1 text-[14px] text-[var(--text-secondary)]">
            资产圣经先行、音轨定长与动态预演网关统一调度，实时掌控商业项目毛利与本地算力。
          </p>
        </div>
        <button
          type="button"
          onClick={() => onCreateProjectWithBlueprint("product_ad")}
          className="inline-flex items-center gap-2 rounded-lg bg-[var(--accent)] px-4 py-2.5 text-[14px] font-semibold text-[var(--accent-ink)] transition-colors hover:bg-[var(--accent-bright)]"
        >
          <Plus className="h-4 w-4" />
          新建商业产品广告项目
        </button>
      </div>

      {/* 核心运营与硬件实测条（无嵌套卡片笼子，清晰 1px 分隔） */}
      <section aria-label="核心运营指标" className="grid grid-cols-1 gap-px overflow-hidden rounded-xl border border-[var(--border-subtle)] bg-[var(--border-subtle)] sm:grid-cols-2 lg:grid-cols-4">
        <div className="bg-[var(--bg-surface)] p-5">
          <div className="flex items-center justify-between text-[13px] text-[var(--text-muted)]">
            <span>在制商业项目</span>
            <Film className="h-4 w-4 text-[var(--accent)]" />
          </div>
          <div className="tabular mt-2.5 text-[28px] font-semibold tracking-[-0.02em] text-[var(--text-primary)]">
            {projects.length}
          </div>
          <div className="mt-1 text-[13px] text-[var(--text-secondary)]">
            已锁定动态预演 {projects.filter((p) => p.animatic_locked).length} 项
          </div>
        </div>

        <div className="bg-[var(--bg-surface)] p-5">
          <div className="flex items-center justify-between text-[13px] text-[var(--text-muted)]">
            <span>订单报价与实时毛利</span>
            <ShieldCheck className="h-4 w-4 text-[var(--ok)]" />
          </div>
          <div className="tabular mt-2.5 text-[28px] font-semibold tracking-[-0.02em] text-[var(--text-primary)]">
            {formatCny(totalQuote)}
          </div>
          <div className="tabular mt-1 text-[13px] text-[var(--ok)]">
            实时毛利率 {avgMargin}%（实耗算力 {formatCny(totalSpent)}）
          </div>
        </div>

        <div className="bg-[var(--bg-surface)] p-5">
          <div className="flex items-center justify-between text-[13px] text-[var(--text-muted)]">
            <span>媒体素材与版权台账</span>
            <FolderOpen className="h-4 w-4 text-[var(--text-secondary)]" />
          </div>
          <div className="tabular mt-2.5 text-[28px] font-semibold tracking-[-0.02em] text-[var(--text-primary)]">
            {media.length} 项
          </div>
          <div className="tabular mt-1 text-[13px] text-[var(--text-secondary)]">
            总容量 {formatBytes(totalMediaBytes)} ·{" "}
            <span className={unverifiedMediaCount > 0 ? "text-[var(--warn)]" : "text-[var(--ok)]"}>
              未核验 {unverifiedMediaCount}
            </span>
          </div>
        </div>

        <div className="bg-[var(--bg-surface)] p-5">
          <div className="flex items-center justify-between text-[13px] text-[var(--text-muted)]">
            <span>本地 GPU 与异步队列</span>
            <Cpu className="h-4 w-4 text-[var(--accent)]" />
          </div>
          <div className="tabular mt-2.5 text-[20px] font-semibold leading-8 tracking-[-0.01em] text-[var(--text-primary)]">
            {gpu?.available ? gpu.name?.replace("NVIDIA GeForce ", "") : "CPU 队列运行"}
          </div>
          <div className="tabular mt-1 text-[13px] text-[var(--text-secondary)]">
            {gpu?.available && gpu.vram_free_mib && gpu.vram_total_mib
              ? `可用显存 ${(gpu.vram_free_mib / 1024).toFixed(1)} / ${(gpu.vram_total_mib / 1024).toFixed(0)} GB`
              : "显存单并发锁就绪"}{" "}
            · 活跃任务 {activeJobs}
          </div>
        </div>
      </section>

      {/* 四套专用 DAG 生产蓝图 */}
      <section className="space-y-4">
        <div className="flex items-center justify-between gap-4">
          <h2 className="text-[20px] font-semibold tracking-[-0.01em] text-[var(--text-primary)]">
            专用生产蓝图快速立项
          </h2>
          <span className="text-[13px] text-[var(--text-muted)]">
            按业务物理拓扑分流，拒绝四类视频共用僵化模板
          </span>
        </div>

        <div className="grid grid-cols-1 gap-3 md:grid-cols-2 xl:grid-cols-4">
          {BLUEPRINT_ORDER.map((bp) => {
            const meta = BLUEPRINT_META[bp];
            const isFeatured = Boolean(meta.featured);
            return (
              <button
                key={bp}
                type="button"
                onClick={() => onCreateProjectWithBlueprint(bp)}
                className={`group flex flex-col justify-between rounded-xl border p-5 text-left transition-colors ${
                  isFeatured
                    ? "border-[var(--accent-border)] bg-[linear-gradient(155deg,rgba(229,169,82,0.12),#161820_62%)] hover:border-[var(--accent)]"
                    : "border-[var(--border-subtle)] bg-[var(--bg-surface)] hover:border-[var(--border-strong)] hover:bg-[var(--bg-elevated)]"
                }`}
              >
                <div>
                  <div className="flex items-center justify-between gap-2">
                    <span className="text-[15px] font-semibold text-[var(--text-primary)]">
                      {meta.name}
                    </span>
                    {isFeatured ? (
                      <Sparkles className="h-4 w-4 shrink-0 text-[var(--accent)]" />
                    ) : (
                      <Layers className="h-4 w-4 shrink-0 text-[var(--text-muted)]" />
                    )}
                  </div>
                  <p className="mt-2.5 text-[13px] leading-relaxed text-[var(--text-secondary)]">
                    {meta.focus}
                  </p>
                </div>
                <div className="mt-4 flex items-center justify-between border-t border-[var(--border-subtle)] pt-3 text-[13px]">
                  <span className={isFeatured ? "font-medium text-[var(--accent-bright)]" : "text-[var(--text-muted)]"}>
                    {meta.costHint}
                  </span>
                  <ArrowRight className="h-4 w-4 text-[var(--text-muted)] transition-transform group-hover:translate-x-0.5 group-hover:text-[var(--text-primary)]" />
                </div>
              </button>
            );
          })}
        </div>
      </section>

      {/* 在制项目进度列表 */}
      <section className="space-y-4">
        <div className="flex items-center justify-between gap-4">
          <h2 className="text-[20px] font-semibold tracking-[-0.01em] text-[var(--text-primary)]">
            最近制片项目
          </h2>
          <button
            type="button"
            onClick={() => onNavigate("projects")}
            className="inline-flex items-center gap-1.5 text-[13px] font-medium text-[var(--accent-bright)] transition-colors hover:text-[var(--accent)]"
          >
            查看全部项目
            <ArrowRight className="h-3.5 w-3.5" />
          </button>
        </div>

        {projects.length === 0 ? (
          <div className="rounded-xl border border-dashed border-[var(--border-strong)] bg-[var(--bg-surface)] px-6 py-12 text-center">
            <Video className="mx-auto h-7 w-7 text-[var(--accent)]" />
            <p className="mt-3 text-[15px] font-medium text-[var(--text-primary)]">尚未建立制片项目</p>
            <p className="mt-1 text-[13px] text-[var(--text-muted)]">
              点击上方任一专用生产蓝图，立刻建立你的第一条商业产品广告或企业宣传片。
            </p>
          </div>
        ) : (
          <div className="overflow-x-auto rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)]">
            <table className="w-full min-w-[680px] border-collapse text-left">
              <thead>
                <tr className="border-b border-[var(--border-subtle)] text-[13px] font-medium text-[var(--text-muted)]">
                  <th className="px-5 py-3.5">项目名称</th>
                  <th className="px-4 py-3.5">专用蓝图</th>
                  <th className="px-4 py-3.5">状态机阶段</th>
                  <th className="px-4 py-3.5">预演锁</th>
                  <th className="px-4 py-3.5 text-right">预算红线</th>
                  <th className="px-5 py-3.5 text-right">操作</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-[var(--border-subtle)] text-[14px]">
                {projects.slice(0, 6).map((p) => (
                  <tr
                    key={p.id}
                    onClick={() => onOpenProject(p.id)}
                    className="cursor-pointer transition-colors hover:bg-[var(--bg-hover)]"
                  >
                    <td className="px-5 py-3.5 font-medium text-[var(--text-primary)]">
                      <div>{p.title}</div>
                      <div className="mt-0.5 text-[13px] font-normal text-[var(--text-muted)]">
                        {p.aspect_ratio} · {(p.target_duration_ms / 1000).toFixed(0)} 秒 · {p.goal}
                      </div>
                    </td>
                    <td className="px-4 py-3.5 text-[13px] text-[var(--text-secondary)]">
                      {BLUEPRINT_META[p.blueprint_type].name}
                    </td>
                    <td className="px-4 py-3.5">
                      <span className="inline-flex items-center rounded-md border border-[var(--border-strong)] bg-[var(--bg-elevated)] px-2.5 py-1 text-[13px] font-medium text-[var(--text-primary)]">
                        {STAGE_LABELS[p.stage]}
                      </span>
                    </td>
                    <td className="px-4 py-3.5 text-[13px]">
                      {p.animatic_locked ? (
                        <span className="text-[var(--ok)]">已锁预演</span>
                      ) : (
                        <span className="text-[var(--text-muted)]">未锁定</span>
                      )}
                    </td>
                    <td className="tabular px-4 py-3.5 text-right font-medium text-[var(--text-primary)]">
                      {formatCny(p.budget_cap_cny)}
                    </td>
                    <td className="px-5 py-3.5 text-right">
                      <span className="inline-flex items-center gap-1 text-[13px] font-medium text-[var(--accent-bright)]">
                        进入制片台
                        <ArrowRight className="h-3.5 w-3.5" />
                      </span>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>
    </div>
  );
}
