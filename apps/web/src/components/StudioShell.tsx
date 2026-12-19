"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import {
  Activity,
  Briefcase,
  Cpu,
  Film,
  FolderOpen,
  LayoutGrid,
  Plus,
  RefreshCw,
} from "lucide-react";
import { API_BASE, api } from "@/lib/api";
import type {
  BlueprintType,
  ClientOrderItem,
  HealthResponse,
  JobItem,
  JobQueueStatus,
  JobSseEvent,
  MediaFileItem,
  ProjectItem,
  ProjectStage,
} from "@/lib/types";
import { JobsMonitorView } from "./JobsMonitorView";
import { MediaCenterView } from "./MediaCenterView";
import { AddCostModal, NewBibleModal, NewOrderModal, NewProjectModal, RaiseBudgetModal } from "./Modals";
import { OrdersView } from "./OrdersView";
import { OverviewView } from "./OverviewView";
import { ProjectsView } from "./ProjectsView";

type NavTab = "overview" | "projects" | "media" | "orders" | "jobs";

const NAV_ITEMS: Array<{ id: NavTab; label: string; icon: typeof LayoutGrid }> = [
  { id: "overview", label: "制片驾驶舱", icon: LayoutGrid },
  { id: "projects", label: "项目管理", icon: Film },
  { id: "media", label: "资产中心", icon: FolderOpen },
  { id: "orders", label: "商业订单", icon: Briefcase },
  { id: "jobs", label: "异步任务与 4080", icon: Activity },
];

export function StudioShell() {
  const [activeTab, setActiveTab] = useState<NavTab>("overview");
  const [selectedProjectId, setSelectedProjectId] = useState<string | null>(null);

  const [health, setHealth] = useState<HealthResponse | null>(null);
  const [projects, setProjects] = useState<ProjectItem[]>([]);
  const [media, setMedia] = useState<MediaFileItem[]>([]);
  const [orders, setOrders] = useState<ClientOrderItem[]>([]);
  const [jobs, setJobs] = useState<JobItem[]>([]);
  const [queueStatus, setQueueStatus] = useState<JobQueueStatus | null>(null);
  const [loading, setLoading] = useState(true);
  const [connError, setConnError] = useState<string | null>(null);
  const [sseConnected, setSseConnected] = useState(false);
  const [detailRefreshNonce, setDetailRefreshNonce] = useState(0);

  // 弹窗状态
  const [newProjectBp, setNewProjectBp] = useState<BlueprintType | null>(null);
  const [newBibleProjectId, setNewBibleProjectId] = useState<string | null>(null);
  const [newOrderOpen, setNewOrderOpen] = useState(false);
  const [addCostTarget, setAddCostTarget] = useState<{ projectId: string; stage: ProjectStage } | null>(null);
  const [raiseBudgetProject, setRaiseBudgetProject] = useState<ProjectItem | null>(null);

  // 通知 Toast
  const [toast, setToast] = useState<{ msg: string; tone: "info" | "ok" | "error" } | null>(null);
  const toastTimer = useRef<ReturnType<typeof setTimeout> | null>(null);

  const notify = useCallback((msg: string, tone: "info" | "ok" | "error" = "info") => {
    setToast({ msg, tone });
    if (toastTimer.current) clearTimeout(toastTimer.current);
    toastTimer.current = setTimeout(() => setToast(null), 4200);
  }, []);

  const refreshJobs = useCallback(async () => {
    const [jList, qStat] = await Promise.all([api.listJobs(), api.getQueueStatus()]);
    setJobs(jList);
    setQueueStatus(qStat);
  }, []);

  const refreshAll = useCallback(async () => {
    try {
      const [h, pList, mList, oList, jList, qStat] = await Promise.all([
        api.getHealth(),
        api.listProjects(),
        api.listMedia(),
        api.listOrders(),
        api.listJobs(),
        api.getQueueStatus(),
      ]);
      setHealth(h);
      setProjects(pList);
      setMedia(mList);
      setOrders(oList);
      setJobs(jList);
      setQueueStatus(qStat);
      setConnError(null);
      setDetailRefreshNonce((n) => n + 1);
    } catch (err) {
      setConnError(err instanceof Error ? err.message : "无法连接到本地 AIVS 后端引擎");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void refreshAll();
  }, [refreshAll]);

  // 实时 SSE 订阅：免刷新同步所有异步任务进度与队列状态
  useEffect(() => {
    let closed = false;
    const es = new EventSource(`${API_BASE}/api/v1/jobs/events`);
    es.onopen = () => {
      if (!closed) setSseConnected(true);
    };
    es.onerror = () => {
      if (!closed) setSseConnected(false);
    };

    const handleSse = (rawEvent: MessageEvent) => {
      try {
        const evt = JSON.parse(rawEvent.data) as JobSseEvent;
        setJobs((prev) => {
          const idx = prev.findIndex((j) => j.id === evt.job_id);
          if (idx === -1) {
            void refreshJobs();
            return prev;
          }
          const copy = [...prev];
          copy[idx] = {
            ...copy[idx],
            status: evt.status,
            progress_pct: evt.progress_pct,
            error_message: evt.status === "failed" || evt.status === "cancelled" ? evt.message : copy[idx].error_message,
          };
          return copy;
        });

        if (evt.status === "succeeded" || evt.status === "failed" || evt.status === "cancelled") {
          void refreshAll();
        } else {
          api.getQueueStatus().then(setQueueStatus).catch(() => {});
        }
      } catch {
        // 忽略心跳或非 JSON 注释
      }
    };

    const types = [
      "job.queued",
      "job.started",
      "job.progress",
      "job.retrying",
      "job.succeeded",
      "job.failed",
      "job.cancelled",
    ];
    for (const t of types) {
      es.addEventListener(t, handleSse as EventListener);
    }

    return () => {
      closed = true;
      es.close();
    };
  }, [refreshAll, refreshJobs]);

  const openProject = (id: string) => {
    setSelectedProjectId(id);
    setActiveTab("projects");
  };

  const activeJobsCount =
    (queueStatus?.counts_by_status.running || 0) + (queueStatus?.counts_by_status.queued || 0);
  const currentTabLabel = NAV_ITEMS.find((n) => n.id === activeTab)?.label || "制片驾驶舱";

  return (
    <div className="flex min-h-screen flex-col lg:flex-row">
      {/* 左侧影视工作室主导航轨 */}
      <aside className="flex shrink-0 flex-col border-b border-[var(--border-subtle)] bg-[var(--bg-rail)] lg:sticky lg:top-0 lg:h-screen lg:w-[232px] lg:border-b-0 lg:border-r">
        <div className="flex items-center justify-between border-b border-[var(--border-subtle)] px-5 py-4 lg:py-5">
          <button
            type="button"
            onClick={() => {
              setSelectedProjectId(null);
              setActiveTab("overview");
            }}
            className="flex items-center gap-3 text-left"
          >
            <span className="grid h-9 w-9 place-items-center rounded-lg border border-[var(--accent-border)] bg-[var(--accent-surface)] font-bold text-[15px] text-[var(--accent-bright)]">
              A2
            </span>
            <span>
              <span className="block text-[18px] font-bold leading-none tracking-[-0.02em] text-[var(--text-primary)]">
                AIVS Studio
              </span>
              <span className="mt-1 block text-[12px] text-[var(--text-muted)]">工业视频制片引擎</span>
            </span>
          </button>
        </div>

        <nav
          aria-label="主工作区导航"
          className="flex gap-1 overflow-x-auto px-3 py-2.5 lg:flex-1 lg:flex-col lg:overflow-visible lg:py-4"
        >
          {NAV_ITEMS.map((item) => {
            const Icon = item.icon;
            const active = activeTab === item.id;
            return (
              <button
                key={item.id}
                type="button"
                aria-current={active ? "page" : undefined}
                onClick={() => {
                  if (item.id !== "projects") setSelectedProjectId(null);
                  setActiveTab(item.id);
                }}
                className={`flex shrink-0 items-center justify-between gap-2.5 rounded-lg px-3 py-2.5 text-[14px] font-medium transition-colors ${
                  active
                    ? "bg-[var(--accent-surface)] text-[var(--accent-bright)]"
                    : "text-[var(--text-secondary)] hover:bg-[var(--bg-hover)] hover:text-[var(--text-primary)]"
                }`}
              >
                <span className="flex items-center gap-2.5">
                  <Icon className="h-4 w-4 shrink-0" />
                  <span>{item.label}</span>
                </span>
                {item.id === "jobs" && activeJobsCount > 0 && (
                  <span className="tabular rounded bg-[var(--accent)] px-1.5 py-0.5 text-[12px] font-semibold text-[var(--accent-ink)]">
                    {activeJobsCount}
                  </span>
                )}
              </button>
            );
          })}
        </nav>

        {/* 底部真实本机硬件与数据库基线监看 */}
        <div className="hidden border-t border-[var(--border-subtle)] p-4 lg:block">
          <div className="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-3 text-[13px]">
            <div className="flex items-center gap-2 font-medium text-[var(--text-primary)]">
              <Cpu className="h-4 w-4 text-[var(--accent)]" />
              <span className="truncate">
                {health?.toolchain.gpu.available
                  ? health.toolchain.gpu.name?.replace("NVIDIA GeForce ", "")
                  : "本地工作站"}
              </span>
            </div>
            <div className="tabular mt-2 space-y-1 text-[13px] text-[var(--text-muted)]">
              <div className="flex justify-between">
                <span>数据库</span>
                <span className="text-[var(--ok)]">
                  {health ? `WAL · ${health.database.domain_table_count} 表` : "连接中"}
                </span>
              </div>
              <div className="flex justify-between">
                <span>媒体引擎</span>
                <span className={health?.toolchain.ffmpeg_available ? "text-[var(--ok)]" : "text-[var(--warn)]"}>
                  {health?.toolchain.ffmpeg_available ? "FFmpeg 就绪" : "未就绪"}
                </span>
              </div>
            </div>
          </div>
        </div>
      </aside>

      {/* 右侧主工作视口 */}
      <div className="flex min-w-0 flex-1 flex-col">
        <header className="sticky top-0 z-30 flex h-14 items-center justify-between gap-4 border-b border-[var(--border-subtle)] bg-[rgba(12,13,17,0.92)] px-5 backdrop-blur-md lg:px-8">
          <div className="flex items-center gap-2 text-[14px] text-[var(--text-muted)]">
            <span>AIVS 2.0</span>
            <span>/</span>
            <strong className="font-medium text-[var(--text-primary)]">{currentTabLabel}</strong>
          </div>

          <div className="flex items-center gap-3">
            <button
              type="button"
              onClick={() => void refreshAll()}
              aria-label="刷新实时数据"
              className="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-2 text-[var(--text-secondary)] transition-colors hover:bg-[var(--bg-hover)] hover:text-[var(--text-primary)]"
            >
              <RefreshCw className="h-4 w-4" />
            </button>
            <button
              type="button"
              onClick={() => setNewProjectBp("product_ad")}
              className="inline-flex items-center gap-1.5 rounded-lg border border-[var(--border-strong)] bg-[var(--bg-surface)] px-3.5 py-1.5 text-[13px] font-medium text-[var(--text-primary)] transition-colors hover:border-[var(--accent-border)] hover:bg-[var(--bg-hover)]"
            >
              <Plus className="h-4 w-4 text-[var(--accent)]" />
              新建项目
            </button>
          </div>
        </header>

        <main className="mx-auto w-full max-w-[1440px] flex-1 px-5 py-6 lg:px-8 lg:py-8">
          {connError ? (
            <div className="rounded-xl border border-[rgba(248,113,113,0.4)] bg-[var(--danger-surface)] p-6">
              <h2 className="text-[18px] font-semibold text-[var(--danger)]">本地制片引擎连接失败</h2>
              <p className="mt-1.5 text-[14px] text-[#fecaca]">{connError}</p>
              <button
                type="button"
                onClick={() => void refreshAll()}
                className="mt-4 rounded-lg bg-[var(--accent)] px-4 py-2 text-[14px] font-semibold text-[var(--accent-ink)]"
              >
                重新连接
              </button>
            </div>
          ) : loading ? (
            <div className="py-16 text-center text-[14px] text-[var(--text-muted)]">正在载入 AIVS 2.0 制片引擎状态...</div>
          ) : (
            <>
              {activeTab === "overview" && (
                <OverviewView
                  health={health}
                  projects={projects}
                  media={media}
                  orders={orders}
                  queueStatus={queueStatus}
                  onCreateProjectWithBlueprint={(bp) => setNewProjectBp(bp)}
                  onOpenProject={openProject}
                  onNavigate={setActiveTab}
                />
              )}
              {activeTab === "projects" && (
                <ProjectsView
                  projects={projects}
                  media={media}
                  selectedProjectId={selectedProjectId}
                  onSelectProject={setSelectedProjectId}
                  onOpenNewProjectModal={(bp) => setNewProjectBp(bp || "product_ad")}
                  onOpenNewBibleModal={(pid) => setNewBibleProjectId(pid)}
                  onOpenAddCostModal={(projectId, stage) => setAddCostTarget({ projectId, stage })}
                  onOpenRaiseBudgetModal={(proj) => setRaiseBudgetProject(proj)}
                  onRefreshAll={refreshAll}
                  onNotify={notify}
                  onNavigateMedia={() => setActiveTab("media")}
                  onNavigateJobs={() => setActiveTab("jobs")}
                  detailRefreshNonce={detailRefreshNonce}
                />
              )}
              {activeTab === "media" && (
                <MediaCenterView
                  media={media}
                  onRefreshAll={refreshAll}
                  onNotify={notify}
                  onNavigateJobs={() => setActiveTab("jobs")}
                />
              )}
              {activeTab === "orders" && (
                <OrdersView
                  orders={orders}
                  projects={projects}
                  onOpenNewOrderModal={() => {
                    if (projects.length === 0) {
                      notify("请先创建至少一个制片项目再建商业订单", "error");
                      return;
                    }
                    setNewOrderOpen(true);
                  }}
                  onOpenProject={openProject}
                  onRefreshAll={refreshAll}
                  onNotify={notify}
                />
              )}
              {activeTab === "jobs" && (
                <JobsMonitorView
                  jobs={jobs}
                  queueStatus={queueStatus}
                  sseConnected={sseConnected}
                  onRefreshJobs={refreshJobs}
                  onNotify={notify}
                />
              )}
            </>
          )}
        </main>
      </div>

      {/* 各类业务弹窗 */}
      {newProjectBp && (
        <NewProjectModal
          initialBlueprint={newProjectBp}
          onClose={() => setNewProjectBp(null)}
          onCreated={async (p) => {
            await refreshAll();
            openProject(p.id);
          }}
          onNotify={notify}
        />
      )}
      {newBibleProjectId && (
        <NewBibleModal
          projectId={newBibleProjectId}
          media={media}
          onClose={() => setNewBibleProjectId(null)}
          onSaved={refreshAll}
          onNotify={notify}
        />
      )}
      {newOrderOpen && (
        <NewOrderModal
          projects={projects}
          onClose={() => setNewOrderOpen(false)}
          onSaved={refreshAll}
          onNotify={notify}
        />
      )}
      {addCostTarget && (
        <AddCostModal
          projectId={addCostTarget.projectId}
          stage={addCostTarget.stage}
          onClose={() => setAddCostTarget(null)}
          onSaved={refreshAll}
          onNotify={notify}
        />
      )}
      {raiseBudgetProject && (
        <RaiseBudgetModal
          project={raiseBudgetProject}
          onClose={() => setRaiseBudgetProject(null)}
          onSaved={refreshAll}
          onNotify={notify}
        />
      )}

      {/* 全局底部反馈 Toast */}
      {toast && (
        <div
          role="status"
          aria-live="polite"
          className={`fixed bottom-5 right-5 z-50 max-w-md rounded-lg border px-4 py-3 text-[13px] font-medium shadow-xl ${
            toast.tone === "error"
              ? "border-[rgba(248,113,113,0.5)] bg-[#2a1518] text-[#fecaca]"
              : toast.tone === "ok"
                ? "border-[rgba(52,211,153,0.45)] bg-[#112620] text-[#a7f3d0]"
                : "border-[var(--border-strong)] bg-[var(--bg-elevated)] text-[var(--text-primary)]"
          }`}
        >
          {toast.msg}
        </div>
      )}
    </div>
  );
}
