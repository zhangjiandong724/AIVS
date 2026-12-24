"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import {
  Activity,
  Box,
  Briefcase,
  Clapperboard,
  Cpu,
  FolderKanban,
  FolderOpen,
  HardDrive,
  Home,
  KeyRound,
  Plus,
  Sparkles,
  Wand2,
} from "lucide-react";
import { API_BASE, api } from "@/lib/api";
import { formatCny } from "@/lib/labels";
import type {
  ApiKeyVaultOverview,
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
  SkillRecipeItem,
} from "@/lib/types";
import { ApiKeyVaultDrawer } from "./ApiKeyVaultDrawer";
import { Director3DView } from "./Director3DView";
import { JobsMonitorView } from "./JobsMonitorView";
import { MediaCenterView } from "./MediaCenterView";
import { AddCostModal, NewBibleModal, NewOrderModal, NewProjectModal, RaiseBudgetModal } from "./Modals";
import { ModalityStudioView } from "./ModalityStudioView";
import { OrdersView } from "./OrdersView";
import { BibleHubView, ModelsSystemView } from "./PipelineSlotView";
import { ProjectWorkbenchView } from "./ProjectWorkbenchView";
import { ProjectsView } from "./ProjectsView";
import { QuickFileDrawer } from "./QuickFileDrawer";
import { SkillHubView } from "./SkillHubView";
import { StudioHomeView, type ModalityTab } from "./StudioHomeView";
import { BrandMark, type StepId } from "./StudioIcons3D";

type RailNavId =
  | "home"
  | "projects"
  | "studio"
  | "director3d"
  | "models"
  | "skills"
  | "assets"
  | "business";

const RAIL_ITEMS: Array<{
  id: RailNavId;
  label: string;
  shortLabel: string;
  icon: typeof Home;
  badge?: string;
}> = [
  { id: "home", label: "首页", shortLabel: "首页", icon: Home },
  { id: "projects", label: "项目库", shortLabel: "项目", icon: FolderKanban },
  { id: "studio", label: "工坊", shortLabel: "工坊", icon: Clapperboard },
  { id: "director3d", label: "导演台", shortLabel: "3D", icon: Box, badge: "NEW" },
  { id: "models", label: "大模型", shortLabel: "模型", icon: Cpu },
  { id: "skills", label: "Skill", shortLabel: "Skill", icon: Sparkles },
  { id: "assets", label: "资产库", shortLabel: "资产", icon: HardDrive },
  { id: "business", label: "商业", shortLabel: "商业", icon: Briefcase },
];

export function StudioShell() {
  const [navId, setNavId] = useState<RailNavId>("home");
  const [studioTab, setStudioTab] = useState<ModalityTab>("video");
  const [studioPresetModel, setStudioPresetModel] = useState<string | undefined>(undefined);
  const [assetsSubTab, setAssetsSubTab] = useState<"media" | "bible">("media");
  const [businessSubTab, setBusinessSubTab] = useState<"orders" | "jobs">("orders");

  // 当 activeProjectId 非空时进入 Layer 2（LOX 三栏项目制片台）
  const [activeProjectId, setActiveProjectId] = useState<string | null>(null);
  const [activeProjectStep, setActiveProjectStep] = useState<StepId>("step1");
  const [urlHydrated, setUrlHydrated] = useState(false);

  // AIVS 2.1 URL 状态持久化：F5 刷新后自动留在当前项目与步骤，不再被踢回首页
  useEffect(() => {
    if (typeof window === "undefined") return;
    const params = new URLSearchParams(window.location.search);
    const p = params.get("project");
    const st = params.get("step") as StepId | null;
    const nav = params.get("nav") as RailNavId | null;
    if (p) {
      setActiveProjectId(p);
      if (st && ["step1", "step2", "step3", "step4", "step5", "step6"].includes(st)) {
        setActiveProjectStep(st);
      }
    } else if (nav && RAIL_ITEMS.some((r) => r.id === nav)) {
      setNavId(nav);
    }
    setUrlHydrated(true);
  }, []);

  useEffect(() => {
    if (!urlHydrated || typeof window === "undefined") return;
    const url = new URL(window.location.href);
    if (activeProjectId) {
      url.searchParams.set("project", activeProjectId);
      url.searchParams.set("step", activeProjectStep);
      url.searchParams.delete("nav");
    } else {
      url.searchParams.delete("project");
      url.searchParams.delete("step");
      if (navId !== "home") {
        url.searchParams.set("nav", navId);
      } else {
        url.searchParams.delete("nav");
      }
    }
    window.history.replaceState({}, "", `${url.pathname}${url.search}${url.hash}`);
  }, [urlHydrated, activeProjectId, activeProjectStep, navId]);

  const [health, setHealth] = useState<HealthResponse | null>(null);
  const [projects, setProjects] = useState<ProjectItem[]>([]);
  const [media, setMedia] = useState<MediaFileItem[]>([]);
  const [orders, setOrders] = useState<ClientOrderItem[]>([]);
  const [jobs, setJobs] = useState<JobItem[]>([]);
  const [queueStatus, setQueueStatus] = useState<JobQueueStatus | null>(null);
  const [providersOverview, setProvidersOverview] = useState<ProvidersOverview | null>(null);
  const [vaultOverview, setVaultOverview] = useState<ApiKeyVaultOverview | null>(null);
  const [skills, setSkills] = useState<SkillRecipeItem[]>([]);
  const [mountedSkillIds, setMountedSkillIds] = useState<string[]>([
    "skill-commercial-lighting",
    "skill-ad-law-zero-tolerance",
  ]);

  const [loading, setLoading] = useState(true);
  const [connError, setConnError] = useState<string | null>(null);
  const [sseConnected, setSseConnected] = useState(false);
  const [detailRefreshNonce, setDetailRefreshNonce] = useState(0);

  // 快捷文件抽屉、API 密钥抽屉与业务弹窗
  const [fileDrawerOpen, setFileDrawerOpen] = useState(false);
  const [keyVaultDrawerOpen, setKeyVaultDrawerOpen] = useState(false);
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

  const toggleMountSkill = useCallback(
    (skillId: string) => {
      setMountedSkillIds((prev) => {
        const exists = prev.includes(skillId);
        const next = exists ? prev.filter((id) => id !== skillId) : [...prev, skillId];
        notify(exists ? "已卸载该 Skill 配方" : "已挂载 Skill 至全局工坊与制片台", "ok");
        return next;
      });
    },
    [notify]
  );

  const refreshJobs = useCallback(async () => {
    const [jList, qStat] = await Promise.all([api.listJobs(), api.getQueueStatus()]);
    setJobs(jList);
    setQueueStatus(qStat);
  }, []);

  const refreshSkills = useCallback(async () => {
    const res = await api.listSkills().catch(() => null);
    if (res) setSkills(res.items);
  }, []);

  const refreshAll = useCallback(async () => {
    try {
      const [h, pList, mList, oList, jList, qStat, pOv, skRes, vOv] = await Promise.all([
        api.getHealth(),
        api.listProjects(),
        api.listMedia(),
        api.listOrders(),
        api.listJobs(),
        api.getQueueStatus(),
        api.listProviders().catch(() => null),
        api.listSkills().catch(() => null),
        api.getApiKeyVault().catch(() => null),
      ]);
      setHealth(h);
      setProjects(pList);
      setMedia(mList);
      setOrders(oList);
      setJobs(jList);
      setQueueStatus(qStat);
      if (pOv) setProvidersOverview(pOv);
      if (skRes) setSkills(skRes.items);
      if (vOv) setVaultOverview(vOv);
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

  const openModalityStudio = (tab: ModalityTab, presetModel?: string) => {
    setActiveProjectId(null);
    setStudioTab(tab);
    setStudioPresetModel(presetModel);
    setNavId("studio");
  };

  const activeProject = activeProjectId ? projects.find((p) => p.id === activeProjectId) || null : null;
  const activeJobsCount =
    (queueStatus?.counts_by_status.running || 0) + (queueStatus?.counts_by_status.queued || 0);
  const totalQuote = orders.reduce((s, o) => s + o.financials.quote_cny, 0);
  const totalSpent = orders.reduce((s, o) => s + o.financials.spent_cny, 0);
  const gpu = health?.toolchain.gpu;
  const liveCloudSlots = vaultOverview?.live_cloud_slot_count ?? 0;
  const savedVaultCount = vaultOverview?.total_profiles ?? 0;

  return (
    <div className="flex min-h-screen flex-col bg-[var(--bg-canvas)] text-[var(--text-primary)]">
      {/* Layer 2：LOX 级三栏专业项目制片台 */}
      {activeProject ? (
        <ProjectWorkbenchView
          project={activeProject}
          allProjects={projects}
          media={media}
          orders={orders}
          skills={skills}
          mountedSkillIds={mountedSkillIds}
          initialStep={activeProjectStep}
          detailRefreshNonce={detailRefreshNonce}
          onBackHome={() => {
            setActiveProjectId(null);
            setNavId("home");
          }}
          onSwitchProject={(pid) => setActiveProjectId(pid)}
          onOpenNewBibleModal={(pid) => setNewBibleProjectId(pid)}
          onOpenNewOrderModal={() => setNewOrderOpen(true)}
          onOpenAddCostModal={(projectId, stage) => setAddCostTarget({ projectId, stage })}
          onOpenRaiseBudgetModal={(proj) => setRaiseBudgetProject(proj)}
          onOpenFileDrawer={() => setFileDrawerOpen(true)}
          onOpenKeyVaultDrawer={() => setKeyVaultDrawerOpen(true)}
          liveCloudSlotCount={liveCloudSlots}
          onOpenDirector3D={() => {
            setActiveProjectId(null);
            setNavId("director3d");
          }}
          onOpenSkillHub={() => {
            setActiveProjectId(null);
            setNavId("skills");
          }}
          onNavigateMedia={() => {
            setActiveProjectId(null);
            setNavId("assets");
            setAssetsSubTab("media");
          }}
          onNavigateOrders={() => {
            setActiveProjectId(null);
            setNavId("business");
            setBusinessSubTab("orders");
          }}
          onNavigateJobs={() => {
            setActiveProjectId(null);
            setNavId("business");
            setBusinessSubTab("jobs");
          }}
          onStepChange={setActiveProjectStep}
          onRefreshAll={refreshAll}
          onNotify={notify}
        />
      ) : (
        /* Layer 1：72px 超窄暗黑左侧图标轨 + 50px 轻薄顶栏 + 电影厂级沉浸主舞台 */
        <div className="flex flex-1">
          {/* 左侧 72px 超窄暗黑图标轨（桌面常驻，释放 >94% 水平视觉空间） */}
          <aside
            aria-label="主功能图标轨"
            className="cinema-left-rail sticky top-0 z-40 hidden h-[calc(100vh-30px)] w-[72px] shrink-0 flex-col items-center justify-between py-3 md:flex"
          >
            <div className="flex w-full flex-col items-center gap-1.5">
              {/* 顶部暖金三柱品牌徽标 */}
              <button
                type="button"
                onClick={() => setNavId("home")}
                title="AIVS 2.0 电影制片工作台"
                className="mb-2 grid h-10 w-10 place-items-center rounded-xl border border-[var(--accent-border)]/50 bg-[var(--accent-surface)] shadow-[0_0_24px_rgba(242,201,76,0.18)] transition-transform hover:scale-105"
              >
                <BrandMark className="h-5 w-5" />
              </button>

              {RAIL_ITEMS.map((item) => {
                const Icon = item.icon;
                const active = navId === item.id;
                return (
                  <button
                    key={item.id}
                    type="button"
                    aria-current={active ? "page" : undefined}
                    onClick={() => setNavId(item.id)}
                    className={`group relative flex w-[58px] flex-col items-center justify-center gap-1 rounded-xl py-2 transition-all ${
                      active
                        ? "bg-[var(--accent-surface)] text-[var(--accent-bright)]"
                        : "text-[var(--text-muted)] hover:bg-white/[0.05] hover:text-[var(--text-primary)]"
                    }`}
                  >
                    {active && (
                      <span className="absolute -left-[7px] top-2.5 bottom-2.5 w-[2.5px] rounded-r-full bg-[var(--accent)]" />
                    )}
                    <Icon className={`h-[18px] w-[18px] ${active ? "text-[var(--accent)]" : ""}`} />
                    <span className="text-[10.5px] font-medium leading-none">{item.label}</span>

                    {item.badge && (
                      <span className="badge-mercury absolute right-0.5 top-0.5 rounded px-1 py-[1px] text-[8.5px] font-extrabold leading-none">
                        {item.badge}
                      </span>
                    )}
                    {item.id === "skills" && mountedSkillIds.length > 0 && (
                      <span className="badge-mercury tabular absolute right-1 top-1 grid h-3.5 min-w-[14px] place-items-center rounded-full px-1 text-[9px] font-bold">
                        {mountedSkillIds.length}
                      </span>
                    )}
                    {item.id === "business" && activeJobsCount > 0 && (
                      <span className="tabular absolute right-1 top-1 grid h-3.5 min-w-[14px] place-items-center rounded-full bg-[var(--ok)] px-1 text-[9px] font-bold text-[#052016]">
                        {activeJobsCount}
                      </span>
                    )}
                  </button>
                );
              })}
            </div>

            {/* 轨底：API 密钥仓 & 快捷文件抽屉入口 */}
            <div className="flex w-full flex-col items-center gap-1.5">
              <button
                type="button"
                onClick={() => setKeyVaultDrawerOpen(true)}
                title="展开 API 密钥列表与多厂商一键切换"
                className={`relative flex w-[58px] flex-col items-center gap-1 rounded-xl border py-2 transition-colors ${
                  keyVaultDrawerOpen || liveCloudSlots > 0
                    ? "border-emerald-500/45 bg-emerald-500/[0.08] text-emerald-300"
                    : "border-[var(--border-subtle)] bg-[var(--bg-surface)] text-[var(--text-muted)] hover:border-[var(--accent-border)] hover:text-[var(--accent-bright)]"
                }`}
              >
                <KeyRound
                  className={`h-4 w-4 ${liveCloudSlots > 0 ? "text-emerald-400" : "text-[var(--accent)]"}`}
                />
                <span className="text-[10px]">API 密钥</span>
                {liveCloudSlots > 0 ? (
                  <span className="tabular absolute right-1 top-1 grid h-3.5 min-w-[14px] place-items-center rounded-full bg-emerald-400 px-1 text-[8.5px] font-bold text-[#052016]">
                    {liveCloudSlots}
                  </span>
                ) : savedVaultCount > 0 ? (
                  <span className="tabular absolute right-1 top-1 grid h-3.5 min-w-[14px] place-items-center rounded-full bg-white/15 px-1 text-[8.5px] font-semibold text-[var(--text-primary)]">
                    {savedVaultCount}
                  </span>
                ) : null}
              </button>

              <button
                type="button"
                onClick={() => setFileDrawerOpen(true)}
                title="快捷存 / 调本地文件"
                className="flex w-[58px] flex-col items-center gap-1 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] py-2 text-[var(--text-muted)] transition-colors hover:border-[var(--accent-border)] hover:text-[var(--accent-bright)]"
              >
                <FolderOpen className="h-4 w-4 text-[var(--accent)]" />
                <span className="text-[10px]">文件</span>
              </button>
            </div>
          </aside>

          {/* 右侧主内容区（含轻薄 50px 顶栏） */}
          <div className="flex min-w-0 flex-1 flex-col">
            <header className="lox-topbar sticky top-0 z-30 flex h-[50px] items-center justify-between gap-2 px-4 lg:px-6">
              <div className="flex min-w-0 items-center gap-3">
                <button
                  type="button"
                  onClick={() => setNavId("home")}
                  className="flex shrink-0 items-center gap-2 text-left"
                >
                  <BrandMark className="h-4 w-4 md:hidden" />
                  <span className="text-[14.5px] font-bold tracking-[0.08em] text-[var(--text-primary)]">
                    AIVS
                  </span>
                  <span className="hidden text-[12px] font-medium tracking-[0.16em] text-[var(--text-muted)] sm:inline">
                    STUDIO 4.0
                  </span>
                </button>

                {/* 快捷直达胶囊（类似参考站顶栏热门推荐微入口） */}
                <div className="hidden items-center gap-1 border-l border-white/10 pl-3 lg:flex">
                  <button
                    type="button"
                    data-testid="topbar-drama-v4-btn"
                    onClick={() => {
                      const dramaProj = projects.find((p) => p.blueprint_type === "short_drama") || projects[0];
                      if (dramaProj) {
                        enterProjectWorkbench(dramaProj.id, "step1");
                      } else {
                        setNewProjectBp("short_drama");
                      }
                    }}
                    className="inline-flex items-center gap-1 rounded-full border border-[var(--accent-border)] bg-[var(--accent-surface)] px-2.5 py-1 text-[12px] font-medium text-[var(--accent-bright)] transition-colors hover:bg-[var(--accent-surface)]/80"
                  >
                    <Sparkles className="h-3 w-3 text-[var(--accent)]" />
                    4.0 真短剧工坊
                  </button>
                  <button
                    type="button"
                    data-testid="topbar-hybrid-v3-btn"
                    onClick={() => {
                      if (projects.length > 0) {
                        enterProjectWorkbench(projects[0].id, "step3");
                      } else {
                        setNewProjectBp("product_ad");
                      }
                    }}
                    className="inline-flex items-center gap-1 rounded-full border border-emerald-500/35 bg-emerald-500/12 px-2.5 py-1 text-[12px] font-medium text-emerald-300 transition-colors hover:bg-emerald-500/20"
                  >
                    <Sparkles className="h-3 w-3 text-emerald-400" />
                    3.0 创意混剪
                  </button>
                  <button
                    type="button"
                    onClick={() => openModalityStudio("video")}
                    className={`inline-flex items-center gap-1 rounded-full px-2.5 py-1 text-[12px] transition-colors ${
                      navId === "studio"
                        ? "bg-white/12 text-[var(--text-primary)]"
                        : "text-[var(--text-muted)] hover:text-[var(--text-primary)]"
                    }`}
                  >
                    <Wand2 className="h-3 w-3 text-[var(--accent)]" />
                    单模态悬浮工坊
                  </button>
                  <button
                    type="button"
                    onClick={() => setNavId("director3d")}
                    className={`inline-flex items-center gap-1 rounded-full px-2.5 py-1 text-[12px] transition-colors ${
                      navId === "director3d"
                        ? "bg-[var(--accent-surface)] text-[var(--accent-bright)]"
                        : "text-[var(--text-muted)] hover:text-[var(--text-primary)]"
                    }`}
                  >
                    <Box className="h-3 w-3 text-[var(--accent)]" />
                    3D 白模导演台
                  </button>
                  <button
                    type="button"
                    onClick={() => setNavId("models")}
                    className={`inline-flex items-center gap-1 rounded-full px-2.5 py-1 text-[12px] transition-colors ${
                      navId === "models"
                        ? "bg-white/12 text-[var(--text-primary)]"
                        : "text-[var(--text-muted)] hover:text-[var(--text-primary)]"
                    }`}
                  >
                    聚合模型路由
                  </button>
                </div>

                {/* 移动端紧凑横向菜单 */}
                <div className="flex items-center gap-1 overflow-x-auto md:hidden">
                  {RAIL_ITEMS.slice(0, 5).map((it) => (
                    <button
                      key={it.id}
                      type="button"
                      onClick={() => setNavId(it.id)}
                      className={`whitespace-nowrap rounded-md px-2 py-1 text-[11.5px] ${
                        navId === it.id
                          ? "bg-[var(--accent-surface)] font-semibold text-[var(--accent-bright)]"
                          : "text-[var(--text-muted)]"
                      }`}
                    >
                      {it.shortLabel}
                    </button>
                  ))}
                </div>
              </div>

              <div className="flex shrink-0 items-center gap-2">
                <button
                  type="button"
                  data-testid="topbar-api-key-btn"
                  onClick={() => setKeyVaultDrawerOpen(true)}
                  className={`inline-flex shrink-0 items-center gap-1.5 whitespace-nowrap rounded-full border px-3 py-1 text-[12.5px] font-medium transition-all ${
                    liveCloudSlots > 0
                      ? "border-emerald-500/45 bg-emerald-500/12 text-emerald-300 hover:bg-emerald-500/20"
                      : "border-[var(--border-strong)] bg-[var(--bg-surface)] text-[var(--text-secondary)] hover:border-[var(--accent-border)] hover:text-[var(--text-primary)]"
                  }`}
                >
                  <span
                    className={`h-1.5 w-1.5 rounded-full ${
                      liveCloudSlots > 0 ? "bg-emerald-400" : "bg-[var(--accent)]"
                    }`}
                  />
                  <KeyRound className="h-3.5 w-3.5 text-[var(--accent)]" />
                  <span>API 密钥</span>
                  <span className="hidden rounded bg-white/[0.06] px-1.5 py-0.2 text-[10.5px] text-[var(--text-muted)] sm:inline">
                    {liveCloudSlots > 0
                      ? `云端 ${liveCloudSlots}/6`
                      : savedVaultCount > 0
                        ? `${savedVaultCount} 组已存`
                        : "本地免费"}
                  </span>
                </button>
                <button
                  type="button"
                  onClick={() => setFileDrawerOpen(true)}
                  className="hidden items-center gap-1.5 rounded-full border border-[var(--border-strong)] bg-[var(--bg-surface)] px-3 py-1 text-[12.5px] font-medium text-[var(--text-secondary)] transition-colors hover:border-[var(--accent-border)] hover:text-[var(--text-primary)] sm:inline-flex"
                >
                  <FolderOpen className="h-3.5 w-3.5 text-[var(--accent)]" />
                  存 / 调文件
                </button>
                <button
                  type="button"
                  onClick={() => setNewProjectBp("product_ad")}
                  className="btn-mercury inline-flex items-center gap-1 rounded-full px-3.5 py-1 text-[12.5px] font-semibold"
                >
                  <Plus className="h-3.5 w-3.5" />
                  新建项目
                </button>
              </div>
            </header>

            <main className="flex-1">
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
                <div className="py-24 text-center text-[14px] text-[var(--text-muted)]">
                  正在载入 AIVS 2.0 商业制片操作系统...
                </div>
              ) : (
                <>
                  {navId === "home" && (
                    <StudioHomeView
                      projects={projects}
                      providersOverview={providersOverview}
                      skills={skills}
                      mountedSkillIds={mountedSkillIds}
                      onToggleMountSkill={toggleMountSkill}
                      onCreateProjectWithBlueprint={(bp) => setNewProjectBp(bp)}
                      onOpenProjectAtStep={(pid, step) => enterProjectWorkbench(pid, step)}
                      onOpenFileDrawer={() => setFileDrawerOpen(true)}
                      onViewAllProjects={() => setNavId("projects")}
                      onOpenModalityStudio={openModalityStudio}
                      onOpenDirector3D={() => setNavId("director3d")}
                      onOpenModelsHub={() => setNavId("models")}
                      onOpenSkillHub={() => setNavId("skills")}
                    />
                  )}

                  {navId === "studio" && (
                    <ModalityStudioView
                      initialTab={studioTab}
                      initialModel={studioPresetModel}
                      projects={projects}
                      providersOverview={providersOverview}
                      skills={skills}
                      mountedSkillIds={mountedSkillIds}
                      onToggleMountSkill={toggleMountSkill}
                      onOpenFileDrawer={() => setFileDrawerOpen(true)}
                      onOpenDirector3D={() => setNavId("director3d")}
                      onOpenModelsHub={() => setNavId("models")}
                      onOpenSkillHub={() => setNavId("skills")}
                      onRefreshAll={refreshAll}
                      onNotify={notify}
                    />
                  )}

                  {navId === "director3d" && (
                    <Director3DView
                      onSendToVideoStudio={(directorPrompt) => {
                        notify(`已携带 3D 白模锁镜指令进入视频工坊：${directorPrompt.slice(0, 32)}...`, "ok");
                        openModalityStudio("video", "seedance-2.5");
                      }}
                      onNotify={notify}
                    />
                  )}

                  {navId === "models" && (
                    <div className="mx-auto max-w-[1320px] px-5 py-8 lg:px-10">
                      <ModelsSystemView
                        health={health}
                        projects={projects}
                        providersOverview={providersOverview}
                        onRefreshAll={refreshAll}
                        onNotify={notify}
                      />
                    </div>
                  )}

                  {navId === "skills" && (
                    <SkillHubView
                      skills={skills}
                      mountedSkillIds={mountedSkillIds}
                      onToggleMountSkill={toggleMountSkill}
                      onRefreshSkills={refreshSkills}
                      onNotify={notify}
                    />
                  )}

                  {navId === "projects" && (
                    <div className="mx-auto max-w-[1320px] px-5 py-8 lg:px-10">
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
                          setNavId("assets");
                          setAssetsSubTab("media");
                        }}
                        onNavigateJobs={() => {
                          setNavId("business");
                          setBusinessSubTab("jobs");
                        }}
                        detailRefreshNonce={detailRefreshNonce}
                      />
                    </div>
                  )}

                  {navId === "assets" && (
                    <div className="mx-auto max-w-[1320px] space-y-6 px-5 py-8 lg:px-10">
                      <div className="inline-flex rounded-full border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-1">
                        <button
                          type="button"
                          onClick={() => setAssetsSubTab("media")}
                          className={`rounded-full px-4 py-1.5 text-[13px] font-medium transition-colors ${
                            assetsSubTab === "media"
                              ? "pill-mercury font-semibold"
                              : "text-[var(--text-muted)] hover:text-[var(--text-primary)]"
                          }`}
                        >
                          本地素材库与 Range 206 播放（{media.length}）
                        </button>
                        <button
                          type="button"
                          onClick={() => setAssetsSubTab("bible")}
                          className={`rounded-full px-4 py-1.5 text-[13px] font-medium transition-colors ${
                            assetsSubTab === "bible"
                              ? "pill-mercury font-semibold"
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
                            setNavId("business");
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

                  {navId === "business" && (
                    <div className="mx-auto max-w-[1320px] space-y-6 px-5 py-8 lg:px-10">
                      <div className="inline-flex flex-wrap rounded-full border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-1">
                        {[
                          { id: "orders" as const, label: `商业订单与毛利（${orders.length}）` },
                          { id: "jobs" as const, label: `异步任务与 4080 队列（${jobs.length}）` },
                        ].map((t) => (
                          <button
                            key={t.id}
                            type="button"
                            onClick={() => setBusinessSubTab(t.id)}
                            className={`rounded-full px-4 py-1.5 text-[13px] font-medium transition-colors ${
                              businessSubTab === t.id
                                ? "pill-mercury font-semibold"
                                : "text-[var(--text-muted)] hover:text-[var(--text-primary)]"
                            }`}
                          >
                            {t.label}
                          </button>
                        ))}
                      </div>

                      {businessSubTab === "orders" ? (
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
                      ) : (
                        <JobsMonitorView
                          jobs={jobs}
                          queueStatus={queueStatus}
                          sseConnected={sseConnected}
                          onRefreshJobs={refreshJobs}
                          onNotify={notify}
                        />
                      )}
                    </div>
                  )}
                </>
              )}
            </main>
          </div>
        </div>
      )}

      {/* 全局极细 30px 底部硬件与账本状态条 */}
      <footer className="sticky bottom-0 z-30 flex h-[30px] items-center justify-between gap-2 overflow-hidden border-t border-[var(--border-subtle)] bg-[#090a0c]/95 px-3 text-[11.5px] text-[var(--text-muted)] backdrop-blur-sm sm:px-4 sm:text-[12px]">
        <button
          type="button"
          onClick={() => {
            setActiveProjectId(null);
            setNavId("business");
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
          <span>SQLite WAL · {health?.database.domain_table_count ?? 11} 表 · FFmpeg 9.1 · WebGL 3D</span>
        </div>

        <button
          type="button"
          onClick={() => {
            setActiveProjectId(null);
            setNavId("business");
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
          setNavId("assets");
          setAssetsSubTab("media");
        }}
        onNotify={notify}
      />

      {/* 全局 API Key 多厂商档案抽屉（顶栏 / 侧边栏一键展开） */}
      <ApiKeyVaultDrawer
        open={keyVaultDrawerOpen}
        initialOverview={vaultOverview}
        onClose={() => setKeyVaultDrawerOpen(false)}
        onVaultUpdated={setVaultOverview}
        onRefreshAll={refreshAll}
        onOpenModelsHub={() => {
          setActiveProjectId(null);
          setNavId("models");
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
