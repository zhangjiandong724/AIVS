"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import {
  CheckCircle2,
  Eye,
  EyeOff,
  Film,
  Image as ImageIcon,
  Loader2,
  Lock,
  ShieldAlert,
  Sparkles,
  Star,
  Trash2,
  Unlock,
} from "lucide-react";
import { ApiClientError, api, mediaAbsoluteUrl } from "@/lib/api";
import { formatCny } from "@/lib/labels";
import type {
  FactoryShotItem,
  MediaFileItem,
  ProjectItem,
  VideoFactoryOverviewResponse,
  VideoTier,
} from "@/lib/types";

interface VideoFactoryPanelProps {
  project: ProjectItem;
  media: MediaFileItem[];
  mode: "takes" | "frames";
  onToggleAnimatic: () => Promise<void>;
  onRefreshProjectData: () => Promise<void>;
  onRefreshAll: () => Promise<void>;
  onNotify: (msg: string, tone?: "info" | "ok" | "error") => void;
}

const TIER_OPTIONS: Array<{ id: VideoTier; label: string; hint: string }> = [
  { id: "draft_720p", label: "720p Draft（省钱盲选档）", hint: "低成本快速抽卡，定稿后再交 4080 升格 4K" },
  { id: "standard_1080p", label: "1080p 标准档", hint: "1.6× 单价，直出高清镜头" },
  { id: "hero_4k", label: "4K 英雄镜头档", hint: "2.8× 单价，仅限核心首帧/定版镜头" },
];

export function VideoFactoryPanel({
  project,
  media,
  mode,
  onToggleAnimatic,
  onRefreshProjectData,
  onRefreshAll,
  onNotify,
}: VideoFactoryPanelProps) {
  const imageFiles = useMemo(() => media.filter((m) => m.mime_type.startsWith("image/")), [media]);

  const [overview, setOverview] = useState<VideoFactoryOverviewResponse | null>(null);
  const [selectedShotId, setSelectedShotId] = useState<string>("");
  const [takeCount, setTakeCount] = useState<number>(3);
  const [tier, setTier] = useState<VideoTier>("draft_720p");
  const [useEndframe, setUseEndframe] = useState<boolean>(true);
  const [blindMode, setBlindMode] = useState<boolean>(false);
  const [customPrompt, setCustomPrompt] = useState<string>("");

  const [firstFrameId, setFirstFrameId] = useState<string>("");
  const [lastFrameId, setLastFrameId] = useState<string>("");

  const [rolling, setRolling] = useState(false);
  const [savingFrames, setSavingFrames] = useState(false);
  const [progressPct, setProgressPct] = useState(0);
  const [progressMsg, setProgressMsg] = useState("");
  const [guardBanner, setGuardBanner] = useState<{ code: string; message: string } | null>(null);

  const loadFactory = useCallback(
    async (preferShotId?: string) => {
      try {
        const data = await api.getVideoFactory(project.id);
        setOverview(data);
        const nextId =
          preferShotId && data.shots.some((s) => s.shot_id === preferShotId)
            ? preferShotId
            : data.shots.some((s) => s.shot_id === selectedShotId)
              ? selectedShotId
              : data.shots[0]?.shot_id || "";
        setSelectedShotId(nextId);
      } catch (err) {
        onNotify(err instanceof Error ? err.message : "加载视频工厂抽卡池失败", "error");
      }
    },
    [project.id, selectedShotId, onNotify]
  );

  useEffect(() => {
    setGuardBanner(null);
    void loadFactory();
  }, [project.id]); // eslint-disable-line react-hooks/exhaustive-deps

  const activeShot: FactoryShotItem | null = useMemo(() => {
    if (!overview?.shots.length) return null;
    return overview.shots.find((s) => s.shot_id === selectedShotId) || overview.shots[0];
  }, [overview, selectedShotId]);

  useEffect(() => {
    if (activeShot) {
      setFirstFrameId(activeShot.keyframe_media_id || "");
      setLastFrameId(activeShot.endframe_media_id || "");
      setCustomPrompt("");
    }
  }, [activeShot?.shot_id, activeShot?.keyframe_media_id, activeShot?.endframe_media_id]); // eslint-disable-line react-hooks/exhaustive-deps

  const handleSaveFrames = async () => {
    if (!activeShot) return;
    setSavingFrames(true);
    try {
      const updated = await api.updateShotFrames(project.id, activeShot.shot_id, {
        keyframe_media_id: firstFrameId || undefined,
        endframe_media_id: lastFrameId || undefined,
        clear_endframe: !lastFrameId,
      });
      setOverview(updated);
      await onRefreshProjectData();
      onNotify(`已保存镜 #${activeShot.order_index + 1} 首尾帧锚定（First-Last Frame）`, "ok");
    } catch (err) {
      onNotify(err instanceof Error ? err.message : "更新首尾帧失败", "error");
    } finally {
      setSavingFrames(false);
    }
  };

  const handleGenerateTakes = async () => {
    if (!activeShot) return;
    setRolling(true);
    setGuardBanner(null);
    setProgressPct(8);
    setProgressMsg(`正在发起 ${takeCount} 路并发抽卡（${tier}）...`);
    try {
      const queued = await api.generateShotTakes(project.id, activeShot.shot_id, {
        take_count: takeCount,
        tier,
        custom_prompt: customPrompt.trim() || null,
        use_endframe: useEndframe,
      });
      onNotify(
        `已发起镜 #${activeShot.order_index + 1} 共 ${queued.take_count} 路并发抽卡（预估 ${formatCny(queued.estimated_total_cny)}）`,
        "info"
      );

      for (let i = 0; i < 120; i++) {
        const job = await api.getJob(queued.job_id);
        setProgressPct(job.progress_pct);
        if (job.status === "succeeded") {
          await loadFactory(activeShot.shot_id);
          await onRefreshProjectData();
          await onRefreshAll();
          onNotify(`镜 #${activeShot.order_index + 1} 完成 ${takeCount} 路抽卡，请盲选星标定稿！`, "ok");
          return;
        }
        if (job.status === "failed" || job.status === "cancelled") {
          setGuardBanner({ code: "TAKE_GEN_FAILED", message: job.error_message || "抽卡任务失败" });
          onNotify(job.error_message || "视频抽卡失败", "error");
          return;
        }
        await new Promise((r) => setTimeout(r, 300));
      }
    } catch (err) {
      if (err instanceof ApiClientError) {
        setGuardBanner({ code: err.code, message: err.message });
        onNotify(`[${err.code}] ${err.message}`, "error");
      } else {
        onNotify(err instanceof Error ? err.message : "发起抽卡失败", "error");
      }
    } finally {
      setRolling(false);
      setProgressPct(0);
      setProgressMsg("");
    }
  };

  const handleSelectTake = async (takeId: string, takeNo: number) => {
    if (!activeShot) return;
    try {
      const updated = await api.selectShotTake(project.id, activeShot.shot_id, takeId);
      setOverview(updated);
      await onRefreshProjectData();
      onNotify(`已星标定稿 Take #${takeNo}，同镜其余未采用候选已自动记为废片 (is_wasted=true)`, "ok");
    } catch (err) {
      onNotify(err instanceof Error ? err.message : "定稿操作失败", "error");
    }
  };

  const handleToggleWaste = async (takeId: string, wasted: boolean) => {
    if (!activeShot) return;
    try {
      const updated = await api.markShotTakeWasted(project.id, activeShot.shot_id, takeId, wasted);
      setOverview(updated);
      onNotify(wasted ? "已标记该 Take 为废片损耗" : "已恢复该 Take 为待选状态", "info");
    } catch (err) {
      onNotify(err instanceof Error ? err.message : "更新废片状态失败", "error");
    }
  };

  const ws = overview?.waste_summary;

  return (
    <div className="@container w-full max-w-5xl min-w-0 space-y-5">
      {/* 1. 顶部多路由视频工厂与废片率复盘总览 */}
      <section className="rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-4 @lg:p-5 space-y-4">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div className="min-w-0 flex-1">
            <div className="flex flex-wrap items-center gap-2">
              <Film className="h-4 w-4 text-[var(--accent)]" />
              <h2 className="text-[15px] font-semibold text-[var(--text-primary)]">
                {mode === "frames" ? "首尾帧锚定工作台（First-Last Frame）" : "多路由视频工厂 & Multi-Take 盲选抽卡池"}
              </h2>
              <span
                className={`inline-flex items-center gap-1 rounded-full border px-2.5 py-0.5 text-[11px] font-medium ${
                  project.animatic_locked
                    ? "border-[rgba(52,211,153,0.45)] bg-[var(--ok-surface)] text-[var(--ok)]"
                    : "border-[rgba(248,113,113,0.45)] bg-[var(--danger-surface)] text-[var(--danger)]"
                }`}
              >
                {project.animatic_locked ? <Lock className="h-3 w-3" /> : <Unlock className="h-3 w-3" />}
                {project.animatic_locked ? "Animatic 已锁稿 · 视频工厂已放行" : "Animatic 未锁稿 · 严禁抽卡 (409)"}
              </span>
            </div>
            <p className="mt-1 text-[12.5px] text-[var(--text-muted)]">
              按 720p Draft 省钱档发起 N=1..4 路并发抽卡，结合首尾帧强约束锁定产品轮廓；星标定稿后未采用 Take 自动标为 `is_wasted=true` 计入真实废片率。
            </p>
          </div>

          {!project.animatic_locked && (
            <button
              type="button"
              onClick={() => void onToggleAnimatic()}
              className="btn-mercury inline-flex shrink-0 items-center gap-1.5 rounded-xl px-4 py-2 text-[12.5px] font-semibold"
            >
              <Lock className="h-3.5 w-3.5" />
              立即签字锁定 Animatic 放行
            </button>
          )}
        </div>

        {/* 4 项废片复盘与定稿进度指标 */}
        {ws && overview && (
          <div className="grid grid-cols-1 gap-3 @md:grid-cols-2 @3xl:grid-cols-4">
            <div className="rounded-xl border border-[var(--border-subtle)] bg-[#0b0c10] p-3.5">
              <div className="text-[11.5px] text-[var(--text-muted)]">镜头定稿进度</div>
              <div className="tabular mt-1 text-[18px] font-semibold text-[var(--text-primary)]">
                {ws.selected_shots_count} / {ws.total_shots} 镜
              </div>
              <div className="mt-0.5 text-[11px] text-[var(--ok)]">
                累计抽卡 {ws.total_takes} 路 Take
              </div>
            </div>

            <div className="rounded-xl border border-[var(--border-subtle)] bg-[#0b0c10] p-3.5">
              <div className="text-[11.5px] text-[var(--text-muted)]">废片率（Wasted Takes %）</div>
              <div className="tabular mt-1 text-[18px] font-semibold text-[var(--warn)]">
                {ws.waste_rate_pct.toFixed(1)}%
              </div>
              <div className="tabular mt-0.5 text-[11px] text-[var(--text-secondary)]">
                定稿 {ws.selected_takes_count} · 废片 {ws.wasted_takes_count} · 待选 {ws.pending_takes_count}
              </div>
            </div>

            <div className="rounded-xl border border-[var(--border-subtle)] bg-[#0b0c10] p-3.5">
              <div className="text-[11.5px] text-[var(--text-muted)]">视频实耗 &amp; 废片损耗</div>
              <div className="tabular mt-1 text-[18px] font-semibold text-[var(--text-primary)]">
                {formatCny(ws.total_video_cost_cny)}
              </div>
              <div className="tabular mt-0.5 text-[11px] text-[var(--danger)]">
                废片损耗 {formatCny(ws.wasted_cost_cny)}
              </div>
            </div>

            <div className="rounded-xl border border-[var(--border-subtle)] bg-[#0b0c10] p-3.5">
              <div className="text-[11.5px] text-[var(--text-muted)]">当前视频工厂路由</div>
              <div className="mt-1 truncate text-[15px] font-semibold text-[var(--accent-bright)]">
                {overview.video_provider} / {overview.video_model}
              </div>
              <div className="mt-0.5 text-[11px] text-[var(--text-muted)]">
                {overview.video_is_mock ? "亚像素首尾帧仿真驱动（可热切可灵/即梦/Veo）" : "云端真实视频 API 已接通"}
              </div>
            </div>
          </div>
        )}

        {guardBanner && (
          <div
            role="alert"
            className="flex items-start gap-2.5 rounded-xl border border-[rgba(248,113,113,0.45)] bg-[var(--danger-surface)] px-4 py-3 text-[12.5px] text-[#fecaca]"
          >
            <ShieldAlert className="mt-0.5 h-4 w-4 shrink-0 text-[var(--danger)]" />
            <div>
              <span className="font-semibold text-[var(--danger)]">[{guardBanner.code}] </span>
              <span>{guardBanner.message}</span>
            </div>
          </div>
        )}
      </section>

      {/* 2. 镜头选择器条 */}
      {overview && overview.shots.length > 0 ? (
        <>
          <section className="rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-4 space-y-3">
            <div className="text-[12.5px] font-semibold text-[var(--text-secondary)]">
              选择目标原子镜头（共 {overview.shots.length} 镜 · 带星标表示已选定稿 Take）
            </div>
            <div className="flex gap-2 overflow-x-auto pb-1">
              {overview.shots.map((s) => {
                const isAct = s.shot_id === activeShot?.shot_id;
                const hasWinner = Boolean(s.selected_take_id);
                return (
                  <button
                    key={s.shot_id}
                    type="button"
                    onClick={() => setSelectedShotId(s.shot_id)}
                    className={`flex w-[124px] shrink-0 flex-col overflow-hidden rounded-xl border text-left transition-all ${
                      isAct
                        ? "border-[var(--accent)] bg-[#141722] ring-1 ring-[var(--accent)]"
                        : "border-[var(--border-subtle)] bg-[#0b0c10] hover:border-[var(--border-strong)]"
                    }`}
                  >
                    <div className="relative aspect-video w-full bg-black">
                      {s.keyframe_stream_url ? (
                        // eslint-disable-next-line @next/next/no-img-element
                        <img
                          src={mediaAbsoluteUrl(s.keyframe_stream_url) ?? undefined}
                          alt={`镜 #${s.order_index + 1}`}
                          className="h-full w-full object-cover"
                        />
                      ) : (
                        <div className="flex h-full items-center justify-center text-[11px] text-[var(--text-muted)]">
                          无首帧
                        </div>
                      )}
                      <span className="tabular absolute left-1 top-1 rounded bg-black/75 px-1.5 py-0.5 text-[10px] font-semibold text-white">
                        #{s.order_index + 1}
                      </span>
                      {hasWinner && (
                        <span className="absolute right-1 top-1 rounded bg-emerald-500/90 p-0.5 text-black">
                          <Star className="h-2.5 w-2.5 fill-current" />
                        </span>
                      )}
                      {s.endframe_media_id && (
                        <span className="absolute bottom-1 left-1 rounded bg-black/75 px-1 py-0.5 text-[9px] text-[var(--accent-bright)]">
                          首尾帧
                        </span>
                      )}
                      <span className="tabular absolute bottom-1 right-1 rounded bg-black/75 px-1 py-0.5 text-[9.5px] text-white">
                        {s.takes.length}T
                      </span>
                    </div>
                    <div className="truncate px-2 py-1 text-[11px] text-[var(--text-secondary)]">
                      {(s.duration_ms / 1000).toFixed(1)}s · {s.camera_motion}
                    </div>
                  </button>
                );
              })}
            </div>
          </section>

          {/* 3. 首尾帧锚定区（First-Last Frame） */}
          {activeShot && (
            <section className="rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-4 @lg:p-5 space-y-4">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div>
                  <div className="flex items-center gap-2">
                    <ImageIcon className="h-4 w-4 text-[var(--accent)]" />
                    <h3 className="text-[14.5px] font-semibold text-[var(--text-primary)]">
                      镜 #{activeShot.order_index + 1} · 首尾帧强约束锚定（{(activeShot.duration_ms / 1000).toFixed(2)}s · {activeShot.camera_motion}）
                    </h3>
                  </div>
                  <p className="mt-0.5 text-[12px] text-[var(--text-muted)]">
                    「{activeShot.narration_text || activeShot.visual_desc}」
                  </p>
                </div>
                <button
                  type="button"
                  disabled={savingFrames}
                  onClick={() => void handleSaveFrames()}
                  className="inline-flex items-center gap-1.5 rounded-xl border border-[var(--accent-border)] bg-[var(--accent-surface)] px-3.5 py-1.5 text-[12px] font-semibold text-[var(--accent-bright)] hover:brightness-110 disabled:opacity-50"
                >
                  {savingFrames ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <CheckCircle2 className="h-3.5 w-3.5" />}
                  保存首尾帧锚定
                </button>
              </div>

              <div className="grid grid-cols-1 gap-4 @md:grid-cols-2">
                {/* 首帧 */}
                <div className="rounded-xl border border-[var(--border-subtle)] bg-[#0b0c10] p-3 space-y-2.5">
                  <div className="flex items-center justify-between text-[12px]">
                    <span className="font-semibold text-[var(--text-primary)]">首帧锚图（First Frame）</span>
                    <span className="text-[11px] text-[var(--ok)]">{firstFrameId ? "已锚定" : "未绑定"}</span>
                  </div>
                  <select
                    value={firstFrameId}
                    onChange={(e) => setFirstFrameId(e.target.value)}
                    className="w-full rounded-lg border border-[var(--border-strong)] bg-[var(--bg-surface)] px-2.5 py-1.5 text-[12px] text-[var(--text-primary)]"
                  >
                    <option value="">不绑定首帧</option>
                    {imageFiles.map((im) => (
                      <option key={im.id} value={im.id}>
                        {im.original_name}
                      </option>
                    ))}
                  </select>
                  {firstFrameId && (
                    <div className="overflow-hidden rounded-lg border border-[var(--border-subtle)] bg-black">
                      {/* eslint-disable-next-line @next/next/no-img-element */}
                      <img
                        src={mediaAbsoluteUrl(`/api/v1/media/${firstFrameId}/stream`) ?? undefined}
                        alt="首帧预览"
                        className="mx-auto max-h-[180px] w-auto object-contain"
                      />
                    </div>
                  )}
                </div>

                {/* 尾帧 */}
                <div className="rounded-xl border border-[var(--border-subtle)] bg-[#0b0c10] p-3 space-y-2.5">
                  <div className="flex items-center justify-between text-[12px]">
                    <span className="font-semibold text-[var(--text-primary)]">尾帧锚图（Last Frame · 选配强约束）</span>
                    <span className="text-[11px] text-[var(--accent-bright)]">
                      {lastFrameId ? "首尾双帧过渡" : "单首帧自由演绎"}
                    </span>
                  </div>
                  <select
                    value={lastFrameId}
                    onChange={(e) => setLastFrameId(e.target.value)}
                    className="w-full rounded-lg border border-[var(--border-strong)] bg-[var(--bg-surface)] px-2.5 py-1.5 text-[12px] text-[var(--text-primary)]"
                  >
                    <option value="">不绑定尾帧（自由结束）</option>
                    {imageFiles.map((im) => (
                      <option key={im.id} value={im.id}>
                        {im.original_name}
                      </option>
                    ))}
                  </select>
                  {lastFrameId ? (
                    <div className="overflow-hidden rounded-lg border border-[var(--accent-border)] bg-black">
                      {/* eslint-disable-next-line @next/next/no-img-element */}
                      <img
                        src={mediaAbsoluteUrl(`/api/v1/media/${lastFrameId}/stream`) ?? undefined}
                        alt="尾帧预览"
                        className="mx-auto max-h-[180px] w-auto object-contain"
                      />
                    </div>
                  ) : (
                    <div className="flex h-[120px] items-center justify-center rounded-lg border border-dashed border-[var(--border-subtle)] text-[11.5px] text-[var(--text-muted)]">
                      可选定下一镜关键帧或 4080 重打光成品作为尾帧，锁死运镜终点
                    </div>
                  )}
                </div>
              </div>
            </section>
          )}

          {/* 4. Multi-Take N=1..4 并发抽卡发起栏 + 盲选视频网格 */}
          {activeShot && (
            <section className="rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-4 @lg:p-5 space-y-4">
              <div className="flex flex-wrap items-center justify-between gap-3">
                <div className="flex flex-wrap items-center gap-2">
                  <span className="text-[12.5px] font-medium text-[var(--text-secondary)]">并发抽卡路数：</span>
                  {[1, 2, 3, 4].map((n) => (
                    <button
                      key={n}
                      type="button"
                      onClick={() => setTakeCount(n)}
                      className={`rounded-full px-3 py-1 text-[12px] font-semibold ${
                        takeCount === n
                          ? "pill-mercury"
                          : "border border-[var(--border-strong)] bg-[#0b0c10] text-[var(--text-secondary)]"
                      }`}
                    >
                      N = {n}
                    </button>
                  ))}

                  <select
                    value={tier}
                    onChange={(e) => setTier(e.target.value as VideoTier)}
                    className="rounded-lg border border-[var(--border-strong)] bg-[#0b0c10] px-2.5 py-1.5 text-[12px] text-[var(--text-primary)]"
                  >
                    {TIER_OPTIONS.map((t) => (
                      <option key={t.id} value={t.id}>
                        {t.label}
                      </option>
                    ))}
                  </select>

                  <label className="inline-flex cursor-pointer items-center gap-1.5 text-[12px] text-[var(--text-secondary)]">
                    <input
                      type="checkbox"
                      checked={useEndframe}
                      onChange={(e) => setUseEndframe(e.target.checked)}
                      className="accent-[var(--accent)]"
                    />
                    启用尾帧过渡
                  </label>
                </div>

                <div className="flex items-center gap-2">
                  <button
                    type="button"
                    onClick={() => setBlindMode((v) => !v)}
                    className="inline-flex items-center gap-1.5 rounded-lg border border-[var(--border-strong)] bg-[#0b0c10] px-3 py-1.5 text-[12px] text-[var(--text-secondary)] hover:text-white"
                  >
                    {blindMode ? <Eye className="h-3.5 w-3.5 text-[var(--accent)]" /> : <EyeOff className="h-3.5 w-3.5" />}
                    {blindMode ? "关闭盲选隐藏" : "盲选模式"}
                  </button>
                  <button
                    type="button"
                    disabled={rolling}
                    onClick={() => void handleGenerateTakes()}
                    className="btn-mercury inline-flex items-center gap-1.5 rounded-xl px-4 py-2 text-[12.5px] font-semibold disabled:opacity-50"
                  >
                    {rolling ? <Loader2 className="h-4 w-4 animate-spin" /> : <Sparkles className="h-4 w-4" />}
                    {rolling ? `抽卡中 ${progressPct}%` : `发起 ${takeCount} 路并发抽卡`}
                  </button>
                </div>
              </div>

              {rolling && (
                <div className="rounded-xl border border-[var(--accent-border)] bg-[#0b0c10] p-3">
                  <div className="flex items-center justify-between text-[12px]">
                    <span className="text-[var(--accent-bright)]">{progressMsg}</span>
                    <span className="tabular font-semibold text-white">{progressPct}%</span>
                  </div>
                  <div className="mt-1.5 h-1.5 w-full overflow-hidden rounded-full bg-white/[0.06]">
                    <div className="h-full rounded-full bg-[var(--accent)] transition-all" style={{ width: `${Math.max(8, progressPct)}%` }} />
                  </div>
                </div>
              )}

              {/* Multi-Take 候选视频网格 */}
              {activeShot.takes.length > 0 ? (
                <div className="grid grid-cols-1 gap-4 @xl:grid-cols-2 @3xl:grid-cols-3">
                  {activeShot.takes.map((tk) => (
                    <div
                      key={tk.id}
                      className={`overflow-hidden rounded-2xl border transition-all ${
                        tk.is_selected
                          ? "border-[rgba(52,211,153,0.65)] bg-[#0f1715] ring-1 ring-[rgba(52,211,153,0.45)]"
                          : tk.is_wasted
                            ? "border-[rgba(248,113,113,0.3)] bg-[#140e10] opacity-80"
                            : "border-[var(--border-subtle)] bg-[#0b0c10]"
                      }`}
                    >
                      <div className="relative aspect-[9/14] max-h-[300px] w-full bg-black">
                        {tk.raw_stream_url ? (
                          <video
                            controls
                            loop
                            muted
                            playsInline
                            preload="metadata"
                            src={mediaAbsoluteUrl(tk.raw_stream_url) ?? undefined}
                            className="h-full w-full object-contain"
                          />
                        ) : (
                          <div className="flex h-full items-center justify-center text-[12px] text-[var(--text-muted)]">
                            视频文件缺失
                          </div>
                        )}
                        <span className="tabular absolute left-2 top-2 rounded-md bg-black/80 px-2 py-0.5 text-[11px] font-semibold text-white">
                          Take #{tk.take_no}
                        </span>
                        <span
                          className={`absolute right-2 top-2 rounded-full px-2 py-0.5 text-[10.5px] font-semibold ${
                            tk.is_selected
                              ? "bg-emerald-500/90 text-black"
                              : tk.is_wasted
                                ? "bg-red-500/80 text-white"
                                : "bg-black/75 text-[var(--text-secondary)]"
                          }`}
                        >
                          {tk.is_selected ? "★ 已定稿" : tk.is_wasted ? "已废片" : "待挑选"}
                        </span>
                      </div>

                      <div className="space-y-2.5 p-3">
                        <div className="flex items-center justify-between gap-2 text-[11.5px]">
                          <span className="truncate text-[var(--text-secondary)]">
                            {blindMode ? "盲选隐藏供应商参数" : `${tk.provider} · ${tk.tier}`}
                          </span>
                          <span className="tabular font-semibold text-[var(--accent-bright)]">
                            {formatCny(tk.cost_cny)}
                          </span>
                        </div>
                        {!blindMode && (
                          <div className="tabular flex items-center justify-between text-[11px] text-[var(--text-muted)]">
                            <span>
                              一致分：{tk.consistency_score != null ? `${Math.round(tk.consistency_score * 100)}%` : "—"}
                            </span>
                            <span>
                              {tk.has_first_frame && tk.has_last_frame
                                ? "首尾双锚定"
                                : tk.has_first_frame
                                  ? "首帧锚定"
                                  : "文生视频"}
                            </span>
                          </div>
                        )}
                        <div className="flex items-center gap-2 pt-1">
                          <button
                            type="button"
                            onClick={() => void handleSelectTake(tk.id, tk.take_no)}
                            className={`inline-flex flex-1 items-center justify-center gap-1 rounded-xl px-3 py-1.5 text-[12px] font-semibold ${
                              tk.is_selected
                                ? "border border-[rgba(52,211,153,0.5)] bg-[var(--ok-surface)] text-[var(--ok)]"
                                : "btn-mercury"
                            }`}
                          >
                            <Star className={`h-3.5 w-3.5 ${tk.is_selected ? "fill-current" : ""}`} />
                            {tk.is_selected ? "当前定稿 Take" : "星标定稿"}
                          </button>
                          <button
                            type="button"
                            onClick={() => void handleToggleWaste(tk.id, !tk.is_wasted)}
                            title={tk.is_wasted ? "恢复待选" : "手动标记废片"}
                            className="inline-flex items-center justify-center rounded-xl border border-[var(--border-strong)] bg-[var(--bg-surface)] p-1.5 text-[var(--text-muted)] hover:border-[var(--danger)] hover:text-[var(--danger)]"
                          >
                            <Trash2 className="h-3.5 w-3.5" />
                          </button>
                        </div>
                      </div>
                    </div>
                  ))}
                </div>
              ) : (
                <div className="rounded-xl border border-dashed border-[var(--border-strong)] bg-[#0b0c10] px-6 py-8 text-center">
                  <Sparkles className="mx-auto h-6 w-6 text-[var(--accent)] opacity-80" />
                  <div className="mt-2 text-[13.5px] font-medium text-[var(--text-primary)]">
                    镜 #{activeShot.order_index + 1} 尚未发起视频抽卡
                  </div>
                  <p className="mt-1 text-[12px] text-[var(--text-muted)]">
                    建议先确认上方首尾帧锚图，再点击「发起 {takeCount} 路并发抽卡」进入盲选对比。
                  </p>
                </div>
              )}
            </section>
          )}
        </>
      ) : (
        <div className="rounded-2xl border border-dashed border-[var(--border-strong)] bg-[#0c0d11] px-6 py-10 text-center text-[13px] text-[var(--text-muted)]">
          当前项目尚无激活分镜，请先在「03 分镜与音轨」完成配音对齐切镜。
        </div>
      )}
    </div>
  );
}
