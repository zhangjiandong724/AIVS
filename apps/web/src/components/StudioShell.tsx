"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { Activity, Cpu, FolderOpen, Plus } from "lucide-react";
import { API_BASE, api } from "@/lib/api";
import { formatCny } from "@/lib/labels";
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
  ProvidersOverview,
} from "@/lib/types";
import { JobsMonitorView } from "./JobsMonitorView";
import { MediaCenterView } from "./MediaCenterView";
import { AddCostModal, NewBibleModal, NewOrderModal, NewProjectModal, RaiseBudgetModal } from "./Modals";
import { OrdersView } from "./OrdersView";
import { BibleHubView, ModelsSystemView } from "./PipelineSlotView";
import { ProjectWorkbenchView } from "./ProjectWorkbenchView";
import { ProjectsView } from "./ProjectsView";
import { QuickFileDrawer } from "./QuickFileDrawer";
import { BrandMark, type StepId } from "./StudioIcons3D";
import { StudioHomeView } from "./StudioHomeView";

type TopCategory = "home" | "projects" | "assets" | "business";

export function StudioShell() {
  // Layer 1 四大顶栏分类；当 activeProjectId 非空时进入 Layer 2（LOX 三栏项目制片台）
  const [topCategory, setTopCategory] = useState<TopCategory>("home");
  const [assetsSubTab, setAssetsSubTab] = useState<"media" | "bible">("media");
  const [businessSubTab, setBusinessSubTab] = useState<"orders" | "jobs" | "models">("orders");

  const [activeProjectId, setActiveProjectId] = useState<string | null>(null);
  const [activeProjectStep, setActiveProjectStep] = useState<StepId>("step1");

  const [health, setHealth] = useState<HealthResponse | null>(null);
  const [projects, setProjects] = useState<ProjectItem[]>([]);
  const [media, setMedia] = useState<MediaFileItem[]>([]);
  const [orders, setOrders] = useState<ClientOrderItem[]>([]);
  const [jobs, setJobs] = useState<JobItem[]>([]);
  const [queueStatus, setQueueStatus] = useState<JobQueueStatus | null>(null);
  const [providersOverview, setProvidersOverview] = useState<ProvidersOverview | null>(null);
  const [loading, setLoading] = useState(true);
  const [connError, setConnError] = useState<string | null>(null);
  const [sseConnected, setSseConnected] = useState(false);
  const [detailRefreshNonce, setDetailRefreshNonce] = useState(0);

  // 快捷文件抽屉与业务弹窗
  const [fileDrawerOpen, setFileDrawerOpen] = useState(false);
  const [newProjectBp, setNewProjectBp] = useState<BlueprintType | null>(null);
  const [newBibleProjectId, setNewBibleProjectId] = useState<string | null>(null);
  const [newOrderOpen, setNewOrderOpen] = useState(false);
  const [addCostTarget, setAddCostTarget] = useState<{ projectId: string; stage: ProjectStage } | null>(null);
  const [raiseBudgetProject, setRaiseBudgetProject] = useState<ProjectItem | null>(null);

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
      const [h, pList, mList, oList, jList, qStat, pOv] = await Promise.all([
        api.getHealth(),
        api.listProjects(),
        api.listMedia(),
        api.listOrders(),
        api.listJobs(),
        api.getQueueStatus(),
        api.listProviders().catch(() => null),
      ]);
      setHealth(h);
      setProjects(pList);
      setMedia(mList);
      setOrders(oList);
      setJobs(jList);
      setQueueStatus(qStat);
      if (pOv) setProvidersOverview(pOv);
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

  // 持久 SSE 实时推送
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
            error_message:
              evt.status === "failed" || evt.status === "cancelled" ? evt.message : copy[idx].error_message,
          };
          return copy;
        });

        if (evt.status === "succeeded" || evt.status === "failed" || evt.status === "cancelled") {
          void refreshAll();
        } else {
          api.getQueueStatus().then(setQueueStatus).catch(() => {});
        }
      } catch {
        // 忽略心跳注释
      }
    };

    for (const t of [
      "job.queued",
      "job.started",
      "job.progress",
      "job.retrying",
      "job.succeeded",
      "job.failed",
      "job.cancelled",
    ]) {
      es.addEventListener(t, handleSse as EventListener);
    }

    return () => {
      closed = true;
      es.close();
    };
  }, [refreshAll, refreshJobs]);

  const enterProjectWorkbench = (projectId: string, step: StepId = "step1") => {
    setActiveProjectId(projectId);
    setActiveProjectStep(step);
  };

  const leaveProjectWorkbench = (targetCategory: TopCategory = "home") => {
    setActiveProjectId(null);
    setTopCategory(targetCategory);
  };

  const activeProject = activeProjectId ? projects.find((p) => p.id === activeProjectId) || null : null;
  const activeJobsCount =
    (queueStatus?.counts_by_status.running || 0) + (queueStatus?.counts_by_status.queued || 0);
  const totalQuote = orders.reduce((s, o) => s + o.financials.quote_cny, 0);
  const totalSpent = orders.reduce((s, o) => s + o.financials.spent_cny, 0);
  const gpu = health?.toolchain.gpu;

  return (
    <div className="flex min-h-screen flex-col bg-[var(--bg-canvas)] text-[var(--text-primary)]">
      {/* Layer 2：LOX 级三栏专业项目制片台 */}
      {activeProject ? (
        <ProjectWorkbenchView
          project={activeProject}
          allProjects={projects}
          media={media}
          orders={orders}
          initialStep={activeProjectStep}
          detailRefreshNonce={detailRefreshNonce}
          onBackHome={() => leaveProjectWorkbench("home")}
          onSwitchProject={(pid) => setActiveProjectId(pid)}
          onOpenNewBibleModal={(pid) => setNewBibleProjectId(pid)}
          onOpenNewOrderModal={() => setNewOrderOpen(true)}
          onOpenAddCostModal={(projectId, stage) => setAddCostTarget({ projectId, stage })}
          onOpenRaiseBudgetModal={(proj) => setRaiseBudgetProject(proj)}
          onOpenFileDrawer={() => setFileDrawerOpen(true)}
          onNavigateMedia={() => {
            setActiveProjectId(null);
            setTopCategory("assets");
            setAssetsSubTab("media");
          }}
          onNavigateOrders={() => {
            setActiveProjectId(null);
            setTopCategory("business");
            setBusinessSubTab("orders");
          }}
          onNavigateJobs={() => {
            setActiveProjectId(null);
            setTopCategory("business");
            setBusinessSubTab("jobs");
          }}
          onRefreshAll={refreshAll}
          onNotify={notify}
        />
      ) : (
        /* Layer 1：无左侧栏的极致开阔顶栏工作台 */
        <>
          <header className="lox-topbar sticky top-0 z-30 h-[58px]">
            <div className="mx-auto flex h-full max-w-[1400px] items-center justify-between gap-2 px-3 sm:gap-4 sm:px-5 lg:px-10">
              {/* 左：LOX 级三柱电影徽标 */}
              <button
                type="button"
                onClick={() => setTopCategory("home")}
                className="flex shrink-0 items-center gap-2 text-left"
              >
                <BrandMark className="h-5 w-5" />
                <span className="text-[15px] font-bold tracking-[0.06em] text-[var(--text-primary)] sm:text-[16px]">
                  AIVS
                </span>
                <span className="hidden text-[14px] font-medium tracking-[0.12em] text-[var(--text-muted)] sm:inline">
                  STUDIO
                </span>
              </button>

              {/* 中：清晰四大顶层大类导航（大类下子目归于对应大类页内分段切换） */}
              <nav aria-label="顶层大类导航" className="flex min-w-0 items-center gap-0.5 sm:gap-2">
                {[
                  { id: "home" as TopCategory, label: "工作台", shortLabel: "工作台" },
                  { id: "projects" as TopCategory, label: "项目库", shortLabel: "项目" },
                  { id: "assets" as TopCategory, label: "资产与存储", shortLabel: "资产" },
                  { id: "business" as TopCategory, label: "商业与算力", shortLabel: "商业" },
                ].map((nav) => {
                  const active = topCategory === nav.id;
                  return (
                    <button
                      key={nav.id}
                      type="button"
                      aria-current={active ? "page" : undefined}
                      onClick={() => setTopCategory(nav.id)}
                      className={`relative whitespace-nowrap rounded-lg px-2 py-1.5 text-[12.5px] font-medium transition-colors sm:px-3 sm:text-[14px] ${
                        active
                          ? "text-[var(--text-primary)]"
                          : "text-[var(--text-muted)] hover:text-[var(--text-secondary)]"
                      }`}
                    >
                      <span className="sm:hidden">{nav.shortLabel}</span>
                      <span className="hidden sm:inline">{nav.label}</span>
                      {nav.id === "business" && activeJobsCount > 0 && (
                        <span className="tabular ml-1 inline-flex h-4 min-w-[16px] items-center justify-center rounded-full bg-[var(--accent)] px-1 text-[11px] font-bold text-[var(--accent-ink)]">
                          {activeJobsCount}
                        </span>
                      )}
                      {active && (
                        <span className="absolute inset-x-2 -bottom-[13px] h-[2px] rounded-full bg-[var(--accent)] sm:inset-x-3" />
                      )}
                    </button>
                  );
                })}
              </nav>

              {/* 右：快捷存/调文件 + 实心电影暖金主按钮 */}
              <div className="flex shrink-0 items-center gap-2">
                <button
                  type="button"
                  onClick={() => setFileDrawerOpen(true)}
                  className="hidden items-center gap-1.5 rounded-lg border border-[var(--border-strong)] bg-[var(--bg-surface)] px-3 py-1.5 text-[13px] font-medium text-[var(--text-secondary)] transition-colors hover:border-[var(--accent-border)] hover:text-[var(--text-primary)] md:inline-flex"
                >
                  <FolderOpen className="h-3.5 w-3.5 text-[var(--accent)]" />
                  存 / 调文件
                </button>
                <button
                  type="button"
                  onClick={() => setNewProjectBp("product_ad")}
                  className="inline-flex items-center gap-1 rounded-lg bg-[var(--accent)] px-2.5 py-1.5 text-[12.5px] font-semibold text-[var(--accent-ink)] transition-colors hover:bg-[var(--accent-bright)] sm:gap-1.5 sm:px-3.5 sm:text-[13px]"
                >
                  <Plus className="h-3.5 w-3.5 sm:h-4 sm:w-4" />
                  <span>新建</span>
                  <span className="hidden sm:inline">项目</span>
                </button>
              </div>
            </div>
          </header>

          <div className="flex-1">
            {connError ? (
              <div className="mx-auto max-w-[720px] px-6 py-16">
                <div className="rounded-2xl border border-[rgba(248,113,113,0.4)] bg-[var(--danger-surface)] p-6">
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
              </div>
            ) : loading ? (
              <div className="py-24 text-center text-[14px] text-[var(--text-muted)]">正在载入 AIVS 2.0 制片引擎...</div>
            ) : (
              <>
                {topCategory === "home" && (
                  <StudioHomeView
                    projects={projects}
                    onCreateProjectWithBlueprint={(bp) => setNewProjectBp(bp)}
                    onOpenProjectAtStep={(pid, step) => enterProjectWorkbench(pid, step)}
                    onOpenFileDrawer={() => setFileDrawerOpen(true)}
                    onViewAllProjects={() => setTopCategory("projects")}
                  />
                )}

                {topCategory === "projects" && (
                  <div className="mx-auto max-w-[1280px] px-5 py-8 lg:px-10">
                    <ProjectsView
                      projects={projects}
                      media={media}
                      selectedProjectId={null}
                      onSelectProject={(pid) => {
                        if (pid) enterProjectWorkbench(pid, "step1");
                      }}
                      onOpenNewProjectModal={(bp) => setNewProjectBp(bp || "product_ad")}
                      onOpenNewBibleModal={(pid) => setNewBibleProjectId(pid)}
                      onOpenAddCostModal={(projectId, stage) => setAddCostTarget({ projectId, stage })}
                      onOpenRaiseBudgetModal={(proj) => setRaiseBudgetProject(proj)}
                      onRefreshAll={refreshAll}
                      onNotify={notify}
                      onNavigateMedia={() => {
                        setTopCategory("assets");
                        setAssetsSubTab("media");
                      }}
                      onNavigateJobs={() => {
                        setTopCategory("business");
                        setBusinessSubTab("jobs");
                      }}
                      detailRefreshNonce={detailRefreshNonce}
                    />
                  </div>
                )}

                {topCategory === "assets" && (
                  <div className="mx-auto max-w-[1280px] space-y-6 px-5 py-8 lg:px-10">
                    {/* 资产与存储大类内子目分段栏 */}
                    <div className="inline-flex rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-1">
                      <button
                        type="button"
                        onClick={() => setAssetsSubTab("media")}
                        className={`rounded-md px-3.5 py-1.5 text-[13.5px] font-medium transition-colors ${
                          assetsSubTab === "media"
                            ? "bg-[var(--accent-surface)] text-[var(--accent-bright)]"
                            : "text-[var(--text-muted)] hover:text-[var(--text-primary)]"
                        }`}
                      >
                        本地素材库与 Range 206 播放（{media.length}）
                      </button>
                      <button
                        type="button"
                        onClick={() => setAssetsSubTab("bible")}
                        className={`rounded-md px-3.5 py-1.5 text-[13.5px] font-medium transition-colors ${
                          assetsSubTab === "bible"
                            ? "bg-[var(--accent-surface)] text-[var(--accent-bright)]"
                            : "text-[var(--text-muted)] hover:text-[var(--text-primary)]"
                        }`}
                      >
                        视觉与品牌圣经总库
                      </button>
                    </div>

                    {assetsSubTab === "media" ? (
                      <MediaCenterView
                        media={media}
                        onRefreshAll={refreshAll}
                        onNotify={notify}
                        onNavigateJobs={() => {
                          setTopCategory("business");
                          setBusinessSubTab("jobs");
                        }}
                      />
                    ) : (
                      <BibleHubView
                        projects={projects}
                        onOpenProject={(pid) => enterProjectWorkbench(pid, "step2")}
                      />
                    )}
                  </div>
                )}

                {topCategory === "business" && (
                  <div className="mx-auto max-w-[1280px] space-y-6 px-5 py-8 lg:px-10">
                    {/* 商业与算力大类内子目分段栏 */}
                    <div className="inline-flex flex-wrap rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-1">
                      {[
                        { id: "orders" as const, label: `商业订单与毛利（${orders.length}）` },
                        { id: "jobs" as const, label: `异步任务与 4080 队列（${jobs.length}）` },
                        { id: "models" as const, label: "模型路由与硬件体检" },
                      ].map((t) => (
                        <button
                          key={t.id}
                          type="button"
                          onClick={() => setBusinessSubTab(t.id)}
                          className={`rounded-md px-3.5 py-1.5 text-[13.5px] font-medium transition-colors ${
                            businessSubTab === t.id
                              ? "bg-[var(--accent-surface)] text-[var(--accent-bright)]"
                              : "text-[var(--text-muted)] hover:text-[var(--text-primary)]"
                          }`}
                        >
                          {t.label}
                        </button>
                      ))}
                    </div>

                    {businessSubTab === "orders" && (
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
                        onOpenProject={(pid) => enterProjectWorkbench(pid, "step1")}
                        onRefreshAll={refreshAll}
                        onNotify={notify}
                      />
                    )}
                    {businessSubTab === "jobs" && (
                      <JobsMonitorView
                        jobs={jobs}
                        queueStatus={queueStatus}
                        sseConnected={sseConnected}
                        onRefreshJobs={refreshJobs}
                        onNotify={notify}
                      />
                    )}
                    {businessSubTab === "models" && (
                      <ModelsSystemView
                        health={health}
                        projects={projects}
                        providersOverview={providersOverview}
                        onRefreshAll={refreshAll}
                        onNotify={notify}
                      />
                    )}
                  </div>
                )}
              </>
            )}
          </div>
        </>
      )}

      {/* LOX 同款全局极细 30px 底部状态条（不占主画面一像素，时刻掌握 4080 与预算） */}
      <footer className="sticky bottom-0 z-20 flex h-[30px] items-center justify-between gap-2 overflow-hidden border-t border-[var(--border-subtle)] bg-[#090a0c]/95 px-3 text-[11.5px] text-[var(--text-muted)] backdrop-blur-sm sm:px-4 sm:text-[12px]">
        <button
          type="button"
          onClick={() => {
            setActiveProjectId(null);
            setTopCategory("business");
            setBusinessSubTab("jobs");
          }}
          className="inline-flex min-w-0 items-center gap-1.5 transition-colors hover:text-[var(--text-primary)] sm:gap-2"
        >
          <span
            className={`h-1.5 w-1.5 shrink-0 rounded-full ${activeJobsCount > 0 ? "bg-[var(--accent)]" : "bg-[var(--ok)]"}`}
          />
          <Cpu className="h-3.5 w-3.5 shrink-0 text-[var(--accent)]" />
          <span className="tabular truncate">
            {gpu?.available && gpu.vram_free_mib && gpu.vram_total_mib
              ? `${gpu.name?.replace("NVIDIA GeForce ", "")} · ${(gpu.vram_free_mib / 1024).toFixed(1)}/${(gpu.vram_total_mib / 1024).toFixed(0)} GB`
              : "本地工作站"}
          </span>
          <span className="hidden whitespace-nowrap sm:inline">
            · {activeJobsCount > 0 ? `${activeJobsCount} 项后台任务运行中` : "队列空闲"}
          </span>
        </button>

        <div className="hidden items-center gap-2 whitespace-nowrap md:flex">
          <Activity className="h-3 w-3 text-[var(--ok)]" />
          <span>SQLite WAL · {health?.database.domain_table_count ?? 11} 表 · FFmpeg 9.1</span>
        </div>

        <button
          type="button"
          onClick={() => {
            setActiveProjectId(null);
            setTopCategory("business");
            setBusinessSubTab("orders");
          }}
          className="tabular inline-flex shrink-0 items-center gap-1.5 whitespace-nowrap transition-colors hover:text-[var(--text-primary)] sm:gap-2"
        >
          <span>报价 {formatCny(totalQuote)}</span>
          <span>·</span>
          <span className="text-[var(--text-secondary)]">实耗 {formatCny(totalSpent)}</span>
          <span className="hidden sm:inline">
            · 预占 {formatCny(providersOverview?.total_reserved_cny ?? 0)}
          </span>
        </button>
      </footer>

      {/* 全局快捷存/调文件抽屉 */}
      <QuickFileDrawer
        open={fileDrawerOpen}
        media={media}
        onClose={() => setFileDrawerOpen(false)}
        onRefreshAll={refreshAll}
        onOpenFullMediaCenter={() => {
          setActiveProjectId(null);
          setTopCategory("assets");
          setAssetsSubTab("media");
        }}
        onNotify={notify}
      />

      {/* 业务弹窗 */}
      {newProjectBp && (
        <NewProjectModal
          initialBlueprint={newProjectBp}
          onClose={() => setNewProjectBp(null)}
          onCreated={async (p) => {
            await refreshAll();
            enterProjectWorkbench(p.id, "step1");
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

      {/* 全局底部 Toast */}
      {toast && (
        <div
          role="status"
          aria-live="polite"
          className={`fixed bottom-10 right-5 z-50 max-w-md rounded-xl border px-4 py-3 text-[13px] font-medium shadow-2xl ${
            toast.tone === "error"
              ? "border-[rgba(248,113,113,0.5)] bg-[#2a1518] text-[#fecaca]"
              : toast.tone === "ok"
                ? "border-[rgba(52,211,153,0.45)] bg-[#10251e] text-[#a7f3d0]"
                : "border-[var(--accent-border)] bg-[#191814] text-[var(--accent-bright)]"
          }`}
        >
          {toast.msg}
        </div>
      )}
    </div>
  );
}
