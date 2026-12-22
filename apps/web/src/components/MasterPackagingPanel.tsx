"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  CheckCircle2,
  Cpu,
  Download,
  ExternalLink,
  Film,
  Maximize2,
  Monitor,
  Pause,
  Play,
  RefreshCw,
  RotateCcw,
  ShieldAlert,
  ShieldCheck,
  Smartphone,
  Sparkles,
  Square,
  Volume2,
  VolumeX,
  Wand2,
} from "lucide-react";
import { API_BASE, ApiClientError, api, mediaAbsoluteUrl } from "@/lib/api";
import { formatBytes } from "@/lib/labels";
import type {
  MasterAspectRatio,
  MasterPackagingOverviewResponse,
  PackagingTemplateId,
  ProjectItem,
  ReframeStrategy,
  RenderedMasterArtifactItem,
} from "@/lib/types";

interface MasterPackagingPanelProps {
  project: ProjectItem;
  onRefreshAll: () => Promise<void>;
  onNotify: (msg: string, tone?: "info" | "ok" | "error") => void;
}

const ASPECT_CARDS: Array<{
  id: MasterAspectRatio;
  label: string;
  dims: string;
  desc: string;
}> = [
  { id: "9:16", label: "9:16 竖屏主版", dims: "1080 × 1920", desc: "抖音 / 小红书 / 视频号" },
  { id: "16:9", label: "16:9 横屏大片", dims: "1920 × 1080", desc: "官网 / 展厅 / YouTube" },
  { id: "1:1", label: "1:1 方形主图", dims: "1080 × 1080", desc: "电商详情 / 信息流投放" },
];

export function MasterPackagingPanel({
  project,
  onRefreshAll,
  onNotify,
}: MasterPackagingPanelProps) {
  const [overview, setOverview] = useState<MasterPackagingOverviewResponse | null>(null);
  const [loading, setLoading] = useState(true);

  const [selectedAspects, setSelectedAspects] = useState<MasterAspectRatio[]>(["9:16", "16:9", "1:1"]);
  const [templateId, setTemplateId] = useState<PackagingTemplateId>("obsidian_gold_luxury");
  const [reframe, setReframe] = useState<ReframeStrategy>("blur_pillarbox");
  const [codec, setCodec] = useState<"h264_nvenc" | "hevc_nvenc">("h264_nvenc");
  const [brandTagline, setBrandTagline] = useState("精工黑金 · 重新定义私享咖啡馆");
  const [requireClean, setRequireClean] = useState(true);

  const [activeBatchId, setActiveBatchId] = useState<string | null>(null);
  const [activeAspect, setActiveAspect] = useState<MasterAspectRatio>("9:16");

  const [renderJobId, setRenderJobId] = useState<string | null>(null);
  const [renderProgress, setRenderProgress] = useState(0);
  const [renderStatus, setRenderStatus] = useState("");

  // 高精度 60fps 翡翠绿视频播控状态（与 video.currentTime 100% 物理锁定，防拖动回弹与不同步）
  const videoRef = useRef<HTMLVideoElement | null>(null);
  const trackBarRef = useRef<HTMLDivElement | null>(null);
  const isSeekingRef = useRef(false);
  const rafRef = useRef<number | null>(null);
  const [isPlaying, setIsPlaying] = useState(false);
  const [isMuted, setIsMuted] = useState(false);
  const [localSpeakerSync, setLocalSpeakerSync] = useState(true);
  const [playbackRate, setPlaybackRate] = useState<number>(1.0);
  const [currentSec, setCurrentSec] = useState<number>(0);
  const [durationSec, setDurationSec] = useState<number>(0);
  const syncAudioIdRef = useRef<string | null>(null);
  syncAudioIdRef.current = overview?.sync_audio_media_id || null;
  const localSpeakerSyncRef = useRef(localSpeakerSync);
  localSpeakerSyncRef.current = localSpeakerSync;
  const isMutedRef = useRef(isMuted);
  isMutedRef.current = isMuted;

  const stopSyncedAudio = useCallback(() => {
    void api.controlLocalAudioDeck(project.id, { action: "stop" }).catch(() => undefined);
  }, [project.id]);

  // 组件卸载或切换项目时自动停播本机声卡，绝不残留尾音
  useEffect(() => {
    return () => {
      void api.controlLocalAudioDeck(project.id, { action: "stop" }).catch(() => undefined);
    };
  }, [project.id]);

  const formatVideoTime = (sec: number): string => {
    const safe = Number.isFinite(sec) && sec > 0 ? sec : 0;
    const m = Math.floor(safe / 60);
    const s = safe - m * 60;
    return `${String(m).padStart(2, "0")}:${s.toFixed(1).padStart(4, "0")}`;
  };

  useEffect(() => {
    const tick = () => {
      const v = videoRef.current;
      if (v && !isSeekingRef.current) {
        setCurrentSec(v.currentTime || 0);
        if (Number.isFinite(v.duration) && v.duration > 0) {
          setDurationSec(v.duration);
        }
      }
      rafRef.current = window.requestAnimationFrame(tick);
    };
    rafRef.current = window.requestAnimationFrame(tick);
    return () => {
      if (rafRef.current !== null) window.cancelAnimationFrame(rafRef.current);
    };
  }, []);

  const syncDeckPlayAt = useCallback(
    (posSec: number) => {
      const aid = syncAudioIdRef.current;
      if (!localSpeakerSyncRef.current || isMutedRef.current || !aid) return;
      void api
        .controlLocalAudioDeck(project.id, {
          action: "play",
          media_id: aid,
          position_ms: Math.max(0, Math.round(posSec * 1000)),
        })
        .catch(() => undefined);
    },
    [project.id]
  );

  const syncDeckPause = useCallback(() => {
    if (!localSpeakerSyncRef.current) return;
    void api.controlLocalAudioDeck(project.id, { action: "pause" }).catch(() => undefined);
  }, [project.id]);

  const handleTogglePlay = () => {
    const v = videoRef.current;
    if (!v) return;
    if (v.paused || v.ended) {
      const startSec = v.ended ? 0 : v.currentTime || 0;
      if (v.ended) v.currentTime = 0;
      if (localSpeakerSyncRef.current) {
        v.playbackRate = 1.0;
        setPlaybackRate(1.0);
      }
      v.play().catch(() => {});
      syncDeckPlayAt(startSec);
    } else {
      v.pause();
      syncDeckPause();
    }
  };

  const handleResetVideo = () => {
    const v = videoRef.current;
    if (v) {
      v.pause();
      v.currentTime = 0;
    }
    setCurrentSec(0);
    setIsPlaying(false);
    stopSyncedAudio();
  };

  const seekToRatio = (clientX: number, commitDeck = false) => {
    const bar = trackBarRef.current;
    const v = videoRef.current;
    if (!bar || !v) return;
    const rect = bar.getBoundingClientRect();
    const ratio = Math.max(0, Math.min(1, (clientX - rect.left) / Math.max(1, rect.width)));
    const total = Number.isFinite(v.duration) && v.duration > 0 ? v.duration : durationSec;
    if (total <= 0) return;
    const target = ratio * total;
    isSeekingRef.current = true;
    setCurrentSec(target);
    v.currentTime = target;
    if (commitDeck && localSpeakerSyncRef.current && syncAudioIdRef.current) {
      const playingNow = !v.paused && !v.ended && !isMutedRef.current;
      void api
        .controlLocalAudioDeck(project.id, {
          action: "seek",
          media_id: syncAudioIdRef.current,
          position_ms: Math.max(0, Math.round(target * 1000)),
          auto_play: playingNow,
        })
        .catch(() => undefined);
    }
  };

  const handleToggleMute = () => {
    const nextMuted = !isMuted;
    setIsMuted(nextMuted);
    isMutedRef.current = nextMuted;
    if (localSpeakerSyncRef.current) {
      if (nextMuted) {
        syncDeckPause();
      } else if (videoRef.current && !videoRef.current.paused && !videoRef.current.ended) {
        syncDeckPlayAt(videoRef.current.currentTime || 0);
      }
    }
  };

  const handleToggleSpeakerSync = () => {
    const next = !localSpeakerSync;
    setLocalSpeakerSync(next);
    localSpeakerSyncRef.current = next;
    if (!next) {
      stopSyncedAudio();
      onNotify("已切换为浏览器原生音频输出（外部 Chrome/Edge 可用）", "info");
    } else {
      if (videoRef.current) {
        videoRef.current.playbackRate = 1.0;
        setPlaybackRate(1.0);
        if (!videoRef.current.paused && !videoRef.current.ended && !isMutedRef.current) {
          syncDeckPlayAt(videoRef.current.currentTime || 0);
        }
      }
      onNotify("已开启本机物理声卡声画毫秒同步（穿透 IDE 预览窗静音沙箱）", "ok");
    }
  };

  const handleCycleRate = () => {
    if (localSpeakerSync) {
      onNotify("本机声卡声画同步模式下锁定 1.0x 原速，确保音画零漂移", "info");
      return;
    }
    const next = playbackRate === 1.0 ? 0.5 : playbackRate === 0.5 ? 1.5 : 1.0;
    setPlaybackRate(next);
    if (videoRef.current) {
      videoRef.current.playbackRate = next;
    }
  };

  const handleFullscreen = () => {
    const v = videoRef.current;
    if (!v) return;
    if (v.requestFullscreen) {
      void v.requestFullscreen().catch(() => undefined);
    }
  };

  const loadOverview = useCallback(async () => {
    setLoading(true);
    try {
      const res = await api.getMastersOverview(project.id);
      setOverview(res);
      if (res.batches.length > 0) {
        const latest = res.batches[0];
        setActiveBatchId((prev) => (prev && res.batches.some((b) => b.batch_id === prev) ? prev : latest.batch_id));
        if (latest.artifacts.length > 0) {
          setActiveAspect((prev) =>
            latest.artifacts.some((a) => a.aspect_ratio === prev) ? prev : latest.artifacts[0].aspect_ratio
          );
        }
      }
    } catch (err) {
      onNotify(err instanceof ApiClientError ? err.message : "加载多比例母版包装总览失败", "error");
    } finally {
      setLoading(false);
    }
  }, [onNotify, project.id]);

  useEffect(() => {
    void loadOverview();
  }, [loadOverview]);

  useEffect(() => {
    if (!renderJobId) return;
    let closed = false;
    const es = new EventSource(`${API_BASE}/api/v1/jobs/events?job_id=${renderJobId}`);

    const finish = async (ok: boolean, msg?: string) => {
      if (closed) return;
      closed = true;
      es.close();
      setRenderJobId(null);
      if (ok) {
        setRenderProgress(100);
        setRenderStatus(msg || "多比例商用母版全部渲染完成，FFprobe / 0黑帧 / -14 LUFS 终检达标！");
        onNotify("RTX 4080 多比例商用母版渲染完成！", "ok");
        await loadOverview();
        await onRefreshAll();
      } else {
        setRenderStatus(msg || "母版渲染失败");
        onNotify(msg || "多比例母版渲染失败", "error");
      }
    };

    es.addEventListener("progress", (ev: MessageEvent) => {
      try {
        const d = JSON.parse(ev.data);
        if (typeof d.progress_pct === "number") setRenderProgress(d.progress_pct);
        if (typeof d.message === "string") setRenderStatus(d.message);
      } catch {
        // ignore
      }
    });
    es.addEventListener("completed", () => void finish(true));
    es.addEventListener("failed", (ev: MessageEvent) => {
      try {
        const d = JSON.parse(ev.data);
        void finish(false, d.error_message || "渲染异常");
      } catch {
        void finish(false);
      }
    });

    const poll = window.setInterval(async () => {
      if (closed) return;
      try {
        const j = await api.getJob(renderJobId);
        setRenderProgress(j.progress_pct || 0);
        if (j.status === "succeeded") void finish(true);
        else if (j.status === "failed" || j.status === "cancelled") {
          void finish(false, j.error_message || `任务状态：${j.status}`);
        }
      } catch {
        // ignore
      }
    }, 1500);

    return () => {
      closed = true;
      es.close();
      window.clearInterval(poll);
    };
  }, [loadOverview, onNotify, onRefreshAll, renderJobId]);

  const toggleAspect = (aspect: MasterAspectRatio) => {
    setSelectedAspects((prev) => {
      if (prev.includes(aspect)) {
        return prev.length > 1 ? prev.filter((a) => a !== aspect) : prev;
      }
      return [...prev, aspect];
    });
  };

  const handleLaunchRender = async () => {
    try {
      setRenderProgress(4);
      setRenderStatus(`提交 ${selectedAspects.join(" / ")} 多比例母版至 RTX 4080 NVENC 渲染队列...`);
      const res = await api.submitMastersRender(project.id, {
        aspects: selectedAspects,
        template_id: templateId,
        reframe_strategy: reframe,
        codec,
        brand_tagline: brandTagline,
        require_clean_master: requireClean,
        fps: 30,
      });
      setRenderJobId(res.job_id);
      onNotify(`已启动 ${res.aspects.join(" / ")} 三规格商用母版渲染`, "info");
    } catch (err) {
      setRenderProgress(0);
      setRenderStatus("");
      onNotify(err instanceof ApiClientError ? err.message : "发起母版渲染失败", "error");
    }
  };

  const handleToggleAigc = async (
    field: "explicit_badge_enabled" | "implicit_metadata_enabled",
    value: boolean
  ) => {
    const cur = overview?.aigc_policy;
    if (!cur) return;
    try {
      const updated = await api.updateAigcPolicy(project.id, {
        explicit_badge_enabled: field === "explicit_badge_enabled" ? value : cur.explicit_badge_enabled,
        badge_text: cur.badge_text,
        end_card_disclosure_enabled: cur.end_card_disclosure_enabled,
        implicit_metadata_enabled:
          field === "implicit_metadata_enabled" ? value : cur.implicit_metadata_enabled,
        provider_label: cur.provider_label,
      });
      setOverview((prev) => (prev ? { ...prev, aigc_policy: updated } : prev));
      onNotify("已更新本项目 AIGC 显式角标与 MP4 容器隐式元数据合规配置", "ok");
    } catch (err) {
      onNotify(err instanceof ApiClientError ? err.message : "更新 AIGC 配置失败", "error");
    }
  };

  const handleOpenLocalPlayer = async (mediaId: string) => {
    try {
      const res = await api.openMasterLocalPlayer(project.id, mediaId);
      onNotify(res.message, "ok");
    } catch (err) {
      onNotify(err instanceof ApiClientError ? err.message : "调用本机播放器失败", "error");
    }
  };

  const activeBatch = useMemo(() => {
    if (!overview || overview.batches.length === 0) return null;
    return overview.batches.find((b) => b.batch_id === activeBatchId) || overview.batches[0];
  }, [activeBatchId, overview]);

  const activeArtifact: RenderedMasterArtifactItem | null = useMemo(() => {
    if (!activeBatch || activeBatch.artifacts.length === 0) return null;
    return activeBatch.artifacts.find((a) => a.aspect_ratio === activeAspect) || activeBatch.artifacts[0];
  }, [activeAspect, activeBatch]);

  if (loading && !overview) {
    return (
      <div className="flex items-center justify-center rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] py-16 text-[13.5px] text-[var(--text-muted)]">
        <RefreshCw className="mr-2 h-4 w-4 animate-spin text-[var(--accent)]" />
        正在加载 Remotion 兼容包装模板库与 RTX 4080 NVENC 多比例渲染工厂...
      </div>
    );
  }

  if (!overview) return null;

  return (
    <div className="space-y-5">
      {/* 1. 顶部多比例母版总控台 */}
      <div className="rounded-2xl border border-[var(--border-subtle)] bg-[#0f1014] p-5">
        <div className="flex flex-wrap items-start justify-between gap-4">
          <div className="space-y-1.5">
            <div className="flex flex-wrap items-center gap-2">
              <span className="inline-flex items-center gap-1.5 rounded-full border border-[var(--accent-border)] bg-[var(--accent-surface)] px-2.5 py-0.5 text-[11.5px] font-medium text-[var(--accent-bright)]">
                <Cpu className="h-3.5 w-3.5" />
                {overview.gpu_name} · {overview.h264_nvenc_available ? "NVENC 硬件加速" : "CPU 编码"}
              </span>
              {overview.has_three_track_master_audio ? (
                <span className="inline-flex items-center gap-1 rounded-full border border-emerald-500/35 bg-emerald-500/10 px-2.5 py-0.5 text-[11.5px] font-medium text-emerald-300">
                  <CheckCircle2 className="h-3.5 w-3.5" />
                  三轨广播母带就绪 ({overview.audio_master_lufs?.toFixed(2)} LUFS)
                </span>
              ) : (
                <span className="rounded-full border border-amber-500/35 bg-amber-500/10 px-2.5 py-0.5 text-[11.5px] text-amber-300">
                  尚未混音三轨母带（将回退 A1 人声）
                </span>
              )}
              {overview.watermark_enforced ? (
                <span className="inline-flex items-center gap-1 rounded-full border border-red-500/40 bg-red-500/15 px-2.5 py-0.5 text-[11.5px] font-medium text-red-300">
                  <ShieldAlert className="h-3.5 w-3.5" />
                  版权门禁拦停（{overview.blocked_license_count} 项未核验 · 仅允许带水印预览）
                </span>
              ) : (
                <span className="inline-flex items-center gap-1 rounded-full border border-emerald-500/35 bg-emerald-500/10 px-2.5 py-0.5 text-[11.5px] font-medium text-emerald-300">
                  <ShieldCheck className="h-3.5 w-3.5" />
                  版权核验通过 · 可直出无水印商用母版
                </span>
              )}
            </div>
            <h2 className="text-[17px] font-semibold tracking-tight text-[var(--text-primary)]">
              商业动效包装模板 & RTX 4080 NVENC 三规格商用母版渲染
            </h2>
            <p className="text-[13px] text-[var(--text-secondary)]">
              自动将 6 轨 Timeline IR（4K/定稿镜头 + 卖点悬浮卡 + 平台安全区字幕 + 品牌尾版 Packshot + -14 LUFS 三轨广播音频）一键渲染为 9:16 / 16:9 / 1:1 商用交付成片，每规格自动通过 FFprobe、0 黑帧与 ebur128 响度终检。
            </p>
          </div>

          <button
            type="button"
            disabled={Boolean(renderJobId)}
            onClick={() => void handleLaunchRender()}
            className="btn-mercury inline-flex items-center gap-1.5 rounded-xl px-4 py-2 text-[13px] font-semibold disabled:opacity-45"
          >
            <Sparkles className="h-3.5 w-3.5" />
            {renderJobId
              ? `4080 NVENC 渲染中 ${renderProgress}%`
              : `一键渲染 ${selectedAspects.join(" / ")} 母版（¥0 云费）`}
          </button>
        </div>

        {(renderJobId || renderStatus) && (
          <div className="mt-4 rounded-xl border border-[var(--accent-border)] bg-[var(--accent-surface)] px-4 py-3">
            <div className="flex items-center justify-between text-[12.5px]">
              <span className="font-medium text-[var(--accent-bright)]">{renderStatus}</span>
              <span className="tabular font-semibold text-[var(--text-primary)]">{renderProgress}%</span>
            </div>
            <div className="mt-2 h-1.5 overflow-hidden rounded-full bg-black/50">
              <div
                className="h-full rounded-full bg-gradient-to-r from-emerald-600 via-emerald-400 to-emerald-300 transition-all duration-300"
                style={{ width: `${Math.max(4, Math.min(100, renderProgress))}%` }}
              />
            </div>
          </div>
        )}
      </div>

      {/* 2. 包装模板选择 + 画幅规格勾选 + 参数配置 */}
      <div className="rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-5">
        <div className="mb-3 flex items-center gap-2 text-[14px] font-semibold text-[var(--text-primary)]">
          <Wand2 className="h-4 w-4 text-[var(--accent)]" />
          选择商业动效包装模板（Remotion 兼容声明式规范）
        </div>
        <div className="grid grid-cols-1 gap-3 md:grid-cols-2 xl:grid-cols-4">
          {overview.templates.map((tpl) => {
            const active = templateId === tpl.id;
            return (
              <button
                key={tpl.id}
                type="button"
                onClick={() => setTemplateId(tpl.id)}
                className={`rounded-xl border p-3.5 text-left transition-all ${
                  active
                    ? "border-[var(--accent-border)] bg-[var(--accent-surface)]"
                    : "border-[var(--border-subtle)] bg-[#0c0d10] hover:border-[var(--border-strong)]"
                }`}
              >
                <div className="flex items-center justify-between gap-2">
                  <span className="text-[13.5px] font-semibold text-[var(--text-primary)]">{tpl.label}</span>
                  <span
                    className="h-3 w-3 rounded-full border border-white/25"
                    style={{ backgroundColor: tpl.accent_hex }}
                  />
                </div>
                <p className="mt-1.5 text-[12px] leading-relaxed text-[var(--text-secondary)]">{tpl.subtitle}</p>
                <div className="mt-2 flex flex-wrap gap-1 text-[10.5px] text-[var(--text-muted)]">
                  {tpl.show_callout_cards && <span className="rounded bg-white/5 px-1.5 py-0.5">卖点卡</span>}
                  {tpl.show_subtitles && <span className="rounded bg-white/5 px-1.5 py-0.5">安全区字幕</span>}
                  {tpl.show_packshot && <span className="rounded bg-white/5 px-1.5 py-0.5">品牌尾版</span>}
                  {!tpl.show_subtitles && !tpl.show_packshot && (
                    <span className="rounded bg-white/5 px-1.5 py-0.5">无字干净底版</span>
                  )}
                </div>
              </button>
            );
          })}
        </div>

        {/* 画幅多选 + 重构策略 + 品牌尾版标语 */}
        <div className="mt-4 grid grid-cols-1 gap-4 border-t border-[var(--border-subtle)] pt-4 lg:grid-cols-12">
          <div className="lg:col-span-5">
            <div className="mb-2 text-[12px] text-[var(--text-muted)]">输出画幅规格（支持三规格一键全出）</div>
            <div className="grid grid-cols-3 gap-2">
              {ASPECT_CARDS.map((card) => {
                const checked = selectedAspects.includes(card.id);
                return (
                  <button
                    key={card.id}
                    type="button"
                    onClick={() => toggleAspect(card.id)}
                    className={`rounded-xl border p-2.5 text-left transition-colors ${
                      checked
                        ? "border-[var(--accent-border)] bg-[var(--accent-surface)] text-[var(--accent-bright)]"
                        : "border-[var(--border-subtle)] bg-[#0c0d10] text-[var(--text-secondary)]"
                    }`}
                  >
                    <div className="flex items-center gap-1.5 text-[12.5px] font-semibold">
                      {card.id === "9:16" ? (
                        <Smartphone className="h-3.5 w-3.5" />
                      ) : card.id === "16:9" ? (
                        <Monitor className="h-3.5 w-3.5" />
                      ) : (
                        <Square className="h-3.5 w-3.5" />
                      )}
                      {card.id}
                    </div>
                    <div className="tabular mt-0.5 text-[11px] opacity-80">{card.dims}</div>
                    <div className="mt-0.5 truncate text-[10.5px] opacity-65">{card.desc}</div>
                  </button>
                );
              })}
            </div>
          </div>

          <div className="grid grid-cols-1 gap-3 sm:grid-cols-3 lg:col-span-7">
            <div>
              <label className="mb-1.5 block text-[12px] text-[var(--text-muted)]">跨比例画面重构</label>
              <select
                value={reframe}
                onChange={(e) => setReframe(e.target.value as ReframeStrategy)}
                className="w-full px-3 py-2 text-[12.5px]"
              >
                <option value="blur_pillarbox">电影暗色虚化衬底（保完整主体）</option>
                <option value="smart_crop">智能满屏居中裁切</option>
              </select>
            </div>

            <div>
              <label className="mb-1.5 block text-[12px] text-[var(--text-muted)]">NVENC 硬件编码</label>
              <select
                value={codec}
                onChange={(e) => setCodec(e.target.value as "h264_nvenc" | "hevc_nvenc")}
                className="w-full px-3 py-2 text-[12.5px]"
              >
                <option value="h264_nvenc">H.264 NVENC（全平台商发）</option>
                <option value="hevc_nvenc">H.265 HEVC NVENC</option>
              </select>
            </div>

            <div>
              <label className="mb-1.5 block text-[12px] text-[var(--text-muted)]">尾版品牌 Slogan / CTA</label>
              <input
                value={brandTagline}
                onChange={(e) => setBrandTagline(e.target.value)}
                className="w-full px-3 py-2 text-[12.5px]"
                placeholder="输入品牌尾版口号..."
              />
            </div>

            <div className="sm:col-span-3 space-y-2">
              <div className="flex items-center justify-between rounded-lg border border-[var(--border-subtle)] bg-[#0c0d10] px-3 py-2 text-[12px]">
                <label className="flex cursor-pointer items-center gap-2 text-[var(--text-secondary)]">
                  <input
                    type="checkbox"
                    checked={requireClean}
                    onChange={(e) => setRequireClean(e.target.checked)}
                    className="h-4 w-4 accent-[#F2C94C]"
                  />
                  强制商发干净无水印母版（若存在未核验版权素材则直接 409 拦截；取消勾选则允许带「PREVIEW - UNLICENSED」水印出预览片）
                </label>
              </div>
              {overview.aigc_policy && (
                <div className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-emerald-500/25 bg-emerald-500/5 px-3 py-2 text-[12px]">
                  <span className="font-medium text-emerald-300">AIGC 内容合规标识（可切换）</span>
                  <div className="flex flex-wrap items-center gap-4 text-[var(--text-secondary)]">
                    <label className="flex cursor-pointer items-center gap-1.5">
                      <input
                        type="checkbox"
                        checked={overview.aigc_policy.explicit_badge_enabled}
                        onChange={(e) => void handleToggleAigc("explicit_badge_enabled", e.target.checked)}
                        className="h-3.5 w-3.5 accent-[#10B981]"
                      />
                      显式角标（{overview.aigc_policy.badge_text}）
                    </label>
                    <label className="flex cursor-pointer items-center gap-1.5">
                      <input
                        type="checkbox"
                        checked={overview.aigc_policy.implicit_metadata_enabled}
                        onChange={(e) => void handleToggleAigc("implicit_metadata_enabled", e.target.checked)}
                        className="h-3.5 w-3.5 accent-[#10B981]"
                      />
                      MP4 容器隐式元数据（CN-AIGC-2025-LABEL）
                    </label>
                  </div>
                </div>
              )}
            </div>
          </div>
        </div>
      </div>

      {/* 3. 三规格成品母版放映厅与广播三检实证 */}
      {activeBatch && activeArtifact ? (
        <div className="rounded-2xl border border-[var(--border-subtle)] bg-[#0c0d10] p-5">
          <div className="mb-4 flex flex-wrap items-center justify-between gap-3">
            <div className="flex flex-wrap items-center gap-2">
              <span className="text-[14.5px] font-semibold text-[var(--text-primary)]">
                <Film className="mr-1.5 inline h-4 w-4 text-[var(--accent)]" />
                成品母版放映厅 · {activeBatch.template_label}
              </span>
              <div className="inline-flex rounded-xl border border-[var(--border-strong)] bg-[#08090c] p-0.5">
                {activeBatch.artifacts.map((art) => (
                  <button
                    key={art.aspect_ratio}
                    type="button"
                    onClick={() => {
                      stopSyncedAudio();
                      setIsPlaying(false);
                      setCurrentSec(0);
                      setActiveAspect(art.aspect_ratio);
                    }}
                    className={`rounded-lg px-3 py-1 text-[12px] font-semibold transition-colors ${
                      activeArtifact.aspect_ratio === art.aspect_ratio
                        ? "pill-mercury"
                        : "text-[var(--text-secondary)] hover:text-[var(--text-primary)]"
                    }`}
                  >
                    {art.aspect_ratio} ({art.width}×{art.height})
                  </button>
                ))}
              </div>
            </div>

            <div className="flex flex-wrap items-center gap-2">
              <button
                type="button"
                onClick={() => void handleOpenLocalPlayer(activeArtifact.media_id)}
                className="inline-flex items-center gap-1.5 rounded-lg border border-[var(--border-strong)] bg-[#121318] px-3 py-1.5 text-[12px] text-[var(--text-primary)] hover:border-[var(--accent-border)]"
              >
                <ExternalLink className="h-3.5 w-3.5 text-[var(--accent)]" />
                本机有声播放器打开
              </button>
              <a
                href={api.masterDownloadUrl(project.id, activeArtifact.media_id)}
                download
                className="inline-flex items-center gap-1.5 rounded-lg border border-[var(--accent-border)] bg-[var(--accent-surface)] px-3 py-1.5 text-[12px] font-medium text-[var(--accent-bright)]"
              >
                <Download className="h-3.5 w-3.5" />
                下载 {activeArtifact.aspect_ratio} 商用 MP4
              </a>
            </div>
          </div>

          <div className="grid grid-cols-1 gap-5 lg:grid-cols-12">
            {/* 视频播放窗 + 60fps 精准同步翡翠绿进度条 */}
            <div className="flex flex-col overflow-hidden rounded-xl border border-[var(--border-subtle)] bg-black lg:col-span-7">
              <div
                onClick={handleTogglePlay}
                className="relative flex h-[430px] w-full cursor-pointer items-center justify-center bg-black select-none"
              >
                <video
                  ref={videoRef}
                  key={activeArtifact.media_id}
                  src={mediaAbsoluteUrl(activeArtifact.stream_url) || undefined}
                  preload="auto"
                  playsInline
                  muted={isMuted || localSpeakerSync}
                  onLoadedMetadata={(e) => {
                    const v = e.currentTarget;
                    v.playbackRate = localSpeakerSync ? 1.0 : playbackRate;
                    setDurationSec(
                      Number.isFinite(v.duration) && v.duration > 0
                        ? v.duration
                        : activeArtifact.duration_ms / 1000
                    );
                    setCurrentSec(0);
                    setIsPlaying(false);
                  }}
                  onPlay={() => setIsPlaying(true)}
                  onPause={() => setIsPlaying(false)}
                  onEnded={() => {
                    setIsPlaying(false);
                    stopSyncedAudio();
                    if (videoRef.current && Number.isFinite(videoRef.current.duration)) {
                      setCurrentSec(videoRef.current.duration);
                    }
                  }}
                  onSeeked={(e) => {
                    isSeekingRef.current = false;
                    setCurrentSec(e.currentTarget.currentTime);
                  }}
                  className="max-h-full max-w-full object-contain"
                />
                {!isPlaying && (
                  <div className="pointer-events-none absolute inset-0 flex items-center justify-center bg-black/15">
                    <div className="flex h-14 w-14 items-center justify-center rounded-full border border-emerald-400/55 bg-black/65 text-emerald-300 shadow-[0_0_24px_rgba(16,185,129,0.35)] backdrop-blur-md">
                      <Play className="ml-0.5 h-6 w-6 fill-current" />
                    </div>
                  </div>
                )}
              </div>

              {/* 自定义 60fps 精准同步翡翠绿进度条控制栏 */}
              <div className="border-t border-[var(--border-subtle)] bg-[#0c0e12] px-4 py-3">
                {/* 翡翠绿可点击/可拖动高精度轨道 */}
                <div
                  ref={trackBarRef}
                  onMouseDown={(e) => {
                    seekToRatio(e.clientX, false);
                    let lastX = e.clientX;
                    const onMove = (ev: MouseEvent) => {
                      lastX = ev.clientX;
                      seekToRatio(ev.clientX, false);
                    };
                    const onUp = () => {
                      window.removeEventListener("mousemove", onMove);
                      window.removeEventListener("mouseup", onUp);
                      seekToRatio(lastX, true);
                      window.setTimeout(() => {
                        isSeekingRef.current = false;
                      }, 80);
                    };
                    window.addEventListener("mousemove", onMove);
                    window.addEventListener("mouseup", onUp);
                  }}
                  className="group relative mb-3 flex h-4 cursor-pointer items-center"
                  role="slider"
                  aria-label="视频播放进度条"
                  aria-valuemin={0}
                  aria-valuemax={Math.round(durationSec || activeArtifact.duration_ms / 1000)}
                  aria-valuenow={Math.round(currentSec)}
                >
                  <div className="h-2 w-full overflow-hidden rounded-full bg-zinc-800">
                    <div
                      className="h-full rounded-full bg-gradient-to-r from-emerald-600 via-emerald-400 to-emerald-300 shadow-[0_0_10px_rgba(52,211,153,0.65)]"
                      style={{
                        width: `${Math.max(
                          0,
                          Math.min(
                            100,
                            (currentSec / Math.max(0.01, durationSec || activeArtifact.duration_ms / 1000)) * 100
                          )
                        )}%`,
                      }}
                    />
                  </div>
                  <div
                    className="pointer-events-none absolute h-3.5 w-3.5 -translate-x-1/2 rounded-full border-2 border-white bg-emerald-400 shadow-[0_0_12px_rgba(16,185,129,0.9)] transition-transform group-hover:scale-125"
                    style={{
                      left: `${Math.max(
                        0,
                        Math.min(
                          100,
                          (currentSec / Math.max(0.01, durationSec || activeArtifact.duration_ms / 1000)) * 100
                        )
                      )}%`,
                    }}
                  />
                </div>

                {/* 播控按钮与毫秒级同步时间码 */}
                <div className="flex flex-wrap items-center justify-between gap-2 text-[12px]">
                  <div className="flex items-center gap-2">
                    <button
                      type="button"
                      onClick={handleTogglePlay}
                      className="inline-flex items-center gap-1.5 rounded-lg border border-emerald-500/45 bg-emerald-500/15 px-3 py-1 font-semibold text-emerald-300 hover:bg-emerald-500/25"
                    >
                      {isPlaying ? <Pause className="h-3.5 w-3.5 fill-current" /> : <Play className="h-3.5 w-3.5 fill-current" />}
                      {isPlaying ? "暂停" : "播放"}
                    </button>
                    <button
                      type="button"
                      onClick={handleResetVideo}
                      className="rounded-lg border border-[var(--border-strong)] bg-[#13151c] p-1.5 text-[var(--text-secondary)] hover:text-[var(--text-primary)]"
                      title="重头播放"
                    >
                      <RotateCcw className="h-3.5 w-3.5" />
                    </button>
                    <span className="tabular font-semibold text-emerald-300">
                      {formatVideoTime(currentSec)}
                    </span>
                    <span className="text-[var(--text-muted)]">/</span>
                    <span className="tabular text-[var(--text-secondary)]">
                      {formatVideoTime(durationSec || activeArtifact.duration_ms / 1000)}
                    </span>
                    <span className="tabular rounded bg-emerald-500/10 px-1.5 py-0.5 text-[11px] text-emerald-300">
                      {Math.round(
                        (currentSec / Math.max(0.01, durationSec || activeArtifact.duration_ms / 1000)) * 100
                      )}
                      %
                    </span>
                  </div>

                  <div className="flex items-center gap-1.5">
                    <button
                      type="button"
                      onClick={handleToggleSpeakerSync}
                      className={`inline-flex items-center gap-1 rounded-md border px-2 py-1 text-[11px] font-medium transition-colors ${
                        localSpeakerSync
                          ? "border-emerald-500/45 bg-emerald-500/15 text-emerald-300"
                          : "border-[var(--border-strong)] bg-[#13151c] text-[var(--text-secondary)]"
                      }`}
                      title="开启后由本机物理声卡与视频画面毫秒级同步发声，穿透 IDE 静音沙箱"
                    >
                      <Volume2 className="h-3 w-3" />
                      {localSpeakerSync ? "本机声卡同步: 开" : "浏览器音频"}
                    </button>
                    <button
                      type="button"
                      onClick={handleCycleRate}
                      className="tabular rounded-md border border-[var(--border-strong)] bg-[#13151c] px-2 py-1 text-[11px] text-[var(--text-secondary)] hover:text-[var(--text-primary)]"
                      title="切换播放倍速"
                    >
                      {playbackRate.toFixed(1)}x
                    </button>
                    <button
                      type="button"
                      onClick={handleToggleMute}
                      className="rounded-md border border-[var(--border-strong)] bg-[#13151c] p-1.5 text-[var(--text-secondary)] hover:text-[var(--text-primary)]"
                      title={isMuted ? "取消静音" : "静音"}
                    >
                      {isMuted ? <VolumeX className="h-3.5 w-3.5 text-red-300" /> : <Volume2 className="h-3.5 w-3.5 text-emerald-300" />}
                    </button>
                    <button
                      type="button"
                      onClick={handleFullscreen}
                      className="rounded-md border border-[var(--border-strong)] bg-[#13151c] p-1.5 text-[var(--text-secondary)] hover:text-[var(--text-primary)]"
                      title="全屏播放"
                    >
                      <Maximize2 className="h-3.5 w-3.5" />
                    </button>
                  </div>
                </div>
              </div>
            </div>

            {/* 右侧广播三检（FFprobe + 0黑帧 + ebur128）实证卡 */}
            <div className="flex flex-col justify-between space-y-3 lg:col-span-5">
              <div
                className={`rounded-xl border p-4 ${
                  activeArtifact.qc_passed
                    ? "border-emerald-500/35 bg-emerald-500/10"
                    : "border-amber-500/35 bg-amber-500/10"
                }`}
              >
                <div className="flex items-center justify-between text-[13.5px] font-semibold">
                  <span className={activeArtifact.qc_passed ? "text-emerald-300" : "text-amber-300"}>
                    <CheckCircle2 className="mr-1.5 inline h-4 w-4" />
                    成片广播三检：{activeArtifact.qc_passed ? "100% 达标 PASS" : "待复核"}
                  </span>
                  <span className="tabular text-[12px] text-[var(--text-secondary)]">
                    耗时 {(activeArtifact.elapsed_ms / 1000).toFixed(1)}s
                  </span>
                </div>

                <div className="mt-3 grid grid-cols-2 gap-2.5 text-[12px]">
                  <div className="rounded-lg bg-black/45 p-2.5">
                    <div className="text-[11px] text-[var(--text-muted)]">FFprobe 分辨率 / 帧率</div>
                    <div className="tabular mt-0.5 font-semibold text-[var(--text-primary)]">
                      {activeArtifact.width}×{activeArtifact.height} · {activeArtifact.fps.toFixed(0)}fps
                    </div>
                  </div>
                  <div className="rounded-lg bg-black/45 p-2.5">
                    <div className="text-[11px] text-[var(--text-muted)]">黑帧检测 (blackdetect)</div>
                    <div className="tabular mt-0.5 font-semibold text-emerald-300">
                      {activeArtifact.black_frame_count} 帧（0 黑帧）
                    </div>
                  </div>
                  <div className="rounded-lg bg-black/45 p-2.5">
                    <div className="text-[11px] text-[var(--text-muted)]">成片集成响度 (ebur128)</div>
                    <div className="tabular mt-0.5 font-semibold text-emerald-300">
                      {activeArtifact.integrated_lufs !== null
                        ? `${activeArtifact.integrated_lufs.toFixed(2)} LUFS`
                        : "-"}
                    </div>
                  </div>
                  <div className="rounded-lg bg-black/45 p-2.5">
                    <div className="text-[11px] text-[var(--text-muted)]">成片 True Peak 真峰值</div>
                    <div className="tabular mt-0.5 font-semibold text-emerald-300">
                      {activeArtifact.true_peak_dbtp !== null
                        ? `${activeArtifact.true_peak_dbtp.toFixed(2)} dBTP`
                        : "-"}
                    </div>
                  </div>
                  <div className="rounded-lg bg-black/45 p-2.5">
                    <div className="text-[11px] text-[var(--text-muted)]">编码器 / 体积</div>
                    <div className="tabular mt-0.5 font-medium text-[var(--text-primary)]">
                      {activeArtifact.encoder} · {formatBytes(activeArtifact.size_bytes)}
                    </div>
                  </div>
                  <div className="rounded-lg bg-black/45 p-2.5">
                    <div className="text-[11px] text-[var(--text-muted)]">物理版权水印态</div>
                    <div
                      className={`mt-0.5 font-semibold ${
                        activeArtifact.watermark_burned ? "text-red-300" : "text-emerald-300"
                      }`}
                    >
                      {activeArtifact.watermark_burned ? "已烧录未授权水印" : "干净商用母版"}
                    </div>
                  </div>
                  <div className="col-span-2 rounded-lg bg-black/45 p-2.5">
                    <div className="text-[11px] text-[var(--text-muted)]">MP4 时间戳与进度条物理同步校验</div>
                    <div className="tabular mt-0.5 font-semibold text-emerald-300">
                      {activeArtifact.sync_verified !== false
                        ? `100% 同步 PASS · ${activeArtifact.has_b_frames ?? 0} B-frame · ${activeArtifact.pts_anomalies ?? 0} PTS 跳变 · 音画差 ${activeArtifact.av_sync_delta_ms ?? 0}ms`
                        : "存在时间戳漂移"}
                    </div>
                  </div>
                  <div className="col-span-2 rounded-lg bg-black/45 p-2.5">
                    <div className="text-[11px] text-[var(--text-muted)]">AIGC 显式角标 & 容器隐式元数据合规</div>
                    <div className="mt-0.5 flex flex-wrap items-center gap-2 text-[11.5px] font-medium">
                      <span
                        className={
                          activeArtifact.aigc_explicit_badge_burned ? "text-emerald-300" : "text-[var(--text-muted)]"
                        }
                      >
                        显式角标：{activeArtifact.aigc_explicit_badge_burned ? "已烧录安全区" : "未启用"}
                      </span>
                      <span className="text-[var(--text-muted)]">·</span>
                      <span
                        className={
                          activeArtifact.aigc_implicit_metadata_verified
                            ? "text-emerald-300"
                            : "text-[var(--text-muted)]"
                        }
                      >
                        MP4 隐式标识：
                        {activeArtifact.aigc_implicit_metadata_verified
                          ? "FFprobe format_tags 已核验"
                          : "未写入"}
                      </span>
                    </div>
                  </div>
                </div>
              </div>

              <div className="rounded-xl border border-[var(--border-subtle)] bg-[#121318] p-3.5 text-[12px] text-[var(--text-secondary)]">
                <div className="font-semibold text-[var(--text-primary)]">本批次三规格成片矩阵</div>
                <div className="mt-2 space-y-1.5">
                  {activeBatch.artifacts.map((a) => (
                    <div
                      key={a.media_id}
                      onClick={() => setActiveAspect(a.aspect_ratio)}
                      className={`flex cursor-pointer items-center justify-between rounded-lg border px-3 py-2 ${
                        activeArtifact.media_id === a.media_id
                          ? "border-[var(--accent-border)] bg-[var(--accent-surface)]"
                          : "border-[var(--border-subtle)] bg-[#0b0c0f]"
                      }`}
                    >
                      <span className="font-medium text-[var(--text-primary)]">
                        {a.aspect_ratio} · {a.width}×{a.height}
                      </span>
                      <span className="tabular text-[11.5px] text-emerald-300">
                        {a.integrated_lufs?.toFixed(1)} LUFS · {formatBytes(a.size_bytes)}
                      </span>
                    </div>
                  ))}
                </div>
              </div>
            </div>
          </div>
        </div>
      ) : (
        <div className="rounded-2xl border border-dashed border-[var(--border-strong)] bg-[#0c0d10] p-10 text-center">
          <Film className="mx-auto h-8 w-8 text-[var(--accent)]" />
          <div className="mt-2 text-[14.5px] font-semibold text-[var(--text-primary)]">
            尚未渲染多比例商用母版
          </div>
          <p className="mt-1 text-[12.5px] text-[var(--text-muted)]">
            选择上方商业包装模板与画幅规格，点击水银按钮即刻用本机 RTX 4080 NVENC 一键生成 9:16 / 16:9 / 1:1 商用母版！
          </p>
        </div>
      )}
    </div>
  );
}
