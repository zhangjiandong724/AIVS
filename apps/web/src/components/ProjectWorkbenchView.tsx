"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import {
  AlertTriangle,
  Archive,
  ArrowLeft,
  ArrowRight,
  Briefcase,
  CheckCircle2,
  Copy,
  FolderOpen,
  KeyRound,
  Lock,
  Music,
  PanelRightClose,
  PanelRightOpen,
  Plus,
  RefreshCw,
  ShieldAlert,
  ShieldCheck,
  Sparkles,
  Trash2,
  Unlock,
  Volume2,
  Wallet,
} from "lucide-react";
import { ApiClientError, api, mediaAbsoluteUrl } from "@/lib/api";
import {
  ASPECT_OPTIONS,
  BIBLE_TYPE_LABELS,
  BLUEPRINT_META,
  LICENSE_LABELS,
  PLATFORM_LABELS,
  PROJECT_GOALS,
  STAGE_LABELS,
  STAGE_SEQUENCE,
  formatBytes,
  formatCny,
} from "@/lib/labels";
import type {
  AspectRatio,
  BibleAssetItem,
  BudgetSnapshot,
  ClientOrderItem,
  ComplianceGate,
  CostLedgerItem,
  MediaFileItem,
  ProjectItem,
  ProjectStage,
  SkillRecipeItem,
  TargetPlatform,
} from "@/lib/types";
import { BrandMark, FloatingIcon3D, SIX_PIPELINE_STEPS, type StepId } from "./StudioIcons3D";
import { AutopilotStudioPanel } from "./AutopilotStudioPanel";
import { CreativeHybridStudioPanel } from "./CreativeHybridStudioPanel";
import { DramaStudioPanel } from "./DramaStudioPanel";
import { ReferenceAnalysisPanel } from "./ReferenceAnalysisPanel";
import { CreativeScriptPanel } from "./CreativeScriptPanel";
import { ShootabilityLinterPanel } from "./ShootabilityLinterPanel";
import { AudioLockPanel } from "./AudioLockPanel";
import { AtomicShotEditorPanel } from "./AtomicShotEditorPanel";
import { AnimaticStudioPanel } from "./AnimaticStudioPanel";
import { VramComfyStudioPanel } from "./VramComfyStudioPanel";
import { VideoFactoryPanel } from "./VideoFactoryPanel";
import { BudgetBreakerPanel } from "./BudgetBreakerPanel";
import { Upscale4080Panel } from "./Upscale4080Panel";
import { TimelineMixerPanel } from "./TimelineMixerPanel";
import { MasterPackagingPanel } from "./MasterPackagingPanel";
import { DualExportPanel } from "./DualExportPanel";
import { DualLayerQcPanel } from "./DualLayerQcPanel";
import { BlueprintDagStudioPanel } from "./BlueprintDagStudioPanel";
import { ClientReviewPortalPanel } from "./ClientReviewPortalPanel";

interface ProjectWorkbenchViewProps {
  project: ProjectItem;
  allProjects: ProjectItem[];
  media: MediaFileItem[];
  orders: ClientOrderItem[];
  skills?: SkillRecipeItem[];
  mountedSkillIds?: string[];
  initialStep: StepId;
  detailRefreshNonce: number;
  onBackHome: () => void;
  onSwitchProject: (projectId: string) => void;
  onOpenNewBibleModal: (projectId: string) => void;
  onOpenNewOrderModal: () => void;
  onOpenAddCostModal: (projectId: string, stage: ProjectStage) => void;
  onOpenRaiseBudgetModal: (project: ProjectItem) => void;
  onOpenFileDrawer: () => void;
  onOpenKeyVaultDrawer?: () => void;
  liveCloudSlotCount?: number;
  onOpenDirector3D?: () => void;
  onOpenSkillHub?: () => void;
  onNavigateMedia: () => void;
  onNavigateOrders: () => void;
  onNavigateJobs: () => void;
  onStepChange?: (step: StepId) => void;
  onRefreshAll: () => Promise<void>;
  onNotify: (msg: string, tone?: "info" | "ok" | "error") => void;
}

export function ProjectWorkbenchView({
  project,
  allProjects,
  media,
  orders,
  skills = [],
  mountedSkillIds = [],
  initialStep,
  detailRefreshNonce,
  onBackHome,
  onSwitchProject,
  onOpenNewBibleModal,
  onOpenNewOrderModal,
  onOpenAddCostModal,
  onOpenRaiseBudgetModal,
  onOpenFileDrawer,
  onOpenKeyVaultDrawer,
  liveCloudSlotCount = 0,
  onOpenDirector3D,
  onOpenSkillHub,
  onNavigateMedia,
  onNavigateOrders,
  onNavigateJobs,
  onStepChange,
  onRefreshAll,
  onNotify,
}: ProjectWorkbenchViewProps) {
  const [viewMode, setViewMode] = useState<"flow" | "canvas">("flow");
  const [pipelineTier, setPipelineTier] = useState<"boutique" | "batch_bible">("boutique");
  const [executionMode, setExecutionMode] = useState<"step_confirm" | "auto_managed">("step_confirm");
  const [activeStepId, setActiveStepId] = useState<StepId>(initialStep);
  const [activeSubId, setActiveSubId] = useState<string>(
    SIX_PIPELINE_STEPS.find((s) => s.id === initialStep)?.subItems[0]?.id || "setup"
  );
  const [rightOpen, setRightOpen] = useState(true);
  const [rightTab, setRightTab] = useState<"agent" | "issues" | "files">("agent");
  const [filesScope, setFilesScope] = useState<"project" | "all">("project");

  // 后端实时数据
  const [bibleAssets, setBibleAssets] = useState<BibleAssetItem[]>([]);
  const [budget, setBudget] = useState<BudgetSnapshot | null>(null);
  const [costs, setCosts] = useState<CostLedgerItem[]>([]);
  const [compliance, setCompliance] = useState<ComplianceGate | null>(null);
  const [guardBanner, setGuardBanner] = useState<{ code: string; message: string } | null>(null);
  const [busy, setBusy] = useState(false);

  // Step 01 可编辑表单本地状态（仅在点击保存时落盘）
  const [editTitle, setEditTitle] = useState(project.title);
  const [editBrief, setEditBrief] = useState(project.brief_text);
  const [editDurationSec, setEditDurationSec] = useState(Math.round(project.target_duration_ms / 1000));
  const [editPlatform, setEditPlatform] = useState<TargetPlatform>(project.target_platform);
  const [editAspect, setEditAspect] = useState<AspectRatio>(project.aspect_ratio);
  const [editGoal, setEditGoal] = useState(project.goal);

  // 右侧智能体互动记录（只装载当前步骤上下文，严守只提建议原则）
  const [agentPrompt, setAgentPrompt] = useState("");
  const [agentNotes, setAgentNotes] = useState<Array<{ title: string; body: string }>>([]);

  useEffect(() => {
    setEditTitle(project.title);
    setEditBrief(project.brief_text);
    setEditDurationSec(Math.round(project.target_duration_ms / 1000));
    setEditPlatform(project.target_platform);
    setEditAspect(project.aspect_ratio);
    setEditGoal(project.goal);
  }, [project]);

  useEffect(() => {
    setActiveStepId(initialStep);
    const firstSub = SIX_PIPELINE_STEPS.find((s) => s.id === initialStep)?.subItems[0]?.id || "setup";
    setActiveSubId(firstSub);
  }, [initialStep]);

  const loadProjectData = useCallback(async () => {
    try {
      const [bList, bSnap, cList, compGate] = await Promise.all([
        api.listProjectBible(project.id),
        api.getBudget(project.id),
        api.listCosts(project.id),
        api.getComplianceGate(project.id),
      ]);
      setBibleAssets(bList);
      setBudget(bSnap);
      setCosts(cList);
      setCompliance(compGate);
    } catch (err) {
      onNotify(err instanceof Error ? err.message : "加载项目数据失败", "error");
    }
  }, [project.id, onNotify]);

  useEffect(() => {
    setGuardBanner(null);
    void loadProjectData();
  }, [loadProjectData, detailRefreshNonce]);

  const selectStep = (stepId: StepId) => {
    setActiveStepId(stepId);
    const spec = SIX_PIPELINE_STEPS.find((s) => s.id === stepId);
    if (spec?.subItems[0]) setActiveSubId(spec.subItems[0].id);
    setGuardBanner(null);
  };

  const activeStep = SIX_PIPELINE_STEPS.find((s) => s.id === activeStepId) || SIX_PIPELINE_STEPS[0];
  const projectOrders = orders.filter((o) => o.project_id === project.id);
  const lockedBibleCount = bibleAssets.filter((a) => a.locked).length;
  const mediaMap = new Map(media.map((m) => [m.id, m]));

  // 计算每一步的真实完成进度分段（LOX 同款 5 格语义色条）
  useEffect(() => {
    onStepChange?.(activeStepId);
  }, [activeStepId, onStepChange]);

  const projectMedia = useMemo(() => {
    const anchoredIds = new Set<string>();
    for (const b of bibleAssets) {
      for (const mid of b.anchor_media_ids || []) anchoredIds.add(mid);
    }
    const brandHint = project.title.split("·")[0].trim().slice(0, 4);
    const filtered = media.filter((m) => {
      if (anchoredIds.has(m.id)) return true;
      if (m.abs_path.includes(project.id)) return true;
      const metaPid = (m.metadata as Record<string, unknown> | undefined)?.project_id;
      if (metaPid === project.id) return true;
      if (brandHint && ((m.license_holder || "").includes(brandHint) || m.abs_path.includes(brandHint))) {
        return true;
      }
      return false;
    });
    return filtered;
  }, [media, bibleAssets, project.id, project.title]);

  const visibleRightMedia = filesScope === "project" ? projectMedia : media;

  const getStepMetrics = (stepId: StepId) => {
    if (stepId === "step1") {
      return {
        counter: projectOrders.length > 0 ? "已绑商业订单" : "立项已就绪",
        statusText: "可编辑",
        filled: projectOrders.length > 0 ? 5 : 4,
        tone: "ok" as const,
      };
    }
    if (stepId === "step2") {
      const hasRisk = Boolean(compliance?.watermark_enforced);
      return {
        counter: `${lockedBibleCount}/${Math.max(bibleAssets.length, 1)} 项已锁`,
        statusText: hasRisk ? "版权需核验" : lockedBibleCount > 0 ? "已锁定" : "待锁定",
        filled: hasRisk ? 3 : lockedBibleCount > 0 ? 5 : bibleAssets.length > 0 ? 2 : 0,
        tone: hasRisk ? ("warn" as const) : lockedBibleCount > 0 ? ("ok" as const) : ("muted" as const),
      };
    }
    if (stepId === "step3") {
      const audioReady = ["AUDIO_LOCKED", "ANIMATIC_REVIEW", "SHOT_PRODUCTION", "POST_COMPOSE", "QC_GATE", "CLIENT_DELIVERY"].includes(project.stage);
      return {
        counter: audioReady ? "音轨已锁长" : project.active_plan_version_id ? "已有激活脚本" : "待策略/编剧",
        statusText: audioReady ? "已对齐" : project.active_plan_version_id ? "脚本就绪" : "可生成",
        filled: audioReady ? 5 : project.active_plan_version_id ? 3 : 1,
        tone: project.active_plan_version_id ? ("ok" as const) : ("muted" as const),
      };
    }
    if (stepId === "step4") {
      const hasPlan = Boolean(project.active_plan_version_id);
      if (project.animatic_locked) {
        return {
          counter: "预演已锁稿",
          statusText: "已锁稿",
          filled: 5,
          tone: "ok" as const,
        };
      }
      if (!hasPlan) {
        return {
          counter: "待分镜与音轨",
          statusText: "未就绪",
          filled: 0,
          tone: "muted" as const,
        };
      }
      return {
        counter: "可渲染预演",
        statusText: "待锁稿",
        filled: 3,
        tone: "warn" as const,
      };
    }
    if (stepId === "step5") {
      return {
        counter: project.animatic_locked ? "门禁已放行" : "待预演锁稿",
        statusText: project.animatic_locked ? "可出镜/混音" : "已锁定",
        filled: project.animatic_locked ? 4 : 0,
        tone: project.animatic_locked ? ("ok" as const) : ("muted" as const),
      };
    }
    return {
      counter: project.animatic_locked ? "可打包交付" : "待母带合成",
      statusText: project.animatic_locked ? "可审片/对账" : "待就绪",
      filled: project.animatic_locked ? 3 : 0,
      tone: project.animatic_locked ? ("ok" as const) : ("muted" as const),
    };
  };

  const handleSaveProjectFields = async (e: React.FormEvent) => {
    e.preventDefault();
    setBusy(true);
    try {
      await api.updateProject(project.id, {
        title: editTitle,
        brief_text: editBrief,
        target_duration_ms: editDurationSec * 1000,
      });
      await onRefreshAll();
      onNotify("立项资料已保存同步至 SQLite WAL", "ok");
    } catch (err) {
      onNotify(err instanceof Error ? err.message : "保存失败", "error");
    } finally {
      setBusy(false);
    }
  };

  const handleTransition = async (target: ProjectStage) => {
    setBusy(true);
    setGuardBanner(null);
    try {
      const res = await api.transitionProject(project.id, target);
      await onRefreshAll();
      await loadProjectData();
      onNotify(
        `状态机已流转至「${STAGE_LABELS[target]}」${res.revision_incremented ? "（商业改稿轮次 +1）" : ""}`,
        "ok"
      );
    } catch (err) {
      if (err instanceof ApiClientError) {
        setGuardBanner({ code: err.code, message: err.message });
        setRightTab("issues");
        setRightOpen(true);
        onNotify(`硬门禁拦截 [${err.code}]：${err.message}`, "error");
      } else {
        onNotify(err instanceof Error ? err.message : "流转失败", "error");
      }
    } finally {
      setBusy(false);
    }
  };

  const handleToggleAnimatic = async () => {
    setBusy(true);
    setGuardBanner(null);
    try {
      await api.lockAnimatic(project.id, !project.animatic_locked);
      await onRefreshAll();
      onNotify(project.animatic_locked ? "已解锁动态预演" : "已锁定动态故事板预演（Animatic）", "ok");
    } catch (err) {
      if (err instanceof ApiClientError) {
        setGuardBanner({ code: err.code, message: err.message });
        onNotify(err.message, "error");
      }
    } finally {
      setBusy(false);
    }
  };

  const handleToggleBibleLock = async (asset: BibleAssetItem) => {
    setBusy(true);
    try {
      await api.updateBibleAsset(asset.id, { locked: !asset.locked });
      await loadProjectData();
      onNotify(asset.locked ? `已解锁「${asset.name}」` : `已锁定「${asset.name}」`, "ok");
    } finally {
      setBusy(false);
    }
  };

  const handleDeleteBible = async (asset: BibleAssetItem) => {
    setBusy(true);
    try {
      await api.deleteBibleAsset(asset.id);
      await loadProjectData();
      onNotify(`已移除圣经资产「${asset.name}」`, "info");
    } finally {
      setBusy(false);
    }
  };

  const handleRunAudit = async () => {
    setBusy(true);
    try {
      await api.submitJob({
        job_type: "project_compliance_audit",
        project_id: project.id,
        payload: { project_id: project.id },
      });
      onNotify("已派发异步掉盘与版权深度巡检任务", "ok");
      onNavigateJobs();
    } finally {
      setBusy(false);
    }
  };

  const handleDeleteProject = async () => {
    setBusy(true);
    try {
      await api.deleteProject(project.id);
      await onRefreshAll();
      onBackHome();
      onNotify(`已删除项目「${project.title}」`, "info");
    } finally {
      setBusy(false);
    }
  };

  const runLocalSkillPreview = (skillName: string) => {
    const body =
      activeStepId === "step1"
        ? `已基于项目「${project.title}」简报装载当前步骤上下文。Phase 2 接入 LLM 路由后，技能「${skillName}」将输出结构化修改建议单，经你确认后写入新版本快照，绝不绕过人工锁。`
        : activeStepId === "step2"
          ? `当前已锁定圣经 ${lockedBibleCount} 项、关联素材 ${compliance?.total_referenced_media ?? 0} 项。技能「${skillName}」将结合锚定图与 OCR 必保文字执行自动一致性核查。`
          : `技能「${skillName}」已绑定至「${activeStep.title}」契约槽位（${activeStep.apiSlot}），待对应阶段上线即无缝激活。`;
    setAgentNotes((prev) => [{ title: skillName, body }, ...prev.slice(0, 4)]);
  };

  // 四态硬门禁诊断列表（LOX 原则：unknown 永不等于 pass）
  const gateChecks: Array<{
    title: string;
    state: "met" | "violated" | "unknown";
    detail: string;
    actionLabel?: string;
    onAction?: () => void;
  }> = [
    {
      title: "定律 1 · Asset-First 圣经锁定",
      state: lockedBibleCount > 0 ? "met" : "violated",
      detail:
        lockedBibleCount > 0
          ? `已锁定 ${lockedBibleCount} 项圣经资产，允许进入后续生产`
          : "尚未锁定产品主体或品牌 VI 圣经，进入 BIBLE_LOCKED 将被硬拦截",
      actionLabel: lockedBibleCount === 0 ? "去新增圣经" : undefined,
      onAction: () => onOpenNewBibleModal(project.id),
    },
    {
      title: "定律 3 · Animatic-First 预演锁稿",
      state: project.animatic_locked ? "met" : "unknown",
      detail: project.animatic_locked
        ? "动态故事板预演已签字锁稿，允许放行付费视频生成"
        : "尚未锁稿（unknown 不视为通过），进入 SHOT_PRODUCTION 将触发 [ANIMATIC_NOT_LOCKED]",
      actionLabel: "切换至预演门禁",
      onAction: () => {
        setActiveStepId("step4");
        setActiveSubId("gate");
      },
    },
    {
      title: "物理级版权水印门禁",
      state: compliance?.watermark_enforced ? "violated" : "met",
      detail: compliance?.watermark_enforced
        ? `拦截 ${compliance.blocked_items.length} 项未核验或过期素材，禁止释放无水印商用母版`
        : `已核验 ${compliance?.total_referenced_media ?? 0} 项关联素材，商用母版绿灯`,
      actionLabel: compliance?.watermark_enforced ? "去补录授权" : undefined,
      onAction: onNavigateMedia,
    },
    {
      title: "25% 算力预算熔断守卫",
      state: budget?.circuit_broken_100pct ? "violated" : budget?.warning_80pct ? "unknown" : "met",
      detail: budget
        ? `已耗 ${formatCny(budget.spent_cny)} / 红线 ${formatCny(budget.budget_cap_cny)}（${budget.usage_pct.toFixed(1)}%）`
        : "读取中",
      actionLabel: "调整预算",
      onAction: () => onOpenRaiseBudgetModal(project),
    },
  ];

  const renderBibleList = (filterTypes: string[], emptyHint: string) => {
    const subset = bibleAssets.filter((a) => filterTypes.includes(a.asset_type));
    if (subset.length === 0) {
      return (
        <div className="rounded-xl border border-dashed border-[var(--border-strong)] bg-[#0f1014] px-6 py-10 text-center">
          <p className="text-[14px] text-[var(--text-secondary)]">{emptyHint}</p>
          <button
            type="button"
            onClick={() => onOpenNewBibleModal(project.id)}
            className="mt-4 inline-flex items-center gap-1.5 rounded-lg bg-[var(--accent)] px-3.5 py-2 text-[13px] font-semibold text-[var(--accent-ink)]"
          >
            <Plus className="h-4 w-4" />
            新建圣经资产
          </button>
        </div>
      );
    }

    return (
      <div className="space-y-3">
        {subset.map((asset) => (
          <div
            key={asset.id}
            className="rounded-xl border border-[var(--border-subtle)] bg-[#101116] p-4"
          >
            <div className="flex flex-wrap items-start justify-between gap-3">
              <div>
                <div className="text-[15px] font-semibold text-[var(--text-primary)]">{asset.name}</div>
                <div className="mt-0.5 text-[12.5px] text-[var(--text-muted)]">
                  {BIBLE_TYPE_LABELS[asset.asset_type]}
                </div>
              </div>
              <div className="flex items-center gap-2">
                <button
                  type="button"
                  disabled={busy}
                  onClick={() => void handleToggleBibleLock(asset)}
                  className={`inline-flex items-center gap-1.5 rounded-md border px-2.5 py-1 text-[12.5px] font-medium ${
                    asset.locked
                      ? "border-[rgba(52,211,153,0.38)] bg-[var(--ok-surface)] text-[var(--ok)]"
                      : "border-[var(--border-strong)] text-[var(--text-secondary)] hover:text-[var(--text-primary)]"
                  }`}
                >
                  {asset.locked ? <Lock className="h-3.5 w-3.5" /> : <Unlock className="h-3.5 w-3.5" />}
                  {asset.locked ? "已锁定" : "锁定资产"}
                </button>
                <button
                  type="button"
                  disabled={busy}
                  onClick={() => void handleDeleteBible(asset)}
                  className="rounded-md p-1.5 text-[var(--text-muted)] hover:bg-[var(--danger-surface)] hover:text-[var(--danger)]"
                  aria-label="删除圣经资产"
                >
                  <Trash2 className="h-3.5 w-3.5" />
                </button>
              </div>
            </div>

            <p className="mt-2.5 text-[13.5px] leading-relaxed text-[var(--text-secondary)]">
              {asset.canonical_prompt}
            </p>

            {asset.ocr_required_texts.length > 0 && (
              <div className="mt-3 flex flex-wrap items-center gap-2 border-t border-[var(--border-subtle)] pt-3">
                <span className="text-[12.5px] text-[var(--text-muted)]">OCR 零乱码必保词：</span>
                {asset.ocr_required_texts.map((t) => (
                  <span
                    key={t}
                    className="rounded border border-[var(--accent-border)] bg-[var(--accent-surface)] px-2 py-0.5 text-[12.5px] font-medium text-[var(--accent-bright)]"
                  >
                    {t}
                  </span>
                ))}
              </div>
            )}

            {asset.anchor_media_ids.length > 0 && (
              <div className="mt-3 flex flex-wrap gap-2 border-t border-[var(--border-subtle)] pt-3">
                {asset.anchor_media_ids.map((mid) => {
                  const mf = mediaMap.get(mid);
                  const thumb = mf?.thumbnail_url ? mediaAbsoluteUrl(mf.thumbnail_url) : null;
                  return (
                    <div
                      key={mid}
                      className="flex items-center gap-2 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)] px-2.5 py-1 text-[12.5px]"
                    >
                      {thumb && <img src={thumb} alt="" className="h-6 w-6 rounded object-cover" />}
                      <span className="max-w-[160px] truncate text-[var(--text-primary)]">
                        {mf?.original_name || mid.slice(0, 8)}
                      </span>
                    </div>
                  );
                })}
              </div>
            )}
          </div>
        ))}
      </div>
    );
  };

  return (
    <div className="flex min-h-[calc(100vh-30px)] flex-col bg-[var(--bg-canvas)]">
      {/* LOX 级项目顶栏（1 行：返回/面包屑切换 | 流程/总览双模 | 同步与文件抽屉） */}
      <header className="lox-topbar sticky top-0 z-30 flex h-[52px] items-center justify-between gap-3 px-4">
        <div className="flex min-w-0 items-center gap-2.5">
          <button
            type="button"
            onClick={onBackHome}
            className="inline-flex shrink-0 items-center gap-1.5 whitespace-nowrap rounded-md px-2 py-1 text-[13px] text-[var(--text-secondary)] hover:bg-[var(--bg-hover)] hover:text-[var(--text-primary)]"
          >
            <BrandMark className="h-4 w-4 shrink-0" />
            <ArrowLeft className="h-3.5 w-3.5 shrink-0" />
            <span className="hidden md:inline">工作台</span>
          </button>
          <span className="shrink-0 text-[var(--border-strong)]">/</span>
          <select
            aria-label="切换当前制片项目"
            value={project.id}
            onChange={(e) => onSwitchProject(e.target.value)}
            className="min-w-0 max-w-[180px] truncate border-transparent bg-transparent py-1 pr-5 text-[13px] font-semibold text-[var(--text-primary)] hover:border-[var(--border-subtle)] focus:border-[var(--accent)] lg:max-w-[260px]"
          >
            {allProjects.map((p) => (
              <option key={p.id} value={p.id} className="bg-[#121317] text-[var(--text-primary)]">
                {p.title}
              </option>
            ))}
          </select>
        </div>

        {/* 中央双模切换（LOX 标志性 流程 / 全片总览） */}
        <div className="inline-flex shrink-0 rounded-lg border border-[var(--border-subtle)] bg-[#0b0c0e] p-0.5 text-[12.5px]">
          <button
            type="button"
            onClick={() => setViewMode("flow")}
            className={`whitespace-nowrap rounded-md px-2.5 py-1 font-medium transition-colors ${
              viewMode === "flow"
                ? "bg-[var(--accent-surface)] text-[var(--accent-bright)]"
                : "text-[var(--text-muted)] hover:text-[var(--text-primary)]"
            }`}
          >
            流程工作台
          </button>
          <button
            type="button"
            onClick={() => setViewMode("canvas")}
            className={`whitespace-nowrap rounded-md px-2.5 py-1 font-medium transition-colors ${
              viewMode === "canvas"
                ? "bg-[var(--accent-surface)] text-[var(--accent-bright)]"
                : "text-[var(--text-muted)] hover:text-[var(--text-primary)]"
            }`}
          >
            全片总览
          </button>
        </div>

        <div className="flex shrink-0 items-center gap-2">
          {/* 双轨制片模式开关（精品 6 步 vs 批量圣经直出 / 逐步确认 vs 智能托管） */}
          <div className="hidden items-center gap-1 rounded-lg border border-[var(--border-subtle)] bg-[#0b0c0e] p-0.5 text-[11.5px] xl:inline-flex">
            <button
              type="button"
              onClick={() => {
                const next = pipelineTier === "boutique" ? "batch_bible" : "boutique";
                setPipelineTier(next);
                onNotify(
                  next === "boutique"
                    ? "已切换：精品 6 步全流程（高客单商业广告精磨）"
                    : "已切换：批量圣经直出轨（锁定圣经后快出分镜与成片）",
                  "info"
                );
              }}
              className={`rounded-md px-2 py-1 font-medium transition-colors ${
                pipelineTier === "boutique"
                  ? "bg-[var(--accent-surface)] text-[var(--accent-bright)]"
                  : "bg-white/10 text-[var(--text-primary)]"
              }`}
            >
              {pipelineTier === "boutique" ? "精品 6 步" : "批量圣经直出"}
            </button>
            <button
              type="button"
              onClick={() => {
                const next = executionMode === "step_confirm" ? "auto_managed" : "step_confirm";
                setExecutionMode(next);
                onNotify(
                  next === "step_confirm"
                    ? "执行模式：逐步确认（每步锁稿放行）"
                    : "执行模式：智能托管（自动推进至 Animatic 门禁，严守不越权）",
                  "info"
                );
              }}
              className="rounded-md px-2 py-1 text-[var(--text-secondary)] hover:bg-white/[0.06] hover:text-[var(--text-primary)]"
            >
              {executionMode === "step_confirm" ? "逐步确认" : "智能托管"}
            </button>
          </div>

          {onOpenSkillHub && (
            <button
              type="button"
              onClick={onOpenSkillHub}
              className="hidden items-center gap-1 rounded-md border border-[var(--accent-border)] bg-[var(--accent-surface)] px-2 py-1 text-[11.5px] font-medium text-[var(--accent-bright)] lg:inline-flex"
            >
              <Sparkles className="h-3 w-3" />
              Skill {mountedSkillIds.length}/{skills.length || 8}
            </button>
          )}

          {onOpenDirector3D && (
            <button
              type="button"
              onClick={onOpenDirector3D}
              className="hidden rounded-md border border-[var(--border-strong)] bg-[var(--bg-surface)] px-2 py-1 text-[11.5px] text-[var(--text-secondary)] hover:border-[var(--accent-border)] hover:text-[var(--accent-bright)] md:inline-flex"
            >
              3D 导演台
            </button>
          )}

          <span className="hidden items-center gap-1.5 text-[12px] text-[var(--text-muted)] md:inline-flex">
            <span className="h-1.5 w-1.5 rounded-full bg-[var(--ok)]" />
            {STAGE_LABELS[project.stage]}
          </span>
          {onOpenKeyVaultDrawer && (
            <button
              type="button"
              onClick={onOpenKeyVaultDrawer}
              className={`inline-flex shrink-0 items-center gap-1.5 whitespace-nowrap rounded-md border px-2.5 py-1 text-[12.5px] font-medium transition-colors ${
                liveCloudSlotCount > 0
                  ? "border-emerald-500/45 bg-emerald-500/12 text-emerald-300 hover:bg-emerald-500/20"
                  : "border-[var(--border-strong)] bg-[var(--bg-surface)] text-[var(--text-secondary)] hover:border-[var(--accent-border)] hover:text-[var(--text-primary)]"
              }`}
            >
              <KeyRound className="h-3.5 w-3.5 shrink-0 text-[var(--accent)]" />
              API 密钥{liveCloudSlotCount > 0 ? ` (${liveCloudSlotCount})` : ""}
            </button>
          )}
          <button
            type="button"
            onClick={onOpenFileDrawer}
            className="inline-flex shrink-0 items-center gap-1.5 whitespace-nowrap rounded-md border border-[var(--border-strong)] bg-[var(--bg-surface)] px-2.5 py-1 text-[12.5px] font-medium text-[var(--text-secondary)] hover:border-[var(--accent-border)] hover:text-[var(--text-primary)]"
          >
            <FolderOpen className="h-3.5 w-3.5 shrink-0 text-[var(--accent)]" />
            存/调文件
          </button>
          <button
            type="button"
            onClick={() => setRightOpen((o) => !o)}
            aria-label={rightOpen ? "折叠右侧助手舱" : "展开右侧助手舱"}
            className="rounded-md border border-[var(--border-subtle)] p-1.5 text-[var(--text-secondary)] hover:bg-[var(--bg-hover)] hover:text-[var(--text-primary)]"
          >
            {rightOpen ? <PanelRightClose className="h-4 w-4" /> : <PanelRightOpen className="h-4 w-4" />}
          </button>
        </div>
      </header>

      {/* 主三栏内容体 */}
      {viewMode === "canvas" ? (
        /* 全片总览节点视图（LOX 同款单一数据源可视化总览，零冗余占位） */
        <div className="flex-1 overflow-auto p-6 lg:p-8">
          <div className="mx-auto max-w-[1320px] space-y-6">
            <div className="flex flex-wrap items-center justify-between gap-4">
              <div>
                <h1 className="text-[20px] font-semibold text-[var(--text-primary)]">全片数据拓扑总览</h1>
                <p className="mt-1 text-[13px] text-[var(--text-muted)]">
                  与流程工作台共享同一 SQLite WAL 数据源，连线代表真实圣经引用与状态机依赖关系。
                </p>
              </div>
              <button
                type="button"
                onClick={() => setViewMode("flow")}
                className="rounded-lg border border-[var(--accent-border)] bg-[var(--accent-surface)] px-3.5 py-1.5 text-[13px] font-medium text-[var(--accent-bright)]"
              >
                切回 6 步流程工作台
              </button>
            </div>

            <div className="grid grid-cols-1 gap-4 lg:grid-cols-4">
              <div className="rounded-xl border border-[var(--accent-border)] bg-[var(--bg-surface)] p-4">
                <div className="text-[12px] font-semibold text-[var(--accent)]">01 · 立项简报节点</div>
                <div className="mt-2 font-semibold text-[var(--text-primary)]">{project.title}</div>
                <p className="mt-1.5 text-[13px] text-[var(--text-secondary)]">{project.brief_text}</p>
                <div className="tabular mt-3 text-[12px] text-[var(--text-muted)]">
                  {project.aspect_ratio} · {(project.target_duration_ms / 1000).toFixed(0)}s · 红线{" "}
                  {formatCny(project.budget_cap_cny)}
                </div>
              </div>

              <div className="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-4">
                <div className="text-[12px] font-semibold text-[var(--ok)]">
                  02 · 圣经资产节点（{bibleAssets.length} 项）
                </div>
                <div className="mt-2 space-y-2">
                  {bibleAssets.map((b) => (
                    <div key={b.id} className="rounded-lg border border-[var(--border-subtle)] bg-[#0d0e12] p-2.5 text-[13px]">
                      <div className="font-medium text-[var(--text-primary)]">{b.name}</div>
                      <div className="mt-0.5 text-[12px] text-[var(--text-muted)]">
                        {b.locked ? "已锁定" : "草稿"} · 锚图 {b.anchor_media_ids.length}
                      </div>
                    </div>
                  ))}
                  {bibleAssets.length === 0 && (
                    <div className="text-[13px] text-[var(--text-muted)]">尚未绑定圣经资产</div>
                  )}
                </div>
              </div>

              <div className="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-4">
                <div className="text-[12px] font-semibold text-[var(--text-secondary)]">03–04 · 音轨与预演门禁</div>
                <div className="mt-2 rounded-lg border border-[var(--border-subtle)] bg-[#0d0e12] p-3 text-[13px]">
                  <div>当前阶段：{STAGE_LABELS[project.stage]}</div>
                  <div className="mt-1 text-[var(--accent-bright)]">
                    Animatic 锁稿：{project.animatic_locked ? "已锁定放行" : "未锁（拦截视频生成）"}
                  </div>
                </div>
                <div className="mt-2 text-[12px] text-[var(--text-muted)]">
                  Phase 2 接入后将在此横向展开全部 2–5 秒原子镜头与首帧缩略图节点。
                </div>
              </div>

              <div className="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-4">
                <div className="text-[12px] font-semibold text-[var(--text-secondary)]">05–06 · 交付与订单节点</div>
                <div className="mt-2 space-y-2 text-[13px]">
                  <div className="rounded-lg border border-[var(--border-subtle)] bg-[#0d0e12] p-2.5">
                    <div>版权门禁：{compliance?.watermark_enforced ? "强制预览水印" : "商用母版绿灯"}</div>
                    <div className="tabular mt-1 text-[var(--ok)]">
                      实耗 {formatCny(budget?.spent_cny ?? 0)} / {formatCny(project.budget_cap_cny)}
                    </div>
                  </div>
                  {projectOrders.map((o) => (
                    <div key={o.id} className="rounded-lg border border-[var(--border-subtle)] bg-[#0d0e12] p-2.5">
                      <div className="font-medium text-[var(--text-primary)]">{o.client_name}</div>
                      <div className="tabular mt-0.5 text-[12px] text-[var(--ok)]">
                        报价 {formatCny(o.quote_cny)} · 毛利率 {o.financials.gross_margin_pct.toFixed(1)}%
                      </div>
                    </div>
                  ))}
                </div>
              </div>
            </div>
          </div>
        </div>
      ) : (
        <div className="flex min-h-0 flex-1 flex-col lg:flex-row">
          {/* 左栏 220-244px：6 大步骤 3D 图标分段进度导轨 + 底部共享工具箱 */}
          <aside className="flex shrink-0 flex-col border-b border-[var(--border-subtle)] bg-[var(--bg-rail)] lg:w-[216px] xl:w-[240px] lg:border-b-0 lg:border-r">
            <div className="border-b border-[var(--border-subtle)] px-3.5 py-3">
              <div className="flex items-center justify-between text-[12px] text-[var(--text-muted)]">
                <span>六大制片进度</span>
                <span className="tabular text-[var(--text-secondary)]">
                  {lockedBibleCount > 0 ? 2 : 1}/6 步就绪
                </span>
              </div>
              <div className="mt-2 grid grid-cols-6 gap-1">
                {SIX_PIPELINE_STEPS.map((s) => {
                  const m = getStepMetrics(s.id);
                  return (
                    <span
                      key={s.id}
                      className={`h-1 rounded-full ${
                        m.tone === "ok"
                          ? "bg-[var(--ok)]"
                          : m.tone === "warn"
                            ? "bg-[var(--warn)]"
                            : "bg-[#242731]"
                      }`}
                    />
                  );
                })}
              </div>
            </div>

            <div className="flex gap-2 overflow-x-auto p-2.5 lg:flex-1 lg:flex-col lg:overflow-y-auto">
              {SIX_PIPELINE_STEPS.map((step) => {
                const isActive = activeStepId === step.id;
                const metrics = getStepMetrics(step.id);
                return (
                  <button
                    key={step.id}
                    type="button"
                    onClick={() => selectStep(step.id)}
                    className={`group shrink-0 rounded-xl border p-2.5 text-left transition-colors lg:w-full ${
                      isActive
                        ? "border-[var(--accent-border)] bg-[var(--accent-surface)]"
                        : "border-[var(--border-subtle)] bg-[#111216] hover:border-[var(--border-strong)] hover:bg-[var(--bg-elevated)]"
                    }`}
                  >
                    <div className="flex items-center gap-2.5">
                      <FloatingIcon3D src={step.iconSrc} alt={step.title} size={34} />
                      <div className="min-w-0 flex-1">
                        <div className="flex items-center justify-between gap-1">
                          <span className="truncate text-[13.5px] font-semibold text-[var(--text-primary)]">
                            {step.index} {step.title}
                          </span>
                        </div>
                        <div className="mt-0.5 flex items-center justify-between text-[11.5px]">
                          <span className="truncate text-[var(--text-muted)]">{metrics.counter}</span>
                          <span
                            className={
                              metrics.tone === "ok"
                                ? "text-[var(--ok)]"
                                : metrics.tone === "warn"
                                  ? "text-[var(--warn)]"
                                  : "text-[var(--text-muted)]"
                            }
                          >
                            {metrics.statusText}
                          </span>
                        </div>
                      </div>
                    </div>

                    {/* LOX 标志性分段覆盖度进度条 */}
                    <div className="mt-2 grid grid-cols-5 gap-1">
                      {Array.from({ length: 5 }, (_, i) => (
                        <span
                          key={i}
                          className={`h-[3px] rounded-full ${
                            i < metrics.filled
                              ? metrics.tone === "warn"
                                ? "bg-[var(--warn)]"
                                : "bg-[var(--ok)]"
                              : "bg-[#22252f]"
                          }`}
                        />
                      ))}
                    </div>
                  </button>
                );
              })}
            </div>

            {/* 左栏底部：跨步骤共享工具箱（LOX 经典 4 行快捷工具） */}
            <div className="hidden space-y-0.5 border-t border-[var(--border-subtle)] p-2.5 lg:block">
              <div className="px-2 pb-1 text-[11.5px] font-medium text-[var(--text-muted)]">共享制片工具</div>
              <button
                type="button"
                onClick={onNavigateMedia}
                className="flex w-full items-center justify-between rounded-lg px-2.5 py-1.5 text-[12.5px] text-[var(--text-secondary)] hover:bg-[var(--bg-hover)] hover:text-[var(--text-primary)]"
              >
                <span className="inline-flex items-center gap-2">
                  <FolderOpen className="h-3.5 w-3.5 text-[var(--accent)]" />
                  本地素材与 Range 播放
                </span>
              </button>
              <button
                type="button"
                onClick={onNavigateOrders}
                className="flex w-full items-center justify-between rounded-lg px-2.5 py-1.5 text-[12.5px] text-[var(--text-secondary)] hover:bg-[var(--bg-hover)] hover:text-[var(--text-primary)]"
              >
                <span className="inline-flex items-center gap-2">
                  <Briefcase className="h-3.5 w-3.5 text-[var(--ok)]" />
                  商业订单与毛利
                </span>
              </button>
              <button
                type="button"
                onClick={() => selectStep("step3")}
                className="flex w-full items-center justify-between rounded-lg px-2.5 py-1.5 text-[12.5px] text-[var(--text-muted)] hover:bg-[var(--bg-hover)] hover:text-[var(--text-secondary)]"
              >
                <span className="inline-flex items-center gap-2">
                  <Volume2 className="h-3.5 w-3.5" />
                  声音与配音设计
                </span>
                <span className="text-[11px]">P2</span>
              </button>
              <button
                type="button"
                onClick={() => selectStep("step6")}
                className="flex w-full items-center justify-between rounded-lg px-2.5 py-1.5 text-[12.5px] text-[var(--text-muted)] hover:bg-[var(--bg-hover)] hover:text-[var(--text-secondary)]"
              >
                <span className="inline-flex items-center gap-2">
                  <Music className="h-3.5 w-3.5" />
                  音乐与拟音 SFX
                </span>
                <span className="text-[11px]">P4</span>
              </button>
            </div>
          </aside>

          {/* 中栏：大类标题 + 内嵌极简竖排子目栏 + 单步结构化操作区 */}
          <main className="flex min-w-0 flex-1 flex-col bg-[var(--bg-canvas)]">
            {/* 步骤顶头 */}
            <div className="flex flex-wrap items-center justify-between gap-3 border-b border-[var(--border-subtle)] px-6 py-4">
              <div className="flex items-center gap-3">
                <FloatingIcon3D src={activeStep.iconSrc} alt={activeStep.title} size={42} />
                <div>
                  <div className="flex items-center gap-2.5">
                    <h1 className="text-[18px] font-semibold text-[var(--text-primary)]">
                      {activeStep.index} · {activeStep.title}
                    </h1>
                    <span className="rounded border border-[var(--border-strong)] bg-[var(--bg-surface)] px-2 py-0.5 text-[12px] text-[var(--text-secondary)]">
                      当前状态机：{STAGE_LABELS[project.stage]}
                    </span>
                  </div>
                  <p className="mt-0.5 text-[13px] text-[var(--text-muted)]">{activeStep.shortDesc}</p>
                </div>
              </div>

              <div className="flex flex-wrap items-center gap-2">
                {activeStepId === "step2" && (
                  <button
                    type="button"
                    onClick={() => onOpenNewBibleModal(project.id)}
                    className="inline-flex items-center gap-1.5 rounded-lg bg-[var(--accent)] px-3.5 py-1.5 text-[13px] font-semibold text-[var(--accent-ink)] hover:bg-[var(--accent-bright)]"
                  >
                    <Plus className="h-4 w-4" />
                    新增圣经资产
                  </button>
                )}
                <button
                  type="button"
                  disabled={busy}
                  onClick={() => void handleTransition("SHOT_PRODUCTION")}
                  className="inline-flex items-center gap-1.5 rounded-lg border border-[var(--border-strong)] bg-[var(--bg-surface)] px-3 py-1.5 text-[12.5px] font-medium text-[var(--text-secondary)] hover:border-[var(--accent-border)] hover:text-[var(--text-primary)]"
                >
                  校验进入视频生产
                  <ArrowRight className="h-3.5 w-3.5" />
                </button>
              </div>
            </div>

            {guardBanner && (
              <div
                role="alert"
                className="mx-6 mt-4 flex items-start gap-3 rounded-lg border border-[rgba(248,113,113,0.45)] bg-[var(--danger-surface)] px-4 py-3 text-[13px] text-[#fecaca]"
              >
                <ShieldAlert className="mt-0.5 h-4 w-4 shrink-0 text-[var(--danger)]" />
                <div>
                  <span className="font-semibold text-[var(--danger)]">工业硬门禁已阻断 [{guardBanner.code}]：</span>
                  <span>{guardBanner.message}</span>
                </div>
              </div>
            )}

            {/* Phase 3 Step 3.3 全局常驻预算熔断守卫条（80% 黄牌预警 / 100% 硬熔断） */}
            {budget && (budget.circuit_broken_100pct || budget.warning_80pct) && (
              <div
                role="alert"
                className={`mx-6 mt-4 flex flex-wrap items-center justify-between gap-3 rounded-xl border px-4 py-2.5 text-[12.5px] ${
                  budget.circuit_broken_100pct
                    ? "border-[rgba(248,113,113,0.55)] bg-[var(--danger-surface)] text-[#fecaca]"
                    : "border-[rgba(245,158,11,0.5)] bg-[var(--warn-surface)] text-amber-200"
                }`}
              >
                <div className="flex items-center gap-2">
                  {budget.circuit_broken_100pct ? (
                    <ShieldAlert className="h-4 w-4 shrink-0 text-[var(--danger)]" />
                  ) : (
                    <AlertTriangle className="h-4 w-4 shrink-0 text-[var(--warn)]" />
                  )}
                  <span>
                    {budget.circuit_broken_100pct
                      ? `预算硬熔断（${budget.usage_pct.toFixed(1)}% · 已耗 ${formatCny(budget.spent_cny)} / 红线 ${formatCny(budget.budget_cap_cny)}）：系统已物理阻断所有付费生图/配音/视频抽卡，需负责人填理由签字提额！`
                      : `预算 80% 黄牌预警（${budget.usage_pct.toFixed(1)}% · 剩余 ${formatCny(budget.remaining_cny)}）：请严控废片率并优先使用 720p Draft 与本地 4080 零云费管线。`}
                  </span>
                </div>
                <button
                  type="button"
                  onClick={() => onOpenRaiseBudgetModal(project)}
                  className="btn-mercury rounded-lg px-3 py-1 text-[12px] font-semibold"
                >
                  负责人签字提额放行
                </button>
              </div>
            )}

            {/* 大类内嵌子目栏（窄屏顶部横轨，宽屏左侧 148px 竖栏） + 单步结构化操作区 */}
            <div className="flex min-h-0 flex-1 flex-col xl:flex-row">
              <div className="flex gap-1.5 overflow-x-auto border-b border-[var(--border-subtle)] bg-[#0c0d10] px-4 py-2.5 xl:w-[148px] xl:shrink-0 xl:flex-col xl:border-b-0 xl:border-r xl:p-3">
                {activeStep.subItems.map((sub) => {
                  const subActive = activeSubId === sub.id;
                  return (
                    <button
                      key={sub.id}
                      type="button"
                      onClick={() => setActiveSubId(sub.id)}
                      className={`flex shrink-0 items-center justify-between rounded-lg px-3 py-2 text-left text-[13px] font-medium transition-colors ${
                        subActive
                          ? "bg-[var(--accent-surface)] text-[var(--accent-bright)]"
                          : "text-[var(--text-secondary)] hover:bg-[var(--bg-hover)] hover:text-[var(--text-primary)]"
                      }`}
                    >
                      <span className="truncate">{sub.label}</span>
                      {sub.phaseBadge && (
                        <span className="ml-1.5 text-[11px] text-[var(--text-muted)]">{sub.phaseBadge}</span>
                      )}
                    </button>
                  );
                })}
              </div>

              <div className="min-w-0 flex-1 overflow-y-auto p-5 xl:p-6">
                {/* STEP 01 子目实现 */}
                {activeStepId === "step1" && activeSubId === "drama_studio" && (
                  <DramaStudioPanel
                    project={project}
                    onOpenKeyVaultDrawer={onOpenKeyVaultDrawer}
                    onOpenDirector3D={onOpenDirector3D}
                    onJumpToExports={() => {
                      setActiveStepId("step6");
                      setActiveSubId("export");
                    }}
                    onRefreshAll={onRefreshAll}
                    onNotify={onNotify}
                  />
                )}
                {activeStepId === "step1" && activeSubId === "autopilot" && (
                  <AutopilotStudioPanel
                    project={project}
                    onOpenKeyVaultDrawer={onOpenKeyVaultDrawer}
                    onLockAnimaticAndProceed={async () => {
                      await api.lockAnimatic(project.id, true);
                      await onRefreshAll();
                      onNotify("已通过人工终审锁稿，正在进入 Step 5 视频工厂！", "ok");
                      setActiveStepId("step5");
                      setActiveSubId("takes");
                    }}
                    onJumpToHybridV3={() => {
                      setActiveStepId("step3");
                      setActiveSubId("hybrid_v3");
                    }}
                    onJumpToVideoFactory={() => {
                      setActiveStepId("step5");
                      setActiveSubId("takes");
                    }}
                    onRefreshAll={onRefreshAll}
                    onNotify={onNotify}
                  />
                )}
                {activeStepId === "step1" && activeSubId === "setup" && (
                  <form onSubmit={handleSaveProjectFields} className="max-w-2xl space-y-5">
                    <div>
                      <label className="mb-1.5 block text-[13px] font-medium text-[var(--text-secondary)]">
                        项目名称
                      </label>
                      <input
                        value={editTitle}
                        onChange={(e) => setEditTitle(e.target.value)}
                        className="w-full px-3.5 py-2"
                      />
                    </div>

                    <div className="grid grid-cols-1 gap-4 sm:grid-cols-3">
                      <div>
                        <label className="mb-1.5 block text-[13px] font-medium text-[var(--text-secondary)]">
                          主投平台
                        </label>
                        <select
                          value={editPlatform}
                          onChange={(e) => setEditPlatform(e.target.value as TargetPlatform)}
                          className="w-full px-3 py-2"
                        >
                          {(Object.keys(PLATFORM_LABELS) as TargetPlatform[]).map((p) => (
                            <option key={p} value={p}>
                              {PLATFORM_LABELS[p]}
                            </option>
                          ))}
                        </select>
                      </div>
                      <div>
                        <label className="mb-1.5 block text-[13px] font-medium text-[var(--text-secondary)]">
                          画幅比例
                        </label>
                        <select
                          value={editAspect}
                          onChange={(e) => setEditAspect(e.target.value as AspectRatio)}
                          className="w-full px-3 py-2"
                        >
                          {ASPECT_OPTIONS.map((a) => (
                            <option key={a} value={a}>
                              {a}
                            </option>
                          ))}
                        </select>
                      </div>
                      <div>
                        <label className="mb-1.5 block text-[13px] font-medium text-[var(--text-secondary)]">
                          目标时长（秒）
                        </label>
                        <input
                          type="number"
                          min={10}
                          max={300}
                          value={editDurationSec}
                          onChange={(e) => setEditDurationSec(Number(e.target.value))}
                          className="tabular w-full px-3 py-2"
                        />
                      </div>
                    </div>

                    <div>
                      <label className="mb-1.5 block text-[13px] font-medium text-[var(--text-secondary)]">
                        核心商业目标
                      </label>
                      <div className="flex flex-wrap gap-2">
                        {PROJECT_GOALS.map((g) => (
                          <button
                            key={g}
                            type="button"
                            onClick={() => setEditGoal(g)}
                            className={`rounded-lg border px-3 py-1.5 text-[13px] ${
                              editGoal === g
                                ? "border-[var(--accent-border)] bg-[var(--accent-surface)] font-medium text-[var(--accent-bright)]"
                                : "border-[var(--border-subtle)] bg-[var(--bg-surface)] text-[var(--text-secondary)]"
                            }`}
                          >
                            {g}
                          </button>
                        ))}
                      </div>
                    </div>

                    <div className="flex flex-wrap items-center justify-between gap-3 border-t border-[var(--border-subtle)] pt-4">
                      <div className="flex items-center gap-2">
                        {project.stage !== "ARCHIVED" && (
                          <button
                            type="button"
                            disabled={busy}
                            onClick={() => void handleTransition("ARCHIVED")}
                            className="inline-flex items-center gap-1.5 rounded-lg border border-[var(--border-strong)] px-3 py-1.5 text-[13px] text-[var(--text-secondary)] hover:text-[var(--text-primary)]"
                          >
                            <Archive className="h-3.5 w-3.5" />
                            归档
                          </button>
                        )}
                        <button
                          type="button"
                          disabled={busy}
                          onClick={() => void handleDeleteProject()}
                          className="inline-flex items-center gap-1.5 rounded-lg border border-[rgba(248,113,113,0.35)] px-3 py-1.5 text-[13px] text-[var(--danger)] hover:bg-[var(--danger-surface)]"
                        >
                          <Trash2 className="h-3.5 w-3.5" />
                          删除项目
                        </button>
                      </div>
                      <button
                        type="submit"
                        disabled={busy}
                        className="rounded-lg bg-[var(--accent)] px-4 py-2 text-[13px] font-semibold text-[var(--accent-ink)] hover:bg-[var(--accent-bright)]"
                      >
                        保存修改
                      </button>
                    </div>
                  </form>
                )}

                {activeStepId === "step1" && activeSubId === "blueprint_dag" && (
                  <BlueprintDagStudioPanel project={project} onNotify={onNotify} />
                )}

                {activeStepId === "step1" && activeSubId === "brief" && (
                  <form onSubmit={handleSaveProjectFields} className="max-w-2xl space-y-4">
                    <div>
                      <label className="mb-1.5 block text-[13px] font-medium text-[var(--text-secondary)]">
                        商业需求简报与不可妥协视觉红线
                      </label>
                      <textarea
                        rows={7}
                        value={editBrief}
                        onChange={(e) => setEditBrief(e.target.value)}
                        className="w-full px-3.5 py-2.5 leading-relaxed"
                      />
                    </div>
                    <div className="flex items-center justify-between text-[13px] text-[var(--text-muted)]">
                      <span>创作入口：{project.intake_source}</span>
                      <button
                        type="submit"
                        disabled={busy}
                        className="rounded-lg bg-[var(--accent)] px-4 py-2 text-[13px] font-semibold text-[var(--accent-ink)]"
                      >
                        保存需求简报
                      </button>
                    </div>
                  </form>
                )}

                {activeStepId === "step1" && activeSubId === "budget" && budget && (
                  <div className="max-w-4xl space-y-5">
                    <BudgetBreakerPanel
                      project={project}
                      costs={costs}
                      refreshNonce={detailRefreshNonce}
                      onOpenRaiseBudgetModal={onOpenRaiseBudgetModal}
                      onOpenAddCostModal={onOpenAddCostModal}
                      onOpenNewOrderModal={onOpenNewOrderModal}
                      onNotify={onNotify}
                    />

                    <div className="flex items-center justify-between">
                      <h3 className="text-[15px] font-semibold text-[var(--text-primary)]">
                        算力账本明细（{costs.length} 笔）
                      </h3>
                    </div>

                    <div className="divide-y divide-[var(--border-subtle)] rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)]">
                      {costs.length === 0 ? (
                        <div className="px-4 py-8 text-center text-[13px] text-[var(--text-muted)]">暂无记账</div>
                      ) : (
                        costs.map((c) => (
                          <div key={c.id} className="flex items-center justify-between px-4 py-3 text-[13.5px]">
                            <div>
                              <span className="font-medium text-[var(--text-primary)]">
                                {c.provider} / {c.model_name}
                              </span>
                              <span className="ml-2 text-[12.5px] text-[var(--text-muted)]">
                                {c.stage} · {c.usage_units} {c.unit_name}
                              </span>
                            </div>
                            <span className="tabular font-semibold text-[var(--text-primary)]">
                              {formatCny(c.amount_cny)}
                            </span>
                          </div>
                        ))
                      )}
                    </div>
                  </div>
                )}

                {activeStepId === "step1" && activeSubId === "ref" && (
                  <ReferenceAnalysisPanel
                    projectId={project.id}
                    media={media}
                    onOpenFileDrawer={onOpenFileDrawer}
                    onRefreshProjectData={loadProjectData}
                    onRefreshAll={onRefreshAll}
                    onNotify={onNotify}
                  />
                )}

                {/* STEP 02 资产圣经子目实现 */}
                {activeStepId === "step2" && activeSubId === "product" && (
                  <div className="max-w-3xl">
                    {renderBibleList(["product"], "尚未创建「产品主体锚定」圣经，建议上传白底多角度图并录入 OCR 必保商标文字。")}
                  </div>
                )}
                {activeStepId === "step2" && activeSubId === "brand" && (
                  <div className="max-w-3xl">
                    {renderBibleList(["brand_kit"], "尚未创建「企业 VI 与品牌规范」圣经（企业宣传片必填）。")}
                  </div>
                )}
                {activeStepId === "step2" && activeSubId === "cast" && (
                  <div className="max-w-3xl">
                    {renderBibleList(["character", "scene", "voice", "style_lut"], "尚未配置人物角色、场景、声纹或影调 LUT 圣经。")}
                  </div>
                )}
                {activeStepId === "step2" && activeSubId === "compliance" && compliance && (
                  <div className="max-w-3xl space-y-4">
                    <div className="flex flex-wrap items-center justify-between gap-4 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-5">
                      <div className="flex items-start gap-3">
                        {compliance.watermark_enforced ? (
                          <AlertTriangle className="mt-0.5 h-5 w-5 text-[var(--warn)]" />
                        ) : (
                          <CheckCircle2 className="mt-0.5 h-5 w-5 text-[var(--ok)]" />
                        )}
                        <div>
                          <div className="text-[15px] font-semibold text-[var(--text-primary)]">
                            {compliance.watermark_enforced
                              ? "水印门禁已触发：禁止导出无水印商用母版"
                              : "版权核验绿灯：允许导出商用无水印母版"}
                          </div>
                          <div className="mt-1 text-[13px] text-[var(--text-muted)]">
                            关联素材共 {compliance.total_referenced_media} 项，风险拦截{" "}
                            {compliance.blocked_items.length} 项
                          </div>
                        </div>
                      </div>
                      <button
                        type="button"
                        disabled={busy}
                        onClick={() => void handleRunAudit()}
                        className="inline-flex items-center gap-1.5 rounded-lg border border-[var(--border-strong)] px-3.5 py-2 text-[13px] text-[var(--text-primary)] hover:bg-[var(--bg-hover)]"
                      >
                        <RefreshCw className="h-3.5 w-3.5" />
                        异步掉盘巡检
                      </button>
                    </div>
                    {compliance.blocked_items.map((item) => (
                      <div
                        key={item.media_id}
                        className="flex items-center justify-between rounded-xl border border-[rgba(245,158,11,0.35)] bg-[var(--warn-surface)] px-4 py-3 text-[13px]"
                      >
                        <div>
                          <div className="font-medium text-[var(--text-primary)]">{item.original_name}</div>
                          <div className="text-[var(--warn)]">{item.reason}</div>
                        </div>
                        <button
                          type="button"
                          onClick={onNavigateMedia}
                          className="shrink-0 text-[var(--accent-bright)] hover:underline"
                        >
                          补录授权 →
                        </button>
                      </div>
                    ))}
                  </div>
                )}

                {/* STEP 03 分镜与音轨 → AIVS 3.0 创意混剪 / 脚本与广告法 / 配音与毫秒对齐 / 原子分镜表 */}
                {activeStepId === "step3" && activeSubId === "hybrid_v3" && (
                  <CreativeHybridStudioPanel
                    project={project}
                    onOpenFileDrawer={onOpenFileDrawer}
                    onOpenKeyVaultDrawer={onOpenKeyVaultDrawer}
                    onJumpToAudioLock={() => setActiveSubId("audio")}
                    onJumpToDelivery={() => {
                      setActiveStepId("step6");
                      setActiveSubId("timeline");
                    }}
                    onRefreshAll={onRefreshAll}
                    onNotify={onNotify}
                  />
                )}
                {activeStepId === "step3" && activeSubId === "script" && (
                  <CreativeScriptPanel
                    project={project}
                    onJumpToLinter={() => {
                      setActiveStepId("step4");
                      setActiveSubId("linter");
                    }}
                    onRefreshProjectData={loadProjectData}
                    onRefreshAll={onRefreshAll}
                    onNotify={onNotify}
                  />
                )}
                {activeStepId === "step3" && activeSubId === "audio" && (
                  <AudioLockPanel
                    project={project}
                    media={media}
                    onOpenFileDrawer={onOpenFileDrawer}
                    onJumpToShots={() => setActiveSubId("shots")}
                    onRefreshProjectData={loadProjectData}
                    onRefreshAll={onRefreshAll}
                    onNotify={onNotify}
                  />
                )}
                {activeStepId === "step3" && activeSubId === "shots" && (
                  <AtomicShotEditorPanel project={project} onNotify={onNotify} />
                )}

                {/* STEP 04 Animatic 动态预演渲染、安全区遮罩播放器与签字锁稿门禁（Phase 2 Step 2.5） */}
                {activeStepId === "step4" && (activeSubId === "gate" || activeSubId === "safezone") && (
                  <AnimaticStudioPanel
                    project={project}
                    mode={activeSubId}
                    onToggleAnimatic={handleToggleAnimatic}
                    onTransitionStage={handleTransition}
                    onRefreshProjectData={loadProjectData}
                    onRefreshAll={onRefreshAll}
                    onNotify={onNotify}
                  />
                )}

                {/* STEP 04 可拍性 10 条规则与四模型方言编译器（Phase 2 Step 2.3） */}
                {activeStepId === "step4" && activeSubId === "linter" && (
                  <ShootabilityLinterPanel
                    project={project}
                    onRefreshProjectData={loadProjectData}
                    onNotify={onNotify}
                  />
                )}

                {/* STEP 05 多路由视频工厂 Multi-Take 抽卡池 & 首尾帧锚定（Phase 3 Step 3.2） */}
                {activeStepId === "step5" && (activeSubId === "takes" || activeSubId === "frames") && (
                  <VideoFactoryPanel
                    project={project}
                    media={media}
                    mode={activeSubId === "frames" ? "frames" : "takes"}
                    onToggleAnimatic={handleToggleAnimatic}
                    onRefreshProjectData={loadProjectData}
                    onRefreshAll={onRefreshAll}
                    onNotify={onNotify}
                  />
                )}

                {/* STEP 05 RTX 4080 显存仲裁器与 ComfyUI 无头棚拍重打光（Phase 3 Step 3.1） */}
                {activeStepId === "step5" && activeSubId === "vram_comfy" && (
                  <VramComfyStudioPanel
                    project={project}
                    media={media}
                    onRefreshAll={onRefreshAll}
                    onNotify={onNotify}
                  />
                )}

                {/* STEP 05 本地 RTX 4080 电影级 4K/60fps/LUT 升格工厂（Phase 3 Step 3.4 收官） */}
                {activeStepId === "step5" && activeSubId === "upscale" && (
                  <Upscale4080Panel
                    project={project}
                    onJumpToTakes={() => setActiveSubId("takes")}
                    onRefreshAll={onRefreshAll}
                    onNotify={onNotify}
                  />
                )}

                {/* STEP 06 6 轨声明式 Timeline IR 与三轨 -14 LUFS 母带混音器（Phase 4 Step 4.1） */}
                {activeStepId === "step6" && activeSubId === "timeline" && (
                  <TimelineMixerPanel
                    project={project}
                    onRefreshAll={onRefreshAll}
                    onNotify={onNotify}
                  />
                )}

                {/* STEP 06 商业动效包装与 RTX 4080 NVENC 多比例母版渲染（Phase 4 Step 4.2） */}
                {activeStepId === "step6" && activeSubId === "masters" && (
                  <MasterPackagingPanel
                    project={project}
                    onRefreshAll={onRefreshAll}
                    onNotify={onNotify}
                  />
                )}

                {/* STEP 06 剪映专业版草稿 & OTIO / FCPXML 双轨导出器（Phase 4 Step 4.3） */}
                {activeStepId === "step6" && activeSubId === "export" && (
                  <DualExportPanel project={project} onNotify={onNotify} />
                )}

                {/* STEP 06 双层自动质检门禁 + 单镜局部返工补丁（Phase 4 Step 4.4 收官） */}
                {activeStepId === "step6" && activeSubId === "qc" && (
                  <DualLayerQcPanel
                    project={project}
                    onJumpToVideoFactory={() => {
                      setActiveStepId("step5");
                      setActiveSubId("takes");
                    }}
                    onNotify={onNotify}
                  />
                )}

                {/* STEP 06 外部轻量 Frame.io 客户帧级审片门户（Phase 5 Step 5.2） */}
                {activeStepId === "step6" && activeSubId === "review" && (
                  <ClientReviewPortalPanel
                    project={project}
                    onJumpToVideoFactory={() => {
                      setActiveStepId("step5");
                      setActiveSubId("takes");
                    }}
                    onNotify={onNotify}
                  />
                )}

                {/* 兜底标准化接口位 */}
                {!(
                  activeStepId === "step1" ||
                  activeStepId === "step2" ||
                  activeStepId === "step3" ||
                  activeStepId === "step4" ||
                  activeStepId === "step5" ||
                  activeStepId === "step6"
                ) && (
                  <div className="max-w-3xl space-y-5">
                    <div className="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-5">
                      <div className="flex items-center justify-between gap-2">
                        <span className="text-[16px] font-semibold text-[var(--text-primary)]">
                          {activeStep.subItems.find((s) => s.id === activeSubId)?.label || activeStep.title} · 标准接口位
                        </span>
                        <span className="rounded-full border border-[var(--accent-border)] bg-[var(--accent-surface)] px-2.5 py-0.5 text-[12px] font-medium text-[var(--accent-bright)]">
                          {activeStep.statusLabel}
                        </span>
                      </div>
                      <p className="mt-2.5 text-[14px] leading-relaxed text-[var(--text-secondary)]">
                        {activeStep.contractSummary}
                      </p>

                      <div className="mt-5 grid grid-cols-1 gap-4 sm:grid-cols-2">
                        <div className="rounded-lg border border-[var(--border-subtle)] bg-[#0c0d10] p-4">
                          <div className="text-[12.5px] font-semibold text-[var(--accent)]">上游标准输入</div>
                          <ul className="mt-2 space-y-1.5 text-[13px] text-[var(--text-secondary)]">
                            {activeStep.inputs.map((x) => (
                              <li key={x}>• {x}</li>
                            ))}
                          </ul>
                        </div>
                        <div className="rounded-lg border border-[var(--border-subtle)] bg-[#0c0d10] p-4">
                          <div className="text-[12.5px] font-semibold text-[var(--ok)]">本步交付契约</div>
                          <ul className="mt-2 space-y-1.5 text-[13px] text-[var(--text-secondary)]">
                            {activeStep.outputs.map((x) => (
                              <li key={x}>• {x}</li>
                            ))}
                          </ul>
                        </div>
                      </div>

                      <div className="mt-4 border-t border-[var(--border-subtle)] pt-3 text-[12.5px] text-[var(--text-muted)]">
                        预留后端契约槽位：<code className="text-[var(--accent-bright)]">{activeStep.apiSlot}</code>
                      </div>
                    </div>
                  </div>
                )}
              </div>
            </div>
          </main>

          {/* 右栏 256-304px：LOX 级三标签助手舱（智能体 / 问题与门禁 / 文件调用） */}
          {rightOpen && (
            <aside className="flex shrink-0 flex-col border-t border-[var(--border-subtle)] bg-[var(--bg-rail)] lg:w-[256px] xl:w-[300px] lg:border-l lg:border-t-0">
              <div className="grid grid-cols-3 border-b border-[var(--border-subtle)] text-[13px]">
                {[
                  { id: "agent" as const, label: "智能体" },
                  {
                    id: "issues" as const,
                    label: `门禁 (${gateChecks.filter((g) => g.state !== "met").length})`,
                  },
                  {
                    id: "files" as const,
                    label: `文件 (${projectMedia.length})`,
                  },
                ].map((t) => (
                  <button
                    key={t.id}
                    type="button"
                    onClick={() => setRightTab(t.id)}
                    className={`border-b-2 py-3 font-medium transition-colors ${
                      rightTab === t.id
                        ? "border-[var(--accent)] text-[var(--accent-bright)]"
                        : "border-transparent text-[var(--text-muted)] hover:text-[var(--text-primary)]"
                    }`}
                  >
                    {t.label}
                  </button>
                ))}
              </div>

              {rightTab === "agent" && (
                <div className="flex flex-1 flex-col justify-between p-4">
                  <div className="space-y-4">
                    <div className="rounded-lg border border-[var(--accent-border)] bg-[var(--accent-surface)] px-3 py-2 text-[12px] text-[var(--accent-bright)]">
                      <div className="font-medium">
                        {activeStep.index} · {activeStep.title}（仅装载本步上下文）
                      </div>
                      <div className="mt-0.5 text-[var(--text-secondary)]">
                        智能体只提结构化修改建议，确认后写入新修订，绝不绕过人工锁。
                      </div>
                    </div>

                    <div>
                      <div className="mb-2 flex items-center gap-1.5 text-[12px] font-medium text-[var(--text-muted)]">
                        <Sparkles className="h-3.5 w-3.5 text-[var(--accent)]" />
                        本步专属专家技能
                      </div>
                      <div className="flex flex-wrap gap-1.5">
                        {activeStep.agentSkills.map((sk) => (
                          <button
                            key={sk}
                            type="button"
                            onClick={() => runLocalSkillPreview(sk)}
                            className="rounded-md border border-[var(--border-strong)] bg-[var(--bg-surface)] px-2.5 py-1 text-[12px] text-[var(--text-secondary)] hover:border-[var(--accent-border)] hover:text-[var(--accent-bright)]"
                          >
                            {sk}
                          </button>
                        ))}
                      </div>
                    </div>

                    <div className="space-y-2">
                      {agentNotes.map((n, i) => (
                        <div
                          key={`${n.title}-${i}`}
                          className="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-3 text-[12.5px]"
                        >
                          <div className="font-semibold text-[var(--accent-bright)]">{n.title}</div>
                          <p className="mt-1 leading-relaxed text-[var(--text-secondary)]">{n.body}</p>
                        </div>
                      ))}
                    </div>
                  </div>

                  <form
                    onSubmit={(e) => {
                      e.preventDefault();
                      if (!agentPrompt.trim()) return;
                      runLocalSkillPreview(agentPrompt.trim());
                      setAgentPrompt("");
                    }}
                    className="mt-4 border-t border-[var(--border-subtle)] pt-3"
                  >
                    <input
                      value={agentPrompt}
                      onChange={(e) => setAgentPrompt(e.target.value)}
                      placeholder={`就「${activeStep.title}」提问或下达建议...`}
                      className="w-full px-3 py-2 text-[13px]"
                    />
                  </form>
                </div>
              )}

              {rightTab === "issues" && (
                <div className="space-y-2.5 p-4">
                  {gateChecks.map((g) => (
                    <div
                      key={g.title}
                      className="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-3 text-[12.5px]"
                    >
                      <div className="flex items-center justify-between gap-2">
                        <span className="font-medium text-[var(--text-primary)]">{g.title}</span>
                        <span
                          className={
                            g.state === "met"
                              ? "text-[var(--ok)]"
                              : g.state === "violated"
                                ? "text-[var(--danger)]"
                                : "text-[var(--warn)]"
                          }
                        >
                          {g.state === "met" ? "已满足" : g.state === "violated" ? "阻塞中" : "未核验"}
                        </span>
                      </div>
                      <p className="mt-1 leading-relaxed text-[var(--text-muted)]">{g.detail}</p>
                      {g.actionLabel && g.onAction && (
                        <button
                          type="button"
                          onClick={g.onAction}
                          className="mt-2 text-[12px] font-medium text-[var(--accent)] hover:underline"
                        >
                          {g.actionLabel} →
                        </button>
                      )}
                    </div>
                  ))}
                </div>
              )}

              {rightTab === "files" && (
                <div className="flex flex-1 flex-col p-4">
                  <button
                    type="button"
                    onClick={onOpenFileDrawer}
                    className="mb-2.5 inline-flex w-full items-center justify-center gap-1.5 rounded-lg border border-[var(--accent-border)] bg-[var(--accent-surface)] py-2 text-[12.5px] font-medium text-[var(--accent-bright)]"
                  >
                    <Plus className="h-3.5 w-3.5" />
                    存入新文件 / 零拷贝挂载
                  </button>
                  <div className="mb-2.5 grid grid-cols-2 gap-1 rounded-lg border border-[var(--border-subtle)] bg-[#0b0c0e] p-0.5 text-[11.5px]">
                    <button
                      type="button"
                      onClick={() => setFilesScope("project")}
                      className={`rounded-md py-1 font-medium transition-colors ${
                        filesScope === "project"
                          ? "bg-[var(--accent-surface)] text-[var(--accent-bright)]"
                          : "text-[var(--text-muted)] hover:text-[var(--text-primary)]"
                      }`}
                    >
                      本项目 ({projectMedia.length})
                    </button>
                    <button
                      type="button"
                      onClick={() => setFilesScope("all")}
                      className={`rounded-md py-1 font-medium transition-colors ${
                        filesScope === "all"
                          ? "bg-[var(--accent-surface)] text-[var(--accent-bright)]"
                          : "text-[var(--text-muted)] hover:text-[var(--text-primary)]"
                      }`}
                    >
                      全库 ({media.length})
                    </button>
                  </div>
                  <div className="flex-1 space-y-2 overflow-y-auto">
                    {visibleRightMedia.length === 0 ? (
                      <div className="rounded-lg border border-dashed border-[var(--border-subtle)] p-3 text-center text-[12px] text-[var(--text-muted)]">
                        当前项目暂无已关联文件，可点击上方挂载或切换至「全库」调用。
                      </div>
                    ) : (
                      visibleRightMedia.map((m) => (
                        <div
                          key={m.id}
                          className="flex items-center justify-between gap-2 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-2 text-[12.5px]"
                        >
                          <div className="min-w-0">
                            <div className="truncate font-medium text-[var(--text-primary)]">{m.original_name}</div>
                            <div className="tabular text-[11.5px] text-[var(--text-muted)]">
                              {formatBytes(m.size_bytes)} · {LICENSE_LABELS[m.license_status].slice(0, 4)}
                            </div>
                          </div>
                          <button
                            type="button"
                            onClick={() => {
                              navigator.clipboard?.writeText(m.id).catch(() => {});
                              onNotify(`已复制素材 ID「${m.original_name}」`, "info");
                            }}
                            className="shrink-0 rounded border border-[var(--border-strong)] p-1.5 text-[var(--text-muted)] hover:border-[var(--accent)] hover:text-[var(--accent-bright)]"
                            title="复制素材 ID 调用"
                          >
                            <Copy className="h-3 w-3" />
                          </button>
                        </div>
                      ))
                    )}
                  </div>
                </div>
              )}
            </aside>
          )}
        </div>
      )}
    </div>
  );
}
