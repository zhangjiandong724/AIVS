"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  CheckCircle2,
  Cpu,
  Download,
  Film,
  Pause,
  Play,
  RefreshCw,
  RotateCcw,
  ShieldCheck,
  Sparkles,
  Wand2,
  Zap,
} from "lucide-react";
import { API_BASE, ApiClientError, api, mediaAbsoluteUrl } from "@/lib/api";
import { formatBytes, formatCny } from "@/lib/labels";
import type {
  LutPresetId,
  ProjectItem,
  UpscaleCodec,
  UpscaleFactoryOverviewResponse,
  UpscaleInterpMode,
  UpscaleTakeItem,
} from "@/lib/types";

interface Upscale4080PanelProps {
  project: ProjectItem;
  onJumpToTakes: () => void;
  onRefreshAll: () => Promise<void>;
  onNotify: (msg: string, tone?: "info" | "ok" | "error") => void;
}

export function Upscale4080Panel({
  project,
  onJumpToTakes,
  onRefreshAll,
  onNotify,
}: Upscale4080PanelProps) {
  const [overview, setOverview] = useState<UpscaleFactoryOverviewResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [activeShotId, setActiveShotId] = useState<string | null>(null);

  // 升格调色台控制参数
  const [lutPreset, setLutPreset] = useState<LutPresetId>("obsidian_gold_cinema");
  const [interpMode, setInterpMode] = useState<UpscaleInterpMode>("mci_optical_flow");
  const [grainStrength, setGrainStrength] = useState<number>(4);
  const [casStrength, setCasStrength] = useState<number>(0.28);
  const [codec, setCodec] = useState<UpscaleCodec>("h264_nvenc");

  // 异步 GPU 独占任务与 SSE 进度状态
  const [runningJobId, setRunningJobId] = useState<string | null>(null);
  const [jobProgress, setJobProgress] = useState<number>(0);
  const [jobMessage, setJobMessage] = useState<string>("");
  const [syncPlaying, setSyncPlaying] = useState(false);

  const rawVideoRef = useRef<HTMLVideoElement | null>(null);
  const upVideoRef = useRef<HTMLVideoElement | null>(null);

  const loadOverview = useCallback(async () => {
    setLoading(true);
    try {
      const data = await api.getUpscale4080(project.id);
      setOverview(data);
      setActiveShotId((prev) => {
        if (prev && data.items.some((x) => x.shot_id === prev)) return prev;
        const firstUpscaled = data.items.find((x) => x.upscaled_media_id);
        if (firstUpscaled) return firstUpscaled.shot_id;
        const firstSelected = data.items.find((x) => x.selected_take_id);
        return firstSelected?.shot_id || data.items[0]?.shot_id || null;
      });
    } catch (err) {
      const msg = err instanceof ApiClientError ? err.message : "加载 4080 4K 升格工厂数据失败";
      onNotify(msg, "error");
    } finally {
      setLoading(false);
    }
  }, [onNotify, project.id]);

  useEffect(() => {
    void loadOverview();
  }, [loadOverview]);

  // 监听 GPU 独占升格任务进度（SSE 直连 8000 + 兜底轮询）
  useEffect(() => {
    if (!runningJobId) return;
    let closed = false;
    const es = new EventSource(`${API_BASE}/api/v1/jobs/events?job_id=${runningJobId}`);

    const finishJob = async (succeeded: boolean, msg?: string) => {
      if (closed) return;
      closed = true;
      es.close();
      setRunningJobId(null);
      if (succeeded) {
        setJobProgress(100);
        setJobMessage(msg || "4080 4K/60fps 电影升格完成，FFprobe 校验 100% 达标");
        onNotify("本地 RTX 4080 4K/60fps 升格完成（边际云费 ¥0.00）", "ok");
        await loadOverview();
        await onRefreshAll();
      } else {
        setJobMessage(msg || "升格任务执行失败");
        onNotify(msg || "本地 4080 升格任务失败", "error");
      }
    };

    es.addEventListener("progress", (ev: MessageEvent) => {
      try {
        const d = JSON.parse(ev.data);
        if (typeof d.progress_pct === "number") setJobProgress(d.progress_pct);
        if (typeof d.message === "string") setJobMessage(d.message);
      } catch {
        // ignore parse error
      }
    });
    es.addEventListener("completed", () => {
      void finishJob(true);
    });
    es.addEventListener("failed", (ev: MessageEvent) => {
      try {
        const d = JSON.parse(ev.data);
        void finishJob(false, d.error_message || "4080 升格任务异常");
      } catch {
        void finishJob(false);
      }
    });

    const poll = window.setInterval(async () => {
      if (closed) return;
      try {
        const job = await api.getJob(runningJobId);
        setJobProgress(job.progress_pct || 0);
        if (job.status === "succeeded") {
          void finishJob(true);
        } else if (job.status === "failed" || job.status === "cancelled") {
          void finishJob(false, job.error_message || `任务状态：${job.status}`);
        }
      } catch {
        // ignore transient poll error
      }
    }, 1500);

    return () => {
      closed = true;
      es.close();
      window.clearInterval(poll);
    };
  }, [loadOverview, onNotify, onRefreshAll, runningJobId]);

  const activeItem: UpscaleTakeItem | null = useMemo(() => {
    if (!overview) return null;
    return overview.items.find((x) => x.shot_id === activeShotId) || overview.items[0] || null;
  }, [activeShotId, overview]);

  const selectedItems = useMemo(
    () => (overview ? overview.items.filter((x) => Boolean(x.selected_take_id)) : []),
    [overview]
  );

  const handleSelectLut = (id: LutPresetId) => {
    setLutPreset(id);
    const preset = overview?.lut_presets.find((p) => p.id === id);
    if (preset) {
      setGrainStrength(preset.default_grain);
      setCasStrength(preset.default_cas);
    }
  };

  const handleLaunchUpscale = async (singleTakeId?: string, forceRerun = false) => {
    try {
      setJobProgress(4);
      setJobMessage("正在申请 RTX 4080 独占显存队列（concurrency=1 · ¥0 云费）...");
      const res = await api.submitUpscale4080(project.id, {
        take_ids: singleTakeId ? [singleTakeId] : null,
        lut_preset: lutPreset,
        target_fps: 60,
        interp_mode: interpMode,
        grain_strength: grainStrength,
        cas_strength: casStrength,
        codec,
        force_rerun: forceRerun || Boolean(singleTakeId),
      });
      setRunningJobId(res.job_id);
      onNotify(
        `已提交 ${res.target_take_count} 镜进入 RTX 4080 4K/60fps 独占队列（边际云费 ¥0.00）`,
        "info"
      );
    } catch (err) {
      setJobProgress(0);
      setJobMessage("");
      const msg = err instanceof ApiClientError ? err.message : "提交 4080 4K 升格任务失败";
      onNotify(msg, "error");
    }
  };

  const handleToggleSyncPlay = () => {
    const vRaw = rawVideoRef.current;
    const vUp = upVideoRef.current;
    if (syncPlaying) {
      vRaw?.pause();
      vUp?.pause();
      setSyncPlaying(false);
    } else {
      if (vRaw) {
        vRaw.currentTime = 0;
        vRaw.play().catch(() => {});
      }
      if (vUp) {
        vUp.currentTime = 0;
        vUp.play().catch(() => {});
      }
      setSyncPlaying(true);
    }
  };

  const handleResetSync = () => {
    if (rawVideoRef.current) {
      rawVideoRef.current.pause();
      rawVideoRef.current.currentTime = 0;
    }
    if (upVideoRef.current) {
      upVideoRef.current.pause();
      upVideoRef.current.currentTime = 0;
    }
    setSyncPlaying(false);
  };

  if (loading && !overview) {
    return (
      <div className="flex items-center justify-center rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] py-16 text-[13.5px] text-[var(--text-muted)]">
        <RefreshCw className="mr-2 h-4 w-4 animate-spin text-[var(--accent)]" />
        正在探测本地 RTX 4080 硬件编解码器与已定稿镜头清单...
      </div>
    );
  }

  if (!overview) return null;
  const caps = overview.capabilities;

  return (
    <div className="space-y-5">
      {/* 1. 顶部 RTX 4080 电影级升格工厂总控与降本仪表盘 */}
      <div className="rounded-2xl border border-[var(--border-subtle)] bg-[#0f1014] p-5">
        <div className="flex flex-wrap items-start justify-between gap-4">
          <div className="space-y-1.5">
            <div className="flex flex-wrap items-center gap-2">
              <span className="inline-flex items-center gap-1.5 rounded-full border border-[var(--accent-border)] bg-[var(--accent-surface)] px-2.5 py-0.5 text-[11.5px] font-medium text-[var(--accent-bright)]">
                <Cpu className="h-3.5 w-3.5" />
                {caps.gpu_name}
              </span>
              <span className="inline-flex items-center gap-1 rounded-full border border-emerald-500/30 bg-emerald-500/10 px-2.5 py-0.5 text-[11.5px] font-semibold text-emerald-300">
                <ShieldCheck className="h-3.5 w-3.5" />
                边际云费用 ¥0.00
              </span>
              <span className="rounded-full border border-[var(--border-strong)] bg-[var(--bg-surface)] px-2.5 py-0.5 text-[11.5px] text-[var(--text-secondary)]">
                {caps.h264_nvenc_available ? "NVENC 硬件编码就绪" : "CPU 编码回退"} · 单卡独占锁 concurrency=1
              </span>
            </div>
            <h2 className="text-[17px] font-semibold tracking-tight text-[var(--text-primary)]">
              本地 RTX 4080 电影级 4K / 60fps / LUT 升格工厂
            </h2>
            <p className="text-[13px] text-[var(--text-secondary)]">
              仅对星标定稿（720p/24fps）镜头执行本地 720p 光流 60fps 补帧 → 4K 超分锐化 → 全局统一电影胶片 LUT 与微颗粒合成，彻底消除多模型拼片割裂感并省下 60%+ 云端渲染账单。
            </p>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <button
              type="button"
              onClick={() => void loadOverview()}
              disabled={loading || Boolean(runningJobId)}
              className="inline-flex items-center gap-1.5 rounded-xl border border-[var(--border-strong)] bg-[var(--bg-surface)] px-3 py-2 text-[12.5px] text-[var(--text-secondary)] hover:text-[var(--text-primary)]"
            >
              <RefreshCw className={`h-3.5 w-3.5 ${loading ? "animate-spin" : ""}`} />
              刷新状态
            </button>
            <button
              type="button"
              disabled={Boolean(runningJobId) || selectedItems.length === 0}
              onClick={() => void handleLaunchUpscale(undefined, true)}
              className="btn-mercury inline-flex items-center gap-1.5 rounded-xl px-4 py-2 text-[13px] font-semibold disabled:cursor-not-allowed disabled:opacity-45"
            >
              <Sparkles className="h-3.5 w-3.5" />
              {runningJobId
                ? `4080 升格中 ${jobProgress}%`
                : `一键 4080 批量升格定稿镜头（${selectedItems.length} 镜 · ¥0 云费）`}
            </button>
          </div>
        </div>

        {/* 4 格核心硬核指标 */}
        <div className="mt-4 grid grid-cols-2 gap-3 lg:grid-cols-4">
          <div className="rounded-xl border border-[var(--border-subtle)] bg-[#0b0c0f] p-3.5">
            <div className="text-[11.5px] text-[var(--text-muted)]">定稿 / 已升格 4K 进度</div>
            <div className="tabular mt-1 text-[20px] font-semibold text-[var(--text-primary)]">
              {overview.upscaled_shots_count}{" "}
              <span className="text-[13px] font-normal text-[var(--text-muted)]">
                / {overview.selected_shots_count} 已定稿（共 {overview.total_shots} 镜）
              </span>
            </div>
          </div>

          <div className="rounded-xl border border-[var(--border-subtle)] bg-[#0b0c0f] p-3.5">
            <div className="text-[11.5px] text-[var(--text-muted)]">RTX 4080 可用显存水位</div>
            <div className="tabular mt-1 text-[20px] font-semibold text-[var(--accent-bright)]">
              {caps.gpu_vram_free_gb.toFixed(2)} GB{" "}
              <span className="text-[12.5px] font-normal text-[var(--text-muted)]">
                / {caps.gpu_vram_total_gb.toFixed(1)} GB
              </span>
            </div>
          </div>

          <div className="rounded-xl border border-[var(--border-subtle)] bg-[#0b0c0f] p-3.5">
            <div className="text-[11.5px] text-[var(--text-muted)]">本步边际云算力消耗</div>
            <div className="tabular mt-1 text-[20px] font-semibold text-emerald-300">
              {formatCny(overview.marginal_cloud_cost_cny)}
            </div>
          </div>

          <div className="rounded-xl border border-[var(--border-subtle)] bg-[#0b0c0f] p-3.5">
            <div className="text-[11.5px] text-[var(--text-muted)]">本地 4080 预计已省云端 4K 费</div>
            <div className="tabular mt-1 text-[20px] font-semibold text-[var(--accent-bright)]">
              {formatCny(overview.estimated_total_cloud_savings_cny)}
            </div>
          </div>
        </div>

        {/* 实时 SSE 任务进度条 */}
        {(runningJobId || jobMessage) && (
          <div className="mt-4 rounded-xl border border-[var(--accent-border)] bg-[var(--accent-surface)] px-4 py-3">
            <div className="flex items-center justify-between text-[12.5px]">
              <span className="font-medium text-[var(--accent-bright)]">{jobMessage}</span>
              <span className="tabular font-semibold text-[var(--text-primary)]">{jobProgress}%</span>
            </div>
            <div className="mt-2 h-1.5 overflow-hidden rounded-full bg-black/50">
              <div
                className="h-full rounded-full bg-gradient-to-r from-emerald-600 via-emerald-400 to-emerald-300 transition-all duration-300"
                style={{ width: `${Math.max(4, Math.min(100, jobProgress))}%` }}
              />
            </div>
          </div>
        )}
      </div>

      {/* 2. 全局电影 LUT 调色台 + 补帧/颗粒/硬件编码参数 */}
      <div className="rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-5">
        <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-2 text-[14px] font-semibold text-[var(--text-primary)]">
            <Wand2 className="h-4 w-4 text-[var(--accent)]" />
            全局电影胶片 LUT 与微颗粒统一调色台
          </div>
          <span className="text-[12px] text-[var(--text-muted)]">
            引擎：{caps.active_interp_engine} → {caps.active_upscale_engine} → {codec}
          </span>
        </div>

        <div className="grid grid-cols-1 gap-3 md:grid-cols-2 xl:grid-cols-4">
          {overview.lut_presets.map((lut) => {
            const active = lutPreset === lut.id;
            return (
              <button
                key={lut.id}
                type="button"
                onClick={() => handleSelectLut(lut.id)}
                className={`rounded-xl border p-3.5 text-left transition-all ${
                  active
                    ? "border-[var(--accent-border)] bg-[var(--accent-surface)] shadow-[0_0_24px_rgba(242,201,76,0.08)]"
                    : "border-[var(--border-subtle)] bg-[#0c0d10] hover:border-[var(--border-strong)]"
                }`}
              >
                <div className="flex items-center justify-between gap-2">
                  <span className="text-[13.5px] font-semibold text-[var(--text-primary)]">{lut.label}</span>
                  <div className="flex items-center gap-1">
                    {lut.palette_hex.map((hex) => (
                      <span
                        key={hex}
                        className="h-3 w-3 rounded-full border border-white/20"
                        style={{ backgroundColor: hex }}
                      />
                    ))}
                  </div>
                </div>
                <p className="mt-1.5 text-[12px] leading-relaxed text-[var(--text-secondary)]">
                  {lut.subtitle}
                </p>
              </button>
            );
          })}
        </div>

        {/* 精调参数栏 */}
        <div className="mt-4 grid grid-cols-1 gap-4 border-t border-[var(--border-subtle)] pt-4 md:grid-cols-4">
          <div>
            <label className="mb-1.5 block text-[12px] text-[var(--text-muted)]">60fps 补帧算法</label>
            <select
              value={interpMode}
              onChange={(e) => setInterpMode(e.target.value as UpscaleInterpMode)}
              className="w-full px-3 py-2 text-[12.5px]"
            >
              <option value="mci_optical_flow">MCI 双向光流运动补偿（无撕裂首选）</option>
              <option value="blend_smooth">平滑帧混合（极速预览）</option>
            </select>
          </div>

          <div>
            <label className="mb-1.5 block text-[12px] text-[var(--text-muted)]">RTX 4080 硬件编码</label>
            <select
              value={codec}
              onChange={(e) => setCodec(e.target.value as UpscaleCodec)}
              className="w-full px-3 py-2 text-[12.5px]"
            >
              <option value="h264_nvenc">H.264 NVENC（浏览器直播 + 全平台兼容）</option>
              <option value="hevc_nvenc">H.265 HEVC NVENC（高压缩 4K 母版）</option>
            </select>
          </div>

          <div>
            <div className="mb-1.5 flex items-center justify-between text-[12px]">
              <span className="text-[var(--text-muted)]">35mm 胶片微颗粒强度</span>
              <span className="tabular font-medium text-[var(--accent-bright)]">{grainStrength}</span>
            </div>
            <input
              type="range"
              min={0}
              max={10}
              step={1}
              value={grainStrength}
              onChange={(e) => setGrainStrength(Number(e.target.value))}
              className="w-full accent-[#F2C94C]"
            />
          </div>

          <div>
            <div className="mb-1.5 flex items-center justify-between text-[12px]">
              <span className="text-[var(--text-muted)]">4K CAS 细节自适应锐化</span>
              <span className="tabular font-medium text-[var(--accent-bright)]">{casStrength.toFixed(2)}</span>
            </div>
            <input
              type="range"
              min={0}
              max={0.6}
              step={0.02}
              value={casStrength}
              onChange={(e) => setCasStrength(Number(e.target.value))}
              className="w-full accent-[#F2C94C]"
            />
          </div>
        </div>
      </div>

      {/* 3. Before (720p/24fps) vs After (4K/60fps + LUT) 同步对比放映厅 */}
      {selectedItems.length === 0 ? (
        <div className="rounded-2xl border border-dashed border-[var(--border-strong)] bg-[#0c0d10] p-8 text-center">
          <Film className="mx-auto h-8 w-8 text-[var(--text-muted)]" />
          <div className="mt-3 text-[15px] font-semibold text-[var(--text-primary)]">
            尚无已星标定稿的镜头 Take
          </div>
          <p className="mx-auto mt-1.5 max-w-md text-[13px] text-[var(--text-secondary)]">
            AIVS 2.0 物理禁止对未盲选废片空烧 4080 算力。请先前往「Multi-Take 抽卡池」完成至少 1 个镜头的抽卡并星标定稿，即可在此执行 ¥0 云费 4K/60fps 电影升格。
          </p>
          <button
            type="button"
            onClick={onJumpToTakes}
            className="btn-mercury mt-4 inline-flex items-center gap-1.5 rounded-xl px-4 py-2 text-[13px] font-semibold"
          >
            前往 Multi-Take 抽卡池定稿 →
          </button>
        </div>
      ) : (
        <div className="grid grid-cols-1 gap-5 xl:grid-cols-12">
          {/* 左侧：已定稿镜头清单（4 栏） */}
          <div className="rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-4 xl:col-span-4">
            <div className="mb-3 flex items-center justify-between">
              <h3 className="text-[14px] font-semibold text-[var(--text-primary)]">
                镜头升格队列（{selectedItems.length} 已定稿）
              </h3>
              <span className="text-[11.5px] text-[var(--text-muted)]">点击切换对比</span>
            </div>
            <div className="max-h-[540px] space-y-2 overflow-y-auto pr-1">
              {overview.items.map((item) => {
                const isActive = activeItem?.shot_id === item.shot_id;
                const hasSel = Boolean(item.selected_take_id);
                const hasUp = Boolean(item.upscaled_media_id);
                return (
                  <div
                    key={item.shot_id}
                    onClick={() => setActiveShotId(item.shot_id)}
                    className={`cursor-pointer rounded-xl border p-3 transition-colors ${
                      isActive
                        ? "border-[var(--accent-border)] bg-[var(--accent-surface)]"
                        : "border-[var(--border-subtle)] bg-[#0c0d10] hover:border-[var(--border-strong)]"
                    }`}
                  >
                    <div className="flex items-center justify-between gap-2">
                      <span className="text-[13px] font-semibold text-[var(--text-primary)]">
                        镜 #{item.order_index + 1} · {item.beat_label}
                      </span>
                      {hasUp ? (
                        <span className="inline-flex items-center gap-1 rounded-full border border-emerald-500/35 bg-emerald-500/15 px-2 py-0.5 text-[11px] font-medium text-emerald-300">
                          <CheckCircle2 className="h-3 w-3" />
                          4K 60fps
                        </span>
                      ) : hasSel ? (
                        <span className="rounded-full border border-[var(--accent-border)] bg-[var(--accent-surface)] px-2 py-0.5 text-[11px] text-[var(--accent-bright)]">
                          待升格
                        </span>
                      ) : (
                        <span className="rounded-full border border-[var(--border-subtle)] px-2 py-0.5 text-[11px] text-[var(--text-muted)]">
                          未定稿
                        </span>
                      )}
                    </div>
                    <div className="mt-1 flex items-center justify-between text-[11.5px] text-[var(--text-muted)]">
                      <span>
                        {item.shot_size} · {item.camera_motion}
                      </span>
                      <span className="tabular">{(item.duration_ms / 1000).toFixed(1)}s</span>
                    </div>
                    {hasSel && (
                      <div className="mt-2 flex items-center justify-between gap-2 border-t border-[var(--border-subtle)] pt-2">
                        <span className="tabular text-[11.5px] text-[var(--text-secondary)]">
                          Take #{item.take_no} · {item.raw_width}×{item.raw_height}@{item.raw_fps?.toFixed(0) || 24}fps
                        </span>
                        <button
                          type="button"
                          disabled={Boolean(runningJobId)}
                          onClick={(e) => {
                            e.stopPropagation();
                            if (item.selected_take_id) {
                              void handleLaunchUpscale(item.selected_take_id, true);
                            }
                          }}
                          className="rounded-lg border border-[var(--border-strong)] bg-[#14161c] px-2.5 py-1 text-[11.5px] font-medium text-[var(--text-primary)] hover:border-[var(--accent-border)] hover:text-[var(--accent-bright)] disabled:opacity-45"
                        >
                          {hasUp ? "换 LUT 重升格" : "单镜 4080 升格"}
                        </button>
                      </div>
                    )}
                  </div>
                );
              })}
            </div>
          </div>

          {/* 右侧：Before 720p vs After 4K 60fps 对比放映厅（8 栏） */}
          <div className="rounded-2xl border border-[var(--border-subtle)] bg-[#0c0d10] p-4 xl:col-span-8">
            {activeItem && activeItem.selected_take_id ? (
              <div className="space-y-4">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div>
                    <div className="text-[14.5px] font-semibold text-[var(--text-primary)]">
                      镜 #{activeItem.order_index + 1}（Take #{activeItem.take_no}）· 720p 原片 vs 4080 4K/60fps 电影母版
                    </div>
                    <div className="mt-0.5 text-[12px] text-[var(--text-muted)]">
                      {activeItem.lut_label
                        ? `当前应用：${activeItem.lut_label} · 微颗粒 ${activeItem.grain_strength ?? 4} · CAS ${activeItem.cas_strength ?? 0.28}`
                        : "尚未执行 4080 4K 升格，点击右侧按钮即刻 ¥0 云费升格"}
                    </div>
                  </div>
                  <div className="flex items-center gap-2">
                    <button
                      type="button"
                      onClick={handleToggleSyncPlay}
                      className="pill-mercury inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-[12px] font-semibold"
                    >
                      {syncPlaying ? <Pause className="h-3.5 w-3.5" /> : <Play className="h-3.5 w-3.5" />}
                      {syncPlaying ? "暂停对比" : "同步对比播放"}
                    </button>
                    <button
                      type="button"
                      onClick={handleResetSync}
                      className="inline-flex items-center gap-1 rounded-lg border border-[var(--border-strong)] px-2.5 py-1.5 text-[12px] text-[var(--text-secondary)] hover:text-[var(--text-primary)]"
                    >
                      <RotateCcw className="h-3.5 w-3.5" />
                      归零
                    </button>
                    {activeItem.upscaled_media_id && (
                      <a
                        href={api.upscaleDownloadUrl(project.id, activeItem.upscaled_media_id)}
                        download
                        className="inline-flex items-center gap-1.5 rounded-lg border border-[var(--accent-border)] bg-[var(--accent-surface)] px-3 py-1.5 text-[12px] font-medium text-[var(--accent-bright)]"
                      >
                        <Download className="h-3.5 w-3.5" />
                        下载 4K MP4
                      </a>
                    )}
                  </div>
                </div>

                {/* 双视频并排对比区 */}
                <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
                  {/* BEFORE: 720p / 24fps */}
                  <div className="overflow-hidden rounded-xl border border-[var(--border-subtle)] bg-black">
                    <div className="flex items-center justify-between border-b border-[var(--border-subtle)] bg-[#121318] px-3 py-2 text-[12px]">
                      <span className="font-semibold text-[var(--text-secondary)]">BEFORE · 云端 Draft 原片</span>
                      <span className="tabular text-[11.5px] text-[var(--text-muted)]">
                        {activeItem.raw_width}×{activeItem.raw_height} · {activeItem.raw_fps?.toFixed(1) || "24.0"} fps
                      </span>
                    </div>
                    <div className="flex aspect-[9/12] max-h-[420px] w-full items-center justify-center bg-black">
                      {activeItem.raw_stream_url ? (
                        <video
                          ref={rawVideoRef}
                          src={mediaAbsoluteUrl(activeItem.raw_stream_url) || undefined}
                          controls
                          loop
                          muted
                          playsInline
                          className="h-full w-full object-contain"
                        />
                      ) : (
                        <span className="text-[12px] text-[var(--text-muted)]">无原始视频</span>
                      )}
                    </div>
                    <div className="flex items-center justify-between bg-[#101116] px-3 py-2 text-[11.5px] text-[var(--text-muted)]">
                      <span>大小：{activeItem.raw_size_bytes ? formatBytes(activeItem.raw_size_bytes) : "-"}</span>
                      <span>路由：{activeItem.provider || "-"}</span>
                    </div>
                  </div>

                  {/* AFTER: 4K / 60fps + Cinema LUT */}
                  <div className="overflow-hidden rounded-xl border border-[var(--accent-border)] bg-black">
                    <div className="flex items-center justify-between border-b border-[var(--accent-border)] bg-[var(--accent-surface)] px-3 py-2 text-[12px]">
                      <span className="font-semibold text-[var(--accent-bright)]">
                        AFTER · 本地 4080 4K/60fps 电影升格
                      </span>
                      <span className="tabular font-semibold text-emerald-300">
                        {activeItem.upscaled_width && activeItem.upscaled_height
                          ? `${activeItem.upscaled_width}×${activeItem.upscaled_height} · ${activeItem.upscaled_fps?.toFixed(1) || "60.0"} fps`
                          : "待升格"}
                      </span>
                    </div>
                    <div className="flex aspect-[9/12] max-h-[420px] w-full items-center justify-center bg-black">
                      {activeItem.upscaled_stream_url ? (
                        <video
                          ref={upVideoRef}
                          src={mediaAbsoluteUrl(activeItem.upscaled_stream_url) || undefined}
                          controls
                          loop
                          muted
                          playsInline
                          className="h-full w-full object-contain"
                        />
                      ) : (
                        <div className="px-6 text-center">
                          <Zap className="mx-auto h-7 w-7 text-[var(--accent)]" />
                          <div className="mt-2 text-[13px] font-medium text-[var(--text-primary)]">
                            尚未运行 4080 4K 升格
                          </div>
                          <button
                            type="button"
                            disabled={Boolean(runningJobId)}
                            onClick={() =>
                              activeItem.selected_take_id && void handleLaunchUpscale(activeItem.selected_take_id, true)
                            }
                            className="btn-mercury mt-3 rounded-lg px-3.5 py-1.5 text-[12.5px] font-semibold"
                          >
                            立即单镜升格为 4K/60fps
                          </button>
                        </div>
                      )}
                    </div>
                    <div className="flex items-center justify-between bg-[#101116] px-3 py-2 text-[11.5px] text-[var(--text-muted)]">
                      <span>
                        大小：{activeItem.upscaled_size_bytes ? formatBytes(activeItem.upscaled_size_bytes) : "-"}
                        {activeItem.upscaled_bitrate_mbps ? ` · ${activeItem.upscaled_bitrate_mbps} Mbps` : ""}
                      </span>
                      <span className="text-emerald-300">
                        云费：¥0.00{activeItem.upscaled_codec ? ` · ${activeItem.upscaled_codec}` : ""}
                      </span>
                    </div>
                  </div>
                </div>

                {/* FFprobe 工业质检硬核校验徽章栏 */}
                {activeItem.upscaled_media_id && (
                  <div className="rounded-xl border border-emerald-500/30 bg-emerald-500/5 p-3.5">
                    <div className="flex flex-wrap items-center justify-between gap-2 text-[12.5px]">
                      <div className="flex items-center gap-2 font-semibold text-emerald-300">
                        <CheckCircle2 className="h-4 w-4" />
                        FFprobe + Blackdetect 真机质检：{activeItem.ffprobe_verified ? "100% 达标 PASS" : "待复核"}
                      </div>
                      <span className="tabular text-[12px] text-[var(--text-secondary)]">
                        本镜预计节省云端 4K 渲染费 {formatCny(activeItem.estimated_cloud_savings_cny)}
                      </span>
                    </div>
                    <div className="mt-2.5 flex flex-wrap gap-2 text-[11.5px]">
                      <span className="tabular rounded-md border border-[var(--border-subtle)] bg-[#0b0c0f] px-2.5 py-1 text-[var(--text-primary)]">
                        分辨率：{activeItem.upscaled_width}×{activeItem.upscaled_height} (4K UHD)
                      </span>
                      <span className="tabular rounded-md border border-[var(--border-subtle)] bg-[#0b0c0f] px-2.5 py-1 text-[var(--text-primary)]">
                        实测帧率：{activeItem.upscaled_fps?.toFixed(2)} fps
                      </span>
                      <span className="tabular rounded-md border border-[var(--border-subtle)] bg-[#0b0c0f] px-2.5 py-1 text-emerald-300">
                        黑帧检测：{activeItem.black_frame_count ?? 0} 帧
                      </span>
                      <span className="rounded-md border border-[var(--border-subtle)] bg-[#0b0c0f] px-2.5 py-1 text-[var(--accent-bright)]">
                        LUT：{activeItem.lut_label || activeItem.lut_preset}
                      </span>
                      <span className="rounded-md border border-[var(--border-subtle)] bg-[#0b0c0f] px-2.5 py-1 text-[var(--text-secondary)]">
                        补帧：{activeItem.interp_engine}
                      </span>
                      <span className="rounded-md border border-[var(--border-subtle)] bg-[#0b0c0f] px-2.5 py-1 text-[var(--text-secondary)]">
                        超分：{activeItem.upscale_engine}
                      </span>
                    </div>
                  </div>
                )}
              </div>
            ) : (
              <div className="flex h-[320px] items-center justify-center text-[13px] text-[var(--text-muted)]">
                请在左侧选择一个已星标定稿的镜头查看 720p vs 4K/60fps 对比
              </div>
            )}
          </div>
        </div>
      )}
    </div>
  );
}
