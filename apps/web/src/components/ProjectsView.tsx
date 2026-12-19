"use client";

import { useCallback, useEffect, useState } from "react";
import {
  AlertTriangle,
  Archive,
  ArrowLeft,
  CheckCircle2,
  Lock,
  Plus,
  RefreshCw,
  Search,
  ShieldAlert,
  ShieldCheck,
  Trash2,
  Unlock,
  Wallet,
} from "lucide-react";
import { ApiClientError, api, mediaAbsoluteUrl } from "@/lib/api";
import {
  BIBLE_TYPE_LABELS,
  BLUEPRINT_META,
  LICENSE_LABELS,
  PLATFORM_LABELS,
  STAGE_LABELS,
  STAGE_SEQUENCE,
  formatCny,
} from "@/lib/labels";
import type {
  BibleAssetItem,
  BlueprintType,
  BudgetSnapshot,
  ComplianceGate,
  CostLedgerItem,
  MediaFileItem,
  ProjectItem,
  ProjectStage,
} from "@/lib/types";

interface ProjectsViewProps {
  projects: ProjectItem[];
  media: MediaFileItem[];
  selectedProjectId: string | null;
  onSelectProject: (id: string | null) => void;
  onOpenNewProjectModal: (bp?: BlueprintType) => void;
  onOpenNewBibleModal: (projectId: string) => void;
  onOpenAddCostModal: (projectId: string, stage: ProjectStage) => void;
  onOpenRaiseBudgetModal: (project: ProjectItem) => void;
  onRefreshAll: () => Promise<void>;
  onNotify: (msg: string, tone?: "info" | "ok" | "error") => void;
  onNavigateMedia: () => void;
  onNavigateJobs: () => void;
  detailRefreshNonce: number;
}

export function ProjectsView({
  projects,
  media,
  selectedProjectId,
  onSelectProject,
  onOpenNewProjectModal,
  onOpenNewBibleModal,
  onOpenAddCostModal,
  onOpenRaiseBudgetModal,
  onRefreshAll,
  onNotify,
  onNavigateMedia,
  onNavigateJobs,
  detailRefreshNonce,
}: ProjectsViewProps) {
  const [searchText, setSearchText] = useState("");
  const [blueprintFilter, setBlueprintFilter] = useState<string>("");
  const [stageFilter, setStageFilter] = useState<string>("");
  const [includeArchived, setIncludeArchived] = useState(false);
  const [archivedProjects, setArchivedProjects] = useState<ProjectItem[] | null>(null);

  // 详情页状态
  const [detailTab, setDetailTab] = useState<"bible" | "compliance" | "budget">("bible");
  const [bibleAssets, setBibleAssets] = useState<BibleAssetItem[]>([]);
  const [budget, setBudget] = useState<BudgetSnapshot | null>(null);
  const [costs, setCosts] = useState<CostLedgerItem[]>([]);
  const [compliance, setCompliance] = useState<ComplianceGate | null>(null);
  const [guardBanner, setGuardBanner] = useState<{ code: string; message: string } | null>(null);
  const [busyAction, setBusyAction] = useState(false);

  useEffect(() => {
    if (!includeArchived) {
      setArchivedProjects(null);
      return;
    }
    api
      .listProjects({ include_archived: true })
      .then(setArchivedProjects)
      .catch(() => setArchivedProjects(null));
  }, [includeArchived, projects]);

  const effectiveProjects = includeArchived && archivedProjects ? archivedProjects : projects;
  const selectedProject = selectedProjectId
    ? effectiveProjects.find((p) => p.id === selectedProjectId) || null
    : null;

  const loadDetail = useCallback(async (pid: string) => {
    try {
      const [bAssets, bSnap, cList, compGate] = await Promise.all([
        api.listProjectBible(pid),
        api.getBudget(pid),
        api.listCosts(pid),
        api.getComplianceGate(pid),
      ]);
      setBibleAssets(bAssets);
      setBudget(bSnap);
      setCosts(cList);
      setCompliance(compGate);
    } catch (err) {
      onNotify(err instanceof Error ? err.message : "加载项目详情失败", "error");
    }
  }, [onNotify]);

  useEffect(() => {
    if (selectedProjectId) {
      setGuardBanner(null);
      void loadDetail(selectedProjectId);
    }
  }, [selectedProjectId, loadDetail, detailRefreshNonce]);

  const handleTransition = async (target: ProjectStage) => {
    if (!selectedProject) return;
    setBusyAction(true);
    setGuardBanner(null);
    try {
      const res = await api.transitionProject(selectedProject.id, target);
      await onRefreshAll();
      await loadDetail(selectedProject.id);
      const revNote = res.revision_incremented ? "（已登记 1 轮商业改稿）" : "";
      onNotify(`项目阶段已推进至「${STAGE_LABELS[target]}」${revNote}`, "ok");
    } catch (err) {
      if (err instanceof ApiClientError) {
        setGuardBanner({ code: err.code, message: err.message });
        onNotify(`硬门禁拦截 [${err.code}]：${err.message}`, "error");
      } else {
        onNotify(err instanceof Error ? err.message : "流转失败", "error");
      }
    } finally {
      setBusyAction(false);
    }
  };

  const handleToggleAnimaticLock = async () => {
    if (!selectedProject) return;
    setBusyAction(true);
    setGuardBanner(null);
    try {
      const next = !selectedProject.animatic_locked;
      await api.lockAnimatic(selectedProject.id, next);
      await onRefreshAll();
      onNotify(next ? "动态故事板预演已锁定，可进入视频工厂" : "已解锁动态预演", "ok");
    } catch (err) {
      if (err instanceof ApiClientError) {
        setGuardBanner({ code: err.code, message: err.message });
        onNotify(err.message, "error");
      }
    } finally {
      setBusyAction(false);
    }
  };

  const handleToggleBibleLock = async (asset: BibleAssetItem) => {
    setBusyAction(true);
    try {
      await api.updateBibleAsset(asset.id, { locked: !asset.locked });
      if (selectedProject) await loadDetail(selectedProject.id);
      onNotify(asset.locked ? `已解锁圣经资产「${asset.name}」` : `已锁定圣经资产「${asset.name}」`, "ok");
    } catch (err) {
      onNotify(err instanceof Error ? err.message : "更新圣经状态失败", "error");
    } finally {
      setBusyAction(false);
    }
  };

  const handleDeleteBible = async (asset: BibleAssetItem) => {
    setBusyAction(true);
    try {
      await api.deleteBibleAsset(asset.id);
      if (selectedProject) await loadDetail(selectedProject.id);
      onNotify(`已删除圣经资产「${asset.name}」`, "info");
    } catch (err) {
      onNotify(err instanceof Error ? err.message : "删除失败", "error");
    } finally {
      setBusyAction(false);
    }
  };

  const handleRunComplianceAudit = async () => {
    if (!selectedProject) return;
    setBusyAction(true);
    try {
      await api.submitJob({
        job_type: "project_compliance_audit",
        project_id: selectedProject.id,
        payload: { project_id: selectedProject.id },
      });
      onNotify("已提交异步深度合规与掉盘巡检任务，可在任务中心查看实时进度", "ok");
      onNavigateJobs();
    } catch (err) {
      onNotify(err instanceof Error ? err.message : "提交巡检失败", "error");
    } finally {
      setBusyAction(false);
    }
  };

  const handleDeleteProject = async () => {
    if (!selectedProject) return;
    setBusyAction(true);
    try {
      await api.deleteProject(selectedProject.id);
      onSelectProject(null);
      await onRefreshAll();
      onNotify(`已删除项目「${selectedProject.title}」`, "info");
    } catch (err) {
      onNotify(err instanceof Error ? err.message : "删除项目失败", "error");
    } finally {
      setBusyAction(false);
    }
  };

  // ---------------- 项目制片详情视图 ----------------
  if (selectedProject) {
    const currentStageIdx = STAGE_SEQUENCE.indexOf(selectedProject.stage);
    const mediaMap = new Map(media.map((m) => [m.id, m]));

    return (
      <div className="space-y-6">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <button
            type="button"
            onClick={() => onSelectProject(null)}
            className="inline-flex items-center gap-2 text-[14px] font-medium text-[var(--text-secondary)] transition-colors hover:text-[var(--text-primary)]"
          >
            <ArrowLeft className="h-4 w-4" />
            返回项目列表
          </button>

          <div className="flex flex-wrap items-center gap-2.5">
            {selectedProject.stage !== "ARCHIVED" && (
              <button
                type="button"
                disabled={busyAction}
                onClick={() => void handleTransition("ARCHIVED")}
                className="inline-flex items-center gap-1.5 rounded-lg border border-[var(--border-strong)] bg-[var(--bg-surface)] px-3 py-2 text-[13px] font-medium text-[var(--text-secondary)] transition-colors hover:bg-[var(--bg-hover)] hover:text-[var(--text-primary)]"
              >
                <Archive className="h-4 w-4" />
                归档项目
              </button>
            )}
            <button
              type="button"
              disabled={busyAction}
              onClick={() => void handleDeleteProject()}
              className="inline-flex items-center gap-1.5 rounded-lg border border-[rgba(248,113,113,0.35)] bg-[var(--danger-surface)] px-3 py-2 text-[13px] font-medium text-[var(--danger)] transition-colors hover:bg-[rgba(248,113,113,0.2)]"
            >
              <Trash2 className="h-4 w-4" />
              删除
            </button>
          </div>
        </div>

        {/* 项目核心标题与关键制片参数 */}
        <div className="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-6">
          <div className="flex flex-wrap items-start justify-between gap-4">
            <div className="max-w-3xl">
              <h1 className="text-[24px] font-semibold tracking-[-0.02em] text-[var(--text-primary)]">
                {selectedProject.title}
              </h1>
              <p className="mt-2 text-[14px] text-[var(--text-secondary)]">{selectedProject.brief_text}</p>
              <div className="tabular mt-3 flex flex-wrap items-center gap-x-5 gap-y-1 text-[13px] text-[var(--text-muted)]">
                <span>蓝图：{BLUEPRINT_META[selectedProject.blueprint_type].name}</span>
                <span>平台：{PLATFORM_LABELS[selectedProject.target_platform]}</span>
                <span>画幅：{selectedProject.aspect_ratio}</span>
                <span>目标时长：{(selectedProject.target_duration_ms / 1000).toFixed(0)} 秒</span>
                <span>
                  改稿轮次：{selectedProject.revision_count} / {selectedProject.max_free_revisions} 轮
                </span>
              </div>
            </div>

            <div className="flex flex-col items-end gap-2">
              <button
                type="button"
                disabled={busyAction}
                onClick={() => void handleToggleAnimaticLock()}
                className={`inline-flex items-center gap-2 rounded-lg px-3.5 py-2 text-[13px] font-semibold transition-colors ${
                  selectedProject.animatic_locked
                    ? "border border-[rgba(52,211,153,0.4)] bg-[var(--ok-surface)] text-[var(--ok)]"
                    : "border border-[var(--accent-border)] bg-[var(--accent-surface)] text-[var(--accent-bright)] hover:bg-[rgba(229,169,82,0.2)]"
                }`}
              >
                {selectedProject.animatic_locked ? <Lock className="h-4 w-4" /> : <Unlock className="h-4 w-4" />}
                {selectedProject.animatic_locked ? "动态预演已锁定" : "锁定动态预演（Animatic）"}
              </button>
              <span className="text-[13px] text-[var(--text-muted)]">
                当前阶段：{STAGE_LABELS[selectedProject.stage]}
              </span>
            </div>
          </div>

          {/* 工业状态机流转轨 */}
          <div className="mt-6 border-t border-[var(--border-subtle)] pt-5">
            <div className="mb-3 flex items-center justify-between">
              <span className="text-[13px] font-medium text-[var(--text-secondary)]">
                受工业定律保护的状态机流转轨（点击目标阶段实时触发后端守卫校验）
              </span>
            </div>
            <div className="grid grid-cols-3 gap-2 sm:grid-cols-5 lg:grid-cols-9">
              {STAGE_SEQUENCE.map((st, idx) => {
                const isCurrent = selectedProject.stage === st;
                const isPast = currentStageIdx > idx;
                return (
                  <button
                    key={st}
                    type="button"
                    disabled={busyAction || isCurrent}
                    onClick={() => void handleTransition(st)}
                    className={`rounded-lg border px-2.5 py-2 text-left text-[13px] transition-colors ${
                      isCurrent
                        ? "border-[var(--accent)] bg-[var(--accent-surface)] font-semibold text-[var(--accent-bright)]"
                        : isPast
                          ? "border-[rgba(52,211,153,0.3)] bg-[var(--ok-surface)] text-[var(--ok)] hover:border-[var(--ok)]"
                          : "border-[var(--border-subtle)] bg-[var(--bg-elevated)] text-[var(--text-secondary)] hover:border-[var(--border-strong)] hover:text-[var(--text-primary)]"
                    }`}
                  >
                    <div className="truncate">{STAGE_LABELS[st]}</div>
                  </button>
                );
              })}
            </div>

            {guardBanner && (
              <div
                role="alert"
                className="mt-4 flex items-start gap-3 rounded-lg border border-[rgba(248,113,113,0.45)] bg-[var(--danger-surface)] px-4 py-3 text-[13px] text-[#fecaca]"
              >
                <ShieldAlert className="mt-0.5 h-4 w-4 shrink-0 text-[var(--danger)]" />
                <div>
                  <div className="font-semibold text-[var(--danger)]">工业硬门禁已阻断 [{guardBanner.code}]</div>
                  <div className="mt-0.5">{guardBanner.message}</div>
                </div>
              </div>
            )}
          </div>
        </div>

        {/* 三大核心制片分栏 */}
        <div className="border-b border-[var(--border-subtle)]">
          <div className="flex gap-6">
            {[
              { id: "bible" as const, label: `视觉与品牌圣经 (${bibleAssets.length})` },
              {
                id: "compliance" as const,
                label: `物理版权水印门禁 (${compliance?.watermark_enforced ? "已拦截" : "绿灯"})`,
              },
              {
                id: "budget" as const,
                label: `算力预算与账本 (${budget ? `${budget.usage_pct}%` : "0%"})`,
              },
            ].map((t) => (
              <button
                key={t.id}
                type="button"
                onClick={() => setDetailTab(t.id)}
                className={`border-b-2 pb-3 text-[14px] font-medium transition-colors ${
                  detailTab === t.id
                    ? "border-[var(--accent)] text-[var(--accent-bright)]"
                    : "border-transparent text-[var(--text-muted)] hover:text-[var(--text-primary)]"
                }`}
              >
                {t.label}
              </button>
            ))}
          </div>
        </div>

        {/* Tab 1: 圣经资产 */}
        {detailTab === "bible" && (
          <section className="space-y-4">
            <div className="flex flex-wrap items-center justify-between gap-3">
              <div>
                <h2 className="text-[18px] font-semibold text-[var(--text-primary)]">
                  产品主体与企业品牌圣经（Asset-First）
                </h2>
                <p className="text-[13px] text-[var(--text-muted)]">
                  锁定产品多角度锚定图与 OCR 必保文字，防止下游视频生成出现瓶身畸变或商标乱码。
                </p>
              </div>
              <button
                type="button"
                onClick={() => onOpenNewBibleModal(selectedProject.id)}
                className="inline-flex items-center gap-2 rounded-lg bg-[var(--accent)] px-3.5 py-2 text-[14px] font-semibold text-[var(--accent-ink)] transition-colors hover:bg-[var(--accent-bright)]"
              >
                <Plus className="h-4 w-4" />
                新增圣经资产
              </button>
            </div>

            {bibleAssets.length === 0 ? (
              <div className="rounded-xl border border-dashed border-[var(--border-strong)] bg-[var(--bg-surface)] px-6 py-10 text-center">
                <p className="text-[14px] font-medium text-[var(--text-primary)]">
                  尚未配置圣经资产
                </p>
                <p className="mt-1 text-[13px] text-[var(--text-muted)]">
                  商业产品广告 / 企业宣传片须先锁定至少 1 项「产品主体锚定」或「企业 VI 与品牌规范」才可进入圣经锁定阶段。
                </p>
              </div>
            ) : (
              <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
                {bibleAssets.map((asset) => (
                  <div
                    key={asset.id}
                    className="flex flex-col justify-between rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-5"
                  >
                    <div>
                      <div className="flex items-start justify-between gap-3">
                        <div>
                          <div className="text-[16px] font-semibold text-[var(--text-primary)]">{asset.name}</div>
                          <div className="mt-0.5 text-[13px] text-[var(--text-muted)]">
                            {BIBLE_TYPE_LABELS[asset.asset_type]}
                            {asset.series_id && !asset.project_id ? " · 继承自集团品牌系列" : ""}
                          </div>
                        </div>
                        <button
                          type="button"
                          disabled={busyAction}
                          onClick={() => void handleToggleBibleLock(asset)}
                          className={`inline-flex items-center gap-1.5 rounded-md border px-2.5 py-1 text-[13px] font-medium transition-colors ${
                            asset.locked
                              ? "border-[rgba(52,211,153,0.4)] bg-[var(--ok-surface)] text-[var(--ok)]"
                              : "border-[var(--border-strong)] bg-[var(--bg-elevated)] text-[var(--text-secondary)] hover:text-[var(--text-primary)]"
                          }`}
                        >
                          {asset.locked ? <Lock className="h-3.5 w-3.5" /> : <Unlock className="h-3.5 w-3.5" />}
                          {asset.locked ? "已锁定" : "点击锁定"}
                        </button>
                      </div>

                      <p className="mt-3 text-[14px] leading-relaxed text-[var(--text-secondary)]">
                        {asset.canonical_prompt}
                      </p>

                      {asset.ocr_required_texts.length > 0 && (
                        <div className="mt-3 border-t border-[var(--border-subtle)] pt-3">
                          <div className="text-[13px] text-[var(--text-muted)]">OCR 必须零乱码保留文字：</div>
                          <div className="mt-1.5 flex flex-wrap gap-2">
                            {asset.ocr_required_texts.map((txt) => (
                              <span
                                key={txt}
                                className="rounded border border-[var(--accent-border)] bg-[var(--accent-surface)] px-2 py-0.5 text-[13px] font-medium text-[var(--accent-bright)]"
                              >
                                {txt}
                              </span>
                            ))}
                          </div>
                        </div>
                      )}

                      {asset.anchor_media_ids.length > 0 && (
                        <div className="mt-3 border-t border-[var(--border-subtle)] pt-3">
                          <div className="mb-2 text-[13px] text-[var(--text-muted)]">
                            已绑定锚定参考素材（{asset.anchor_media_ids.length} 项）
                          </div>
                          <div className="flex flex-wrap gap-2">
                            {asset.anchor_media_ids.map((mid) => {
                              const mf = mediaMap.get(mid);
                              const thumb = mf?.thumbnail_url ? mediaAbsoluteUrl(mf.thumbnail_url) : null;
                              return (
                                <div
                                  key={mid}
                                  className="flex items-center gap-2 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-elevated)] px-2.5 py-1.5 text-[13px]"
                                >
                                  {thumb && (
                                    <img
                                      src={thumb}
                                      alt={mf?.original_name || mid}
                                      className="h-7 w-7 rounded object-cover"
                                    />
                                  )}
                                  <span className="max-w-[160px] truncate text-[var(--text-primary)]">
                                    {mf?.original_name || mid.slice(0, 8)}
                                  </span>
                                </div>
                              );
                            })}
                          </div>
                        </div>
                      )}
                    </div>

                    <div className="mt-4 flex justify-end border-t border-[var(--border-subtle)] pt-3">
                      <button
                        type="button"
                        disabled={busyAction}
                        onClick={() => void handleDeleteBible(asset)}
                        className="text-[13px] text-[var(--text-muted)] transition-colors hover:text-[var(--danger)]"
                      >
                        移除资产
                      </button>
                    </div>
                  </div>
                ))}
              </div>
            )}
          </section>
        )}

        {/* Tab 2: 物理版权水印门禁 */}
        {detailTab === "compliance" && compliance && (
          <section className="space-y-4">
            <div className="flex flex-wrap items-center justify-between gap-4 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-5">
              <div className="flex items-start gap-3">
                {compliance.watermark_enforced ? (
                  <AlertTriangle className="mt-0.5 h-5 w-5 shrink-0 text-[var(--warn)]" />
                ) : (
                  <CheckCircle2 className="mt-0.5 h-5 w-5 shrink-0 text-[var(--ok)]" />
                )}
                <div>
                  <h2 className="text-[17px] font-semibold text-[var(--text-primary)]">
                    {compliance.watermark_enforced
                      ? "版权硬门禁已激活：禁止导出无水印商用母版"
                      : "版权合规绿灯：允许导出无水印商用母版"}
                  </h2>
                  <p className="mt-1 text-[13px] text-[var(--text-secondary)]">
                    当前共扫描项目及系列关联素材 {compliance.total_referenced_media} 项，拦截风险素材{" "}
                    {compliance.blocked_items.length} 项。
                  </p>
                </div>
              </div>

              <button
                type="button"
                disabled={busyAction}
                onClick={() => void handleRunComplianceAudit()}
                className="inline-flex items-center gap-2 rounded-lg border border-[var(--border-strong)] bg-[var(--bg-elevated)] px-3.5 py-2 text-[13px] font-medium text-[var(--text-primary)] transition-colors hover:bg-[var(--bg-hover)]"
              >
                <RefreshCw className="h-4 w-4" />
                发起异步掉盘与版权巡检
              </button>
            </div>

            {compliance.blocked_items.length > 0 && (
              <div className="overflow-hidden rounded-xl border border-[rgba(245,158,11,0.35)] bg-[var(--bg-surface)]">
                <div className="flex items-center justify-between border-b border-[var(--border-subtle)] px-5 py-3.5">
                  <span className="text-[14px] font-semibold text-[var(--warn)]">
                    以下素材触发强制预览水印拦截
                  </span>
                  <button
                    type="button"
                    onClick={onNavigateMedia}
                    className="text-[13px] font-medium text-[var(--accent-bright)] hover:underline"
                  >
                    前往素材中心补录授权
                  </button>
                </div>
                <div className="divide-y divide-[var(--border-subtle)]">
                  {compliance.blocked_items.map((item) => (
                    <div key={item.media_id} className="flex flex-wrap items-center justify-between gap-2 px-5 py-3.5">
                      <div>
                        <div className="font-medium text-[var(--text-primary)]">{item.original_name}</div>
                        <div className="mt-0.5 text-[13px] text-[var(--text-secondary)]">{item.reason}</div>
                      </div>
                      <span className="rounded bg-[var(--warn-surface)] px-2.5 py-1 text-[13px] font-medium text-[var(--warn)]">
                        {LICENSE_LABELS[item.license_status]}
                      </span>
                    </div>
                  ))}
                </div>
              </div>
            )}
          </section>
        )}

        {/* Tab 3: 算力预算与账本 */}
        {detailTab === "budget" && budget && (
          <section className="space-y-4">
            <div className="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-5">
              <div className="flex flex-wrap items-center justify-between gap-4">
                <div>
                  <div className="flex items-center gap-2 text-[14px] font-medium text-[var(--text-secondary)]">
                    <Wallet className="h-4 w-4 text-[var(--accent)]" />
                    项目算力预算进度与 25% 自动熔断守卫
                  </div>
                  <div className="tabular mt-2 flex flex-wrap items-baseline gap-4">
                    <span className="text-[26px] font-semibold text-[var(--text-primary)]">
                      已耗 {formatCny(budget.spent_cny)}
                    </span>
                    <span className="text-[14px] text-[var(--text-muted)]">
                      预算红线 {formatCny(budget.budget_cap_cny)} · 剩余 {formatCny(budget.remaining_cny)} · 废片损耗{" "}
                      {formatCny(budget.wasted_take_cny)}
                    </span>
                  </div>
                </div>
                <div className="flex items-center gap-2.5">
                  <button
                    type="button"
                    onClick={() => onOpenRaiseBudgetModal(selectedProject)}
                    className="rounded-lg border border-[var(--border-strong)] bg-[var(--bg-elevated)] px-3.5 py-2 text-[13px] font-medium text-[var(--text-primary)] transition-colors hover:bg-[var(--bg-hover)]"
                  >
                    负责人提额
                  </button>
                  <button
                    type="button"
                    onClick={() => onOpenAddCostModal(selectedProject.id, selectedProject.stage)}
                    className="inline-flex items-center gap-1.5 rounded-lg bg-[var(--accent)] px-3.5 py-2 text-[13px] font-semibold text-[var(--accent-ink)] transition-colors hover:bg-[var(--accent-bright)]"
                  >
                    <Plus className="h-4 w-4" />
                    记录费用 / 测试熔断
                  </button>
                </div>
              </div>

              <div className="mt-4 h-2.5 w-full overflow-hidden rounded-full bg-[var(--bg-canvas)]">
                <div
                  className={`h-full transition-[width] duration-300 ${
                    budget.circuit_broken_100pct
                      ? "bg-[var(--danger)]"
                      : budget.warning_80pct
                        ? "bg-[var(--warn)]"
                        : "bg-[var(--accent)]"
                  }`}
                  style={{ width: `${Math.min(100, budget.usage_pct)}%` }}
                />
              </div>

              <div className="tabular mt-2 flex justify-between text-[13px]">
                <span
                  className={
                    budget.circuit_broken_100pct
                      ? "font-semibold text-[var(--danger)]"
                      : budget.warning_80pct
                        ? "font-medium text-[var(--warn)]"
                        : "text-[var(--text-muted)]"
                  }
                >
                  {budget.circuit_broken_100pct
                    ? "已触达 100% 熔断红线：系统将自动阻断新付费算力调用"
                    : budget.warning_80pct
                      ? "已达 80% 预警线，请留意抽卡损耗"
                      : "预算健康，熔断守卫正常待命"}
                </span>
                <span className="text-[var(--text-secondary)]">{budget.usage_pct.toFixed(1)}%</span>
              </div>
            </div>

            <div className="overflow-x-auto rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)]">
              <table className="w-full min-w-[600px] border-collapse text-left">
                <thead>
                  <tr className="border-b border-[var(--border-subtle)] text-[13px] font-medium text-[var(--text-muted)]">
                    <th className="px-5 py-3">阶段 / 适配类型</th>
                    <th className="px-4 py-3">供应商与模型</th>
                    <th className="px-4 py-3 text-right">用量</th>
                    <th className="px-4 py-3">类型</th>
                    <th className="px-5 py-3 text-right">实耗金额</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-[var(--border-subtle)] text-[14px]">
                  {costs.length === 0 ? (
                    <tr>
                      <td colSpan={5} className="px-5 py-8 text-center text-[13px] text-[var(--text-muted)]">
                        暂无算力记账记录，点击右上角「记录费用 / 测试熔断」可实时校验预算红线。
                      </td>
                    </tr>
                  ) : (
                    costs.map((c) => (
                      <tr key={c.id}>
                        <td className="px-5 py-3 text-[var(--text-primary)]">
                          {c.stage} · {c.adapter_type}
                        </td>
                        <td className="px-4 py-3 text-[var(--text-secondary)]">
                          {c.provider} / {c.model_name}
                        </td>
                        <td className="tabular px-4 py-3 text-right text-[var(--text-secondary)]">
                          {c.usage_units} {c.unit_name}
                        </td>
                        <td className="px-4 py-3 text-[13px]">
                          {c.is_retry ? (
                            <span className="text-[var(--warn)]">返工重试</span>
                          ) : (
                            <span className="text-[var(--text-muted)]">首次调用</span>
                          )}
                        </td>
                        <td className="tabular px-5 py-3 text-right font-semibold text-[var(--text-primary)]">
                          {formatCny(c.amount_cny)}
                        </td>
                      </tr>
                    ))
                  )}
                </tbody>
              </table>
            </div>
          </section>
        )}
      </div>
    );
  }

  // ---------------- 项目列表视图（IME 零打断受控搜索） ----------------
  const filtered = effectiveProjects.filter((p) => {
    if (blueprintFilter && p.blueprint_type !== blueprintFilter) return false;
    if (stageFilter && p.stage !== stageFilter) return false;
    if (searchText.trim()) {
      const q = searchText.trim().toLowerCase();
      if (!p.title.toLowerCase().includes(q) && !p.brief_text.toLowerCase().includes(q)) return false;
    }
    return true;
  });

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-end justify-between gap-4 border-b border-[var(--border-subtle)] pb-5">
        <div>
          <h1 className="text-[26px] font-semibold tracking-[-0.02em] text-[var(--text-primary)]">项目管理</h1>
          <p className="mt-1 text-[14px] text-[var(--text-secondary)]">
            管理商业产品广告、企业宣传片及多蓝图制片生命周期、圣经资产与预算熔断。
          </p>
        </div>
        <button
          type="button"
          onClick={() => onOpenNewProjectModal("product_ad")}
          className="inline-flex items-center gap-2 rounded-lg bg-[var(--accent)] px-4 py-2.5 text-[14px] font-semibold text-[var(--accent-ink)] transition-colors hover:bg-[var(--accent-bright)]"
        >
          <Plus className="h-4 w-4" />
          新建制片项目
        </button>
      </div>

      {/* IME 安全受控筛选条 */}
      <div className="flex flex-wrap items-center gap-3">
        <div className="relative min-w-[240px] flex-1 max-w-md">
          <Search className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-[var(--text-muted)]" />
          <input
            type="text"
            aria-label="搜索项目名称或要求"
            value={searchText}
            onChange={(e) => setSearchText(e.target.value)}
            placeholder="输入中文关键词实时搜索项目名称或要求..."
            className="w-full py-2 pl-9 pr-3"
          />
        </div>

        <select
          aria-label="按专用蓝图筛选"
          value={blueprintFilter}
          onChange={(e) => setBlueprintFilter(e.target.value)}
          className="px-3 py-2"
        >
          <option value="">全部蓝图</option>
          {(Object.keys(BLUEPRINT_META) as BlueprintType[]).map((bp) => (
            <option key={bp} value={bp}>
              {BLUEPRINT_META[bp].name}
            </option>
          ))}
        </select>

        <select
          aria-label="按阶段筛选"
          value={stageFilter}
          onChange={(e) => setStageFilter(e.target.value)}
          className="px-3 py-2"
        >
          <option value="">全部阶段</option>
          {STAGE_SEQUENCE.map((st) => (
            <option key={st} value={st}>
              {STAGE_LABELS[st]}
            </option>
          ))}
        </select>

        <label className="inline-flex cursor-pointer items-center gap-2 text-[13px] text-[var(--text-secondary)]">
          <input
            type="checkbox"
            checked={includeArchived}
            onChange={(e) => setIncludeArchived(e.target.checked)}
            className="h-4 w-4 accent-[var(--accent)]"
          />
          显示已归档
        </label>

        <span className="tabular ml-auto text-[13px] text-[var(--text-muted)]">共 {filtered.length} 个项目</span>
      </div>

      {filtered.length === 0 ? (
        <div className="rounded-xl border border-dashed border-[var(--border-strong)] bg-[var(--bg-surface)] px-6 py-12 text-center">
          <p className="text-[15px] font-medium text-[var(--text-primary)]">没有匹配的制片项目</p>
          <p className="mt-1 text-[13px] text-[var(--text-muted)]">尝试清空关键词或新建商业制片项目。</p>
        </div>
      ) : (
        <div className="grid grid-cols-1 gap-4 md:grid-cols-2 xl:grid-cols-3">
          {filtered.map((p) => (
            <button
              key={p.id}
              type="button"
              onClick={() => onSelectProject(p.id)}
              className="flex flex-col justify-between rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-5 text-left transition-colors hover:border-[var(--accent-border)] hover:bg-[var(--bg-elevated)]"
            >
              <div>
                <div className="flex items-start justify-between gap-3">
                  <h3 className="text-[16px] font-semibold text-[var(--text-primary)]">{p.title}</h3>
                  <span className="shrink-0 rounded-md border border-[var(--border-strong)] bg-[var(--bg-canvas)] px-2 py-0.5 text-[13px] text-[var(--text-secondary)]">
                    {STAGE_LABELS[p.stage]}
                  </span>
                </div>
                <p className="mt-2 line-clamp-2 text-[13px] text-[var(--text-secondary)]">{p.brief_text}</p>
              </div>
              <div className="tabular mt-4 flex items-center justify-between border-t border-[var(--border-subtle)] pt-3 text-[13px] text-[var(--text-muted)]">
                <span>
                  {p.aspect_ratio} · {(p.target_duration_ms / 1000).toFixed(0)} 秒
                </span>
                <span className="font-medium text-[var(--accent-bright)]">预算红线 {formatCny(p.budget_cap_cny)}</span>
              </div>
            </button>
          ))}
        </div>
      )}
    </div>
  );
}
