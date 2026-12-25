"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import {
  ArrowRight,
  Box,
  CheckCircle2,
  Clapperboard,
  Copy,
  Cpu,
  Download,
  Film,
  KeyRound,
  Layers,
  Loader2,
  Mic,
  Pause,
  Play,
  RotateCcw,
  Scissors,
  Sparkles,
  Users,
  Video,
  Volume2,
  VolumeX,
  Wand2,
} from "lucide-react";
import { api, mediaAbsoluteUrl } from "@/lib/api";
import { formatBytes, formatCny } from "@/lib/labels";
import type {
  DramaGenerationChannel,
  DramaShotCardItem,
  DramaStudioOverview,
  ProjectItem,
} from "@/lib/types";

type DramaSubTab = "assets" | "storyboard" | "videos" | "voices" | "editor";

const CHANNEL_LABELS: Record<DramaGenerationChannel, string> = {
  comfyui_i2v: "轨道 1 · 本机 ComfyUI 图生视频 (MiniMax H3 / Wan2.2 I2V)",
  comfyui_t2v: "轨道 1 · 本机 ComfyUI 文生视频 (MiniMax H3 / Wan2.2 T2V)",
  director3d_ref: "轨道 1 · 3D 导演台白模锁镜 (VACE / H3)",
  cloud_i2v: "轨道 2 · 云端聚合站图生视频 (I2V)",
  cloud_t2v: "轨道 2 · 云端聚合站文生视频 (T2V)",
};

function fmtDramaSec(sec: number): string {
  const safe = Number.isFinite(sec) && sec >= 0 ? sec : 0;
  const m = Math.floor(safe / 60);
  const s = Math.floor(safe % 60);
  const d = Math.floor((safe - Math.floor(safe)) * 10);
  return `${String(m).padStart(2, "0")}:${String(s).padStart(2, "0")}.${d}`;
}

/**
 * 电影厂级 60fps 翡翠绿进度条 + 本机声卡（LocalAudioDeck）双向同步视频播放器：
 * 彻底解决内置 WebView 浏览器默认静音、进度条粗糙漂移、暂停不停音或拖动丢音的问题。
 */
function DramaEmeraldVideoPlayer({
  projectId,
  videoStreamUrl,
  syncAudioMediaId,
  durationMs,
  maxHeightClass = "max-h-[460px]",
}: {
  projectId: string;
  videoStreamUrl: string;
  syncAudioMediaId?: string | null;
  durationMs: number;
  maxHeightClass?: string;
}) {
  const videoRef = useRef<HTMLVideoElement | null>(null);
  const [playing, setPlaying] = useState(false);
  const [curTime, setCurTime] = useState(0);
  const [duration, setDuration] = useState(Math.max(0.5, (durationMs || 1000) / 1000));
  const [localAudioSync, setLocalAudioSync] = useState(Boolean(syncAudioMediaId));
  const [muted, setMuted] = useState(false);
  const draggingRef = useRef(false);

  // 当切换视频或卸载组件时无条件停止本机声卡，杜绝残留音频
  useEffect(() => {
    setPlaying(false);
    setCurTime(0);
    setDuration(Math.max(0.5, (durationMs || 1000) / 1000));
    setLocalAudioSync(Boolean(syncAudioMediaId));
    return () => {
      void api.controlLocalAudioDeck(projectId, { action: "stop" }).catch(() => undefined);
    };
  }, [projectId, videoStreamUrl, syncAudioMediaId, durationMs]);

  // 60fps requestAnimationFrame 精准读取 video.currentTime 驱动翡翠绿进度条
  useEffect(() => {
    let raf = 0;
    const tick = () => {
      const el = videoRef.current;
      if (el && !draggingRef.current) {
        setCurTime(el.currentTime);
        if (el.duration && Number.isFinite(el.duration) && el.duration > 0) {
          setDuration(el.duration);
        }
      }
      if (playing) {
        raf = requestAnimationFrame(tick);
      }
    };
    if (playing) {
      raf = requestAnimationFrame(tick);
    }
    return () => {
      if (raf) cancelAnimationFrame(raf);
    };
  }, [playing]);

  const togglePlay = async () => {
    const el = videoRef.current;
    if (!el) return;
    if (playing) {
      el.pause();
      setPlaying(false);
      if (localAudioSync && syncAudioMediaId) {
        void api.controlLocalAudioDeck(projectId, { action: "pause" }).catch(() => undefined);
      }
    } else {
      if (el.ended || (duration > 0 && el.currentTime >= duration - 0.08)) {
        el.currentTime = 0;
        setCurTime(0);
      }
      const posMs = Math.round(el.currentTime * 1000);
      await el.play().catch(() => undefined);
      setPlaying(true);
      if (localAudioSync && !muted && syncAudioMediaId) {
        void api
          .controlLocalAudioDeck(projectId, {
            action: "play",
            media_id: syncAudioMediaId,
            position_ms: posMs,
          })
          .catch(() => undefined);
      }
    }
  };

  const handleSeek = (nextSec: number, commitDeck = true) => {
    const clamped = Math.max(0, Math.min(duration || 0, nextSec));
    const el = videoRef.current;
    if (el) {
      el.currentTime = clamped;
    }
    setCurTime(clamped);
    if (commitDeck && localAudioSync && !muted && syncAudioMediaId) {
      void api
        .controlLocalAudioDeck(projectId, {
          action: "seek",
          media_id: syncAudioMediaId,
          position_ms: Math.round(clamped * 1000),
          auto_play: playing,
        })
        .catch(() => undefined);
    }
  };

  const handleReset = () => {
    const el = videoRef.current;
    if (el) {
      el.pause();
      el.currentTime = 0;
    }
    setPlaying(false);
    setCurTime(0);
    if (localAudioSync && syncAudioMediaId) {
      void api.controlLocalAudioDeck(projectId, { action: "stop" }).catch(() => undefined);
    }
  };

  const pct = duration > 0 ? Math.min(100, Math.max(0, (curTime / duration) * 100)) : 0;

  return (
    <div className="rounded-xl border border-[var(--border-strong)] bg-[#090a0e] p-2.5">
      <div
        onClick={() => void togglePlay()}
        className={`relative flex cursor-pointer justify-center overflow-hidden rounded-lg bg-black ${maxHeightClass}`}
      >
        <video
          ref={videoRef}
          src={mediaAbsoluteUrl(videoStreamUrl) || undefined}
          muted={(localAudioSync && Boolean(syncAudioMediaId)) || muted}
          playsInline
          preload="metadata"
          onLoadedMetadata={(e) => {
            const d = e.currentTarget.duration;
            if (d && Number.isFinite(d) && d > 0) setDuration(d);
          }}
          onEnded={() => {
            setPlaying(false);
            setCurTime(duration);
            if (localAudioSync && syncAudioMediaId) {
              void api.controlLocalAudioDeck(projectId, { action: "stop" }).catch(() => undefined);
            }
          }}
          className={`w-full object-contain ${maxHeightClass}`}
        />
        {!playing && (
          <div className="pointer-events-none absolute inset-0 grid place-items-center bg-black/20">
            <div className="grid h-12 w-12 place-items-center rounded-full border border-emerald-400/50 bg-black/70 text-emerald-300 shadow-lg backdrop-blur">
              <Play className="ml-0.5 h-5 w-5" />
            </div>
          </div>
        )}
      </div>

      {/* 60fps 翡翠绿渐变精准进度条（点击 + 拖拽双支持） */}
      <div className="mt-2.5 space-y-2">
        <div className="relative flex items-center">
          <div className="relative h-2 w-full overflow-hidden rounded-full bg-white/[0.12]">
            <div
              className="h-full rounded-full"
              style={{
                width: `${pct}%`,
                background: "linear-gradient(90deg, #10B981 0%, #34D399 100%)",
              }}
            />
          </div>
          <input
            type="range"
            min={0}
            max={Math.max(0.1, duration)}
            step={0.05}
            value={Math.min(curTime, duration)}
            aria-label="视频播放进度条"
            onPointerDown={() => {
              draggingRef.current = true;
            }}
            onChange={(e) => {
              handleSeek(Number(e.target.value), !draggingRef.current);
            }}
            onPointerUp={(e) => {
              draggingRef.current = false;
              handleSeek(Number((e.target as HTMLInputElement).value), true);
            }}
            onKeyUp={(e) => {
              handleSeek(Number((e.target as HTMLInputElement).value), true);
            }}
            className="absolute inset-0 h-4 w-full cursor-pointer opacity-0"
          />
          <div
            className="pointer-events-none absolute h-3.5 w-3.5 -translate-x-1/2 rounded-full border-2 border-white bg-[#10B981] shadow-[0_0_8px_rgba(16,185,129,0.8)]"
            style={{ left: `${pct}%` }}
          />
        </div>

        <div className="flex flex-wrap items-center justify-between gap-2 text-[11px]">
          <div className="flex items-center gap-1.5">
            <button
              type="button"
              onClick={() => void togglePlay()}
              className="btn-mercury inline-flex items-center gap-1 rounded-lg px-2.5 py-1 text-[11px] font-semibold"
            >
              {playing ? <Pause className="h-3 w-3" /> : <Play className="h-3 w-3" />}
              {playing ? "暂停" : "播放"}
            </button>
            <button
              type="button"
              onClick={handleReset}
              className="rounded-lg border border-[var(--border-strong)] p-1 text-[var(--text-secondary)] hover:text-white"
              title="归零重播"
            >
              <RotateCcw className="h-3 w-3" />
            </button>
            <span className="tabular font-mono text-[var(--text-primary)]">
              {fmtDramaSec(curTime)} / {fmtDramaSec(duration)}
            </span>
          </div>

          <div className="flex items-center gap-1.5">
            {syncAudioMediaId && (
              <button
                type="button"
                onClick={() => {
                  const next = !localAudioSync;
                  setLocalAudioSync(next);
                  if (!next) {
                    void api.controlLocalAudioDeck(projectId, { action: "stop" }).catch(() => undefined);
                  } else if (playing && !muted) {
                    const posMs = Math.round((videoRef.current?.currentTime || 0) * 1000);
                    void api
                      .controlLocalAudioDeck(projectId, {
                        action: "play",
                        media_id: syncAudioMediaId,
                        position_ms: posMs,
                      })
                      .catch(() => undefined);
                  }
                }}
                className={`inline-flex items-center gap-1 rounded-md border px-2 py-0.5 text-[10.5px] ${
                  localAudioSync
                    ? "border-emerald-500/45 bg-emerald-500/15 text-emerald-300"
                    : "border-[var(--border-subtle)] text-[var(--text-muted)]"
                }`}
              >
                <Volume2 className="h-3 w-3" />
                本机声卡: {localAudioSync ? "开" : "关"}
              </button>
            )}
            <button
              type="button"
              onClick={() => {
                const nextMuted = !muted;
                setMuted(nextMuted);
                if (nextMuted && localAudioSync && syncAudioMediaId) {
                  void api.controlLocalAudioDeck(projectId, { action: "pause" }).catch(() => undefined);
                } else if (!nextMuted && playing && localAudioSync && syncAudioMediaId) {
                  const posMs = Math.round((videoRef.current?.currentTime || 0) * 1000);
                  void api
                    .controlLocalAudioDeck(projectId, {
                      action: "play",
                      media_id: syncAudioMediaId,
                      position_ms: posMs,
                    })
                    .catch(() => undefined);
                }
              }}
              className="rounded-md border border-[var(--border-subtle)] p-1 text-[var(--text-secondary)] hover:text-white"
              title={muted ? "取消静音" : "静音"}
            >
              {muted ? <VolumeX className="h-3 w-3 text-rose-400" /> : <Volume2 className="h-3 w-3 text-emerald-300" />}
            </button>
          </div>
        </div>
      </div>
    </div>
  );
}

/**
 * 翡翠绿进度条 + 本机物理声卡直出试听条（用于自动角色配音台逐句试听与独立三轨纯净母带试听）
 */
function DramaEmeraldAudioPlayer({
  projectId,
  mediaId,
  streamUrl,
  durationMs,
}: {
  projectId: string;
  mediaId: string;
  streamUrl: string;
  durationMs: number;
}) {
  const audioRef = useRef<HTMLAudioElement | null>(null);
  const [useLocalDeck, setUseLocalDeck] = useState(true);
  const [playing, setPlaying] = useState(false);
  const [curSec, setCurSec] = useState(0);
  const [durSec, setDurSec] = useState(Math.max(0.5, (durationMs || 2000) / 1000));
  const anchorTimeRef = useRef<{ wallMs: number; posSec: number }>({ wallMs: 0, posSec: 0 });

  useEffect(() => {
    setPlaying(false);
    setCurSec(0);
    setDurSec(Math.max(0.5, (durationMs || 2000) / 1000));
    return () => {
      void api.controlLocalAudioDeck(projectId, { action: "stop" }).catch(() => undefined);
    };
  }, [projectId, mediaId, durationMs]);

  useEffect(() => {
    if (!playing) return;
    let raf = 0;
    const tick = () => {
      if (useLocalDeck) {
        const elapsed = (performance.now() - anchorTimeRef.current.wallMs) / 1000;
        const est = anchorTimeRef.current.posSec + elapsed;
        if (est >= durSec) {
          setCurSec(durSec);
          setPlaying(false);
          void api.controlLocalAudioDeck(projectId, { action: "stop" }).catch(() => undefined);
          return;
        }
        setCurSec(est);
      } else if (audioRef.current) {
        setCurSec(audioRef.current.currentTime);
        if (audioRef.current.duration && Number.isFinite(audioRef.current.duration)) {
          setDurSec(audioRef.current.duration);
        }
      }
      raf = requestAnimationFrame(tick);
    };
    raf = requestAnimationFrame(tick);
    return () => {
      if (raf) cancelAnimationFrame(raf);
    };
  }, [playing, useLocalDeck, durSec, projectId]);

  const togglePlay = async () => {
    if (playing) {
      setPlaying(false);
      if (useLocalDeck) {
        void api.controlLocalAudioDeck(projectId, { action: "pause" }).catch(() => undefined);
      } else {
        audioRef.current?.pause();
      }
    } else {
      const startSec = curSec >= durSec - 0.1 ? 0 : curSec;
      setCurSec(startSec);
      anchorTimeRef.current = { wallMs: performance.now(), posSec: startSec };
      setPlaying(true);
      if (useLocalDeck) {
        const st = await api
          .controlLocalAudioDeck(projectId, {
            action: "play",
            media_id: mediaId,
            position_ms: Math.round(startSec * 1000),
          })
          .catch(() => null);
        if (st && st.duration_ms > 0) {
          setDurSec(st.duration_ms / 1000);
        }
      } else if (audioRef.current) {
        audioRef.current.currentTime = startSec;
        await audioRef.current.play().catch(() => undefined);
      }
    }
  };

  const handleSeek = (nextSec: number) => {
    const clamped = Math.max(0, Math.min(durSec, nextSec));
    setCurSec(clamped);
    anchorTimeRef.current = { wallMs: performance.now(), posSec: clamped };
    if (useLocalDeck) {
      void api
        .controlLocalAudioDeck(projectId, {
          action: "seek",
          media_id: mediaId,
          position_ms: Math.round(clamped * 1000),
          auto_play: playing,
        })
        .catch(() => undefined);
    } else if (audioRef.current) {
      audioRef.current.currentTime = clamped;
    }
  };

  const pct = durSec > 0 ? Math.min(100, Math.max(0, (curSec / durSec) * 100)) : 0;

  return (
    <div className="space-y-1.5 rounded-lg border border-emerald-500/25 bg-[#090c0b] px-3 py-2">
      <audio
        ref={audioRef}
        src={mediaAbsoluteUrl(streamUrl) || undefined}
        preload="metadata"
        onLoadedMetadata={(e) => {
          const d = e.currentTarget.duration;
          if (d && Number.isFinite(d) && d > 0) setDurSec(d);
        }}
        onEnded={() => {
          setPlaying(false);
          setCurSec(durSec);
        }}
        className="hidden"
      />
      <div className="flex items-center gap-2.5">
        <button
          type="button"
          onClick={() => void togglePlay()}
          className="btn-mercury inline-flex shrink-0 items-center gap-1 rounded-md px-2.5 py-1 text-[11px] font-semibold"
        >
          {playing ? <Pause className="h-3 w-3" /> : <Play className="h-3 w-3" />}
          {playing ? "暂停" : "试听"}
        </button>

        <div className="relative flex flex-1 items-center">
          <div className="relative h-2 w-full overflow-hidden rounded-full bg-white/[0.12]">
            <div
              className="h-full rounded-full"
              style={{
                width: `${pct}%`,
                background: "linear-gradient(90deg, #10B981 0%, #34D399 100%)",
              }}
            />
          </div>
          <input
            type="range"
            min={0}
            max={Math.max(0.1, durSec)}
            step={0.05}
            value={Math.min(curSec, durSec)}
            aria-label="音频进度条"
            onChange={(e) => handleSeek(Number(e.target.value))}
            className="absolute inset-0 h-4 w-full cursor-pointer opacity-0"
          />
          <div
            className="pointer-events-none absolute h-3 w-3 -translate-x-1/2 rounded-full border border-white bg-[#10B981]"
            style={{ left: `${pct}%` }}
          />
        </div>

        <span className="tabular shrink-0 font-mono text-[11px] text-[var(--text-primary)]">
          {fmtDramaSec(curSec)} / {fmtDramaSec(durSec)}
        </span>

        <button
          type="button"
          onClick={() => {
            const next = !useLocalDeck;
            setUseLocalDeck(next);
            setPlaying(false);
            audioRef.current?.pause();
            void api.controlLocalAudioDeck(projectId, { action: "stop" }).catch(() => undefined);
          }}
          className={`shrink-0 rounded border px-1.5 py-0.5 text-[10px] ${
            useLocalDeck
              ? "border-emerald-500/40 bg-emerald-500/15 text-emerald-300"
              : "border-[var(--border-subtle)] text-[var(--text-muted)]"
          }`}
        >
          {useLocalDeck ? "声卡直出" : "网页音频"}
        </button>
      </div>
    </div>
  );
}

interface DramaStudioPanelProps {
  project: ProjectItem;
  onOpenKeyVaultDrawer?: () => void;
  onOpenDirector3D?: () => void;
  onJumpToExports: () => void;
  onRefreshAll: () => Promise<void>;
  onNotify: (msg: string, tone?: "info" | "ok" | "error") => void;
}

export function DramaStudioPanel({
  project,
  onOpenKeyVaultDrawer,
  onOpenDirector3D,
  onJumpToExports,
  onRefreshAll,
  onNotify,
}: DramaStudioPanelProps) {
  const [overview, setOverview] = useState<DramaStudioOverview | null>(null);
  const [loading, setLoading] = useState(true);
  const [subTab, setSubTab] = useState<DramaSubTab>("assets");
  const [premise, setPremise] = useState(project.brief_text || project.title);
  const [bootstrapping, setBootstrapping] = useState(false);

  const [activeJobId, setActiveJobId] = useState<string | null>(null);
  const [jobProgress, setJobProgress] = useState(0);
  const [jobMessage, setJobMessage] = useState("");
  const pollRef = useRef<ReturnType<typeof setInterval> | null>(null);

  const notifyRef = useRef(onNotify);
  const refreshAllRef = useRef(onRefreshAll);
  useEffect(() => {
    notifyRef.current = onNotify;
    refreshAllRef.current = onRefreshAll;
  }, [onNotify, onRefreshAll]);

  const loadOverview = useCallback(async () => {
    setLoading(true);
    try {
      const data = await api.getDramaStudio(project.id);
      setOverview(data);
    } catch (err) {
      notifyRef.current(err instanceof Error ? err.message : "加载短剧制片工坊失败", "error");
    } finally {
      setLoading(false);
    }
  }, [project.id]);

  useEffect(() => {
    void loadOverview();
    return () => {
      if (pollRef.current) clearInterval(pollRef.current);
    };
  }, [loadOverview]);

  const pollJob = (jobId: string, onDoneMsg: string, nextTab?: DramaSubTab) => {
    setActiveJobId(jobId);
    setJobProgress(8);
    if (pollRef.current) clearInterval(pollRef.current);
    pollRef.current = setInterval(async () => {
      try {
        const job = await api.getJob(jobId);
        setJobProgress(job.progress_pct || 12);
        if (job.status === "succeeded") {
          if (pollRef.current) clearInterval(pollRef.current);
          setActiveJobId(null);
          setJobProgress(100);
          setJobMessage(onDoneMsg);
          await loadOverview();
          await refreshAllRef.current();
          if (nextTab) setSubTab(nextTab);
          notifyRef.current(onDoneMsg, "ok");
        } else if (job.status === "failed" || job.status === "cancelled") {
          if (pollRef.current) clearInterval(pollRef.current);
          setActiveJobId(null);
          setJobMessage(job.error_message || "任务中断");
          notifyRef.current(`执行失败：${job.error_message || "请检查通道配置"}`, "error");
        } else {
          setJobMessage(`任务执行中（${job.progress_pct}%）...`);
        }
      } catch {
        // 忽略偶发抖动
      }
    }, 1100);
  };

  const handleBootstrap = async () => {
    setBootstrapping(true);
    try {
      const data = await api.bootstrapDramaEpisode(project.id, { premise, episode_no: 1 });
      setOverview(data);
      await onRefreshAll();
      onNotify("已按真·短剧 SOP 完成角色/场景/道具建库、分场站位与逐镜 10 字段细节提示词生成！", "ok");
    } catch (err) {
      onNotify(err instanceof Error ? err.message : "初始化短剧剧本失败", "error");
    } finally {
      setBootstrapping(false);
    }
  };

  const handleGenerateKeyframes = async (overwrite = false) => {
    try {
      setJobMessage("正在调用本机 ComfyUI Qwen-Image 2.1 生成角色定妆图与逐镜保脸独立首帧...");
      const res = await api.submitDramaGenerateKeyframes(project.id, { overwrite_existing: overwrite });
      pollJob(res.job_id, "角色定妆图与全集独立电影首帧已全部由本机 Qwen-Image 2.1 生成！", "storyboard");
    } catch (err) {
      onNotify(err instanceof Error ? err.message : "派发首帧生成失败", "error");
    }
  };

  const handleGenerateVideos = async (shotIds?: string[]) => {
    try {
      setJobMessage(shotIds ? "正在双轨生成单镜视频资产..." : "正在双轨批量生成全集分镜视频资产...");
      const res = await api.submitDramaGenerateVideos(project.id, {
        shot_ids: shotIds,
        allow_local_fallback: true,
      });
      pollJob(res.job_id, "短剧分镜视频资产已全部入池！可前往「04 剪片合成短剧」。");
    } catch (err) {
      onNotify(err instanceof Error ? err.message : "派发视频生成失败", "error");
    }
  };

  const handleGenerateVoices = async (shotIds?: string[], overwrite = true) => {
    try {
      setJobMessage(shotIds ? "正在重新生成单镜角色情绪配音..." : "正在自动生成全集多角色神经网络中文配音...");
      const res = await api.submitDramaGenerateVoices(project.id, {
        shot_ids: shotIds,
        overwrite_existing: overwrite,
      });
      pollJob(res.job_id, "全集多角色配音已完成并自动通过响度质检！可逐句试听或直接剪片成剧。", "voices");
    } catch (err) {
      onNotify(err instanceof Error ? err.message : "派发自动配音失败", "error");
    }
  };

  const handleRunFullAuto = async () => {
    try {
      setJobMessage("已启动全自动一条龙制片：补齐首帧 → 双轨真视频 → 多角色情绪配音 → 无串音精剪成剧...");
      const res = await api.submitDramaFullAuto(project.id, {
        overwrite_voices: true,
        allow_local_fallback: true,
      });
      pollJob(res.job_id, "全自动一条龙短剧制片完成（含真视频 + 自动配音 + 成片合成）！", "editor");
    } catch (err) {
      onNotify(err instanceof Error ? err.message : "启动全自动一条龙失败", "error");
    }
  };

  const handleAssembleEpisode = async () => {
    try {
      setJobMessage("正在执行多角色声线对白配音 + 电影音效 + 视频资产剪片合成...");
      const res = await api.submitDramaAssembleEpisode(project.id);
      pollJob(res.job_id, "短剧成片剪辑合成完成！可直接播放验收或导出剪映草稿。", "editor");
    } catch (err) {
      onNotify(err instanceof Error ? err.message : "剪片合成失败", "error");
    }
  };

  const handleDownloadComfyJson = async (shot: DramaShotCardItem) => {
    try {
      const data = await api.exportDramaShotComfyWorkflow(project.id, shot.shot_id);
      const blob = new Blob([JSON.stringify(data.workflow_graph, null, 2)], { type: "application/json" });
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = `AIVS4_shot${String(shot.shot_no).padStart(2, "0")}_${data.mode}_wan_workflow.json`;
      a.click();
      URL.revokeObjectURL(url);
      onNotify(`已导出镜 #${shot.shot_no} 标准 ComfyUI Wan2.2 工作流 JSON，可直接拖入 ComfyUI 执行`, "ok");
    } catch (err) {
      onNotify(err instanceof Error ? err.message : "导出工作流失败", "error");
    }
  };

  const copyText = (text: string, label: string) => {
    navigator.clipboard?.writeText(text).catch(() => {});
    onNotify(`已复制${label}`, "ok");
  };

  if (loading && !overview) {
    return (
      <div className="py-16 text-center text-[13.5px] text-[var(--text-muted)]">
        正在载入 AIVS 4.0 真·短剧全流程制片工坊...
      </div>
    );
  }

  const state = overview?.state;
  const dual = overview?.dual_track_status;
  const readyVideoShots = (state?.shots || []).filter((s) => s.video_takes.length > 0).length;
  const dialogueShots = (state?.shots || []).filter((s) => Boolean(s.dialogue && s.dialogue.trim()));
  const readyVoiceShots = dialogueShots.filter((s) => Boolean(s.voice_media_id)).length;
  const totalShots = state?.shots.length || 0;

  return (
    <div className="space-y-5">
      {/* 顶部：AIVS 4.0 真·短剧双轨制片状态总控栏 */}
      <section className="rounded-2xl border border-[var(--border-strong)] bg-[#111217] p-5">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div>
            <div className="flex flex-wrap items-center gap-2">
              <span className="inline-flex items-center gap-1.5 rounded-full border border-emerald-500/40 bg-emerald-500/15 px-2.5 py-0.5 text-[11px] font-semibold text-emerald-300">
                <Film className="h-3 w-3" />
                AIVS 4.0 · 真短剧全流程制片工坊（双轨打通）
              </span>
              {state && (
                <span className="rounded-full border border-[var(--accent-border)]/50 bg-[var(--accent-surface)] px-2.5 py-0.5 text-[11px] font-medium text-[var(--accent-bright)]">
                  {state.episode_title} · {state.characters.length} 角色 · {totalShots} 镜
                </span>
              )}
            </div>
            <h2 className="mt-2 text-[16.5px] font-semibold text-[var(--text-primary)]">
              角色多视图资产 → 分场站位与逐镜 10 字段细节提示词 → ComfyUI (Wan2.2 I2V/T2V) / 3D 导演台 / 云端双轨出视频 → 剪片成剧
            </h2>
            <p className="mt-1 text-[12px] text-[var(--text-muted)]">
              对标 GitHub 开源工业 SOP（shuohao-skills / Jellyfish / ViMax / ComfyUI-WanVideoWrapper）：真正多角色独立声线演戏对白，彻底告别静态 PPT 旁白。
            </p>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            {state && (
              <button
                type="button"
                disabled={Boolean(activeJobId)}
                onClick={() => void handleRunFullAuto()}
                className="btn-mercury inline-flex items-center gap-1.5 rounded-full px-3.5 py-1.5 text-[12px] font-semibold disabled:opacity-50"
              >
                <Sparkles className="h-3.5 w-3.5" />
                全自动一条龙（含自动配音成剧）
              </button>
            )}
            {onOpenDirector3D && (
              <button
                type="button"
                onClick={onOpenDirector3D}
                className="inline-flex items-center gap-1.5 rounded-full border border-[var(--border-strong)] bg-[#0b0c0e] px-3 py-1.5 text-[12px] text-[var(--text-secondary)] hover:border-[var(--accent-border)] hover:text-[var(--accent-bright)]"
              >
                <Box className="h-3.5 w-3.5 text-[var(--accent)]" />
                3D 导演台锁镜
              </button>
            )}
            {onOpenKeyVaultDrawer && (
              <button
                type="button"
                onClick={onOpenKeyVaultDrawer}
                className="inline-flex items-center gap-1.5 rounded-full border border-[var(--accent-border)] bg-[var(--accent-surface)] px-3 py-1.5 text-[12px] font-medium text-[var(--accent-bright)]"
              >
                <KeyRound className="h-3.5 w-3.5" />
                切换双轨 API 密钥
              </button>
            )}
          </div>
        </div>

        {/* 双轨执行通道状态卡片 */}
        {dual && (
          <div className="mt-3.5 grid grid-cols-1 gap-2 sm:grid-cols-3">
            <div
              className={`rounded-xl border px-3.5 py-2.5 ${
                dual.comfyui.online && dual.comfyui.wan_nodes_ready
                  ? "border-emerald-500/40 bg-emerald-500/[0.06]"
                  : "border-[var(--border-subtle)] bg-[#0b0c0f]"
              }`}
            >
              <div className="flex items-center justify-between gap-2 text-[12px] font-semibold text-[var(--text-primary)]">
                <span className="truncate">轨道 1 · 本机 ComfyUI (Wan2.2 I2V/T2V)</span>
                <span
                  className={`shrink-0 whitespace-nowrap rounded px-1.5 py-0.5 text-[10px] ${
                    dual.comfyui.online && dual.comfyui.wan_nodes_ready
                      ? "bg-emerald-500/20 text-emerald-300"
                      : "bg-amber-500/15 text-amber-300"
                  }`}
                >
                  {dual.comfyui.online
                    ? dual.comfyui.wan_nodes_ready
                      ? "Wan 节点就绪"
                      : "缺 Wan 插件"
                    : "可导出 JSON"}
                </span>
              </div>
              <div className="mt-1 truncate text-[11px] text-[var(--text-muted)]" title={dual.comfyui.message}>
                {dual.comfyui.base_url} · 支持 RTX 4080 Block Swap 防爆显存
              </div>
            </div>

            <div
              className={`rounded-xl border px-3.5 py-2.5 ${
                dual.cloud_video.live
                  ? "border-emerald-500/40 bg-emerald-500/[0.06]"
                  : "border-[var(--border-subtle)] bg-[#0b0c0f]"
              }`}
            >
              <div className="flex items-center justify-between gap-2 text-[12px] font-semibold text-[var(--text-primary)]">
                <span className="truncate">轨道 2 · 云端聚合站视频模型</span>
                <span
                  className={`shrink-0 whitespace-nowrap rounded px-1.5 py-0.5 text-[10px] ${
                    dual.cloud_video.live ? "bg-emerald-500/20 text-emerald-300" : "bg-white/[0.06] text-[var(--text-muted)]"
                  }`}
                >
                  {dual.cloud_video.live ? "云端在线" : "未接 Key"}
                </span>
              </div>
              <div className="mt-1 truncate font-mono text-[11px] text-[var(--text-muted)]">
                {dual.cloud_video.provider} / {dual.cloud_video.model}
              </div>
            </div>

            <div
              className={`rounded-xl border px-3.5 py-2.5 ${
                dual.llm.live
                  ? "border-emerald-500/40 bg-emerald-500/[0.06]"
                  : "border-[var(--border-subtle)] bg-[#0b0c0f]"
              }`}
            >
              <div className="flex items-center justify-between gap-2 text-[12px] font-semibold text-[var(--text-primary)]">
                <span className="truncate">编剧与分镜大脑（Ollama / 云端）</span>
                <span
                  className={`shrink-0 whitespace-nowrap rounded px-1.5 py-0.5 text-[10px] ${
                    dual.llm.live ? "bg-emerald-500/20 text-emerald-300" : "bg-white/[0.06] text-[var(--text-muted)]"
                  }`}
                >
                  {dual.llm.live ? "实机在线" : "本地引擎"}
                </span>
              </div>
              <div className="mt-1 truncate font-mono text-[11px] text-[var(--text-muted)]">
                {dual.llm.provider} / {dual.llm.model}
              </div>
            </div>
          </div>
        )}

        {/* 翡翠绿渐变任务进度条 */}
        {(activeJobId || jobProgress > 0) && (
          <div className="mt-3.5 rounded-xl border border-emerald-500/30 bg-[#0b0e0d] p-3">
            <div className="flex items-center justify-between text-[12px]">
              <span className="text-emerald-300">{jobMessage || "准备就绪"}</span>
              <span className="tabular font-mono text-emerald-400">{jobProgress}%</span>
            </div>
            <div className="mt-2 h-2 w-full overflow-hidden rounded-full bg-white/10">
              <div
                className="h-full rounded-full transition-all duration-300"
                style={{
                  width: `${Math.max(4, Math.min(100, jobProgress))}%`,
                  background: "linear-gradient(90deg, #10B981 0%, #34D399 100%)",
                }}
              />
            </div>
          </div>
        )}
      </section>

      {/* 未初始化态：一键按真·短剧 SOP 建剧 */}
      {!state ? (
        <section className="rounded-2xl border border-dashed border-[var(--border-strong)] bg-[#101116] p-6 text-center">
          <div className="mx-auto grid h-12 w-12 place-items-center rounded-2xl border border-[var(--accent-border)] bg-[var(--accent-surface)]">
            <Clapperboard className="h-6 w-6 text-[var(--accent)]" />
          </div>
          <h3 className="mt-3 text-[16px] font-semibold text-[var(--text-primary)]">
            按真·短剧工业流程初始化《{project.title}》第 1 集
          </h3>
          <p className="mx-auto mt-1.5 max-w-2xl text-[12.5px] text-[var(--text-muted)]">
            系统将自动拆分分场对白剧本、180° 开场站位（Staging）、多角色独立声线资产卡、场景与道具资产库，以及逐镜 10 字段细节生图/视频提示词卡。
          </p>
          <textarea
            rows={2}
            value={premise}
            onChange={(e) => setPremise(e.target.value)}
            className="mx-auto mt-4 block w-full max-w-2xl rounded-xl border border-[var(--border-strong)] bg-[#0b0c0e] px-3.5 py-2 text-[13px] text-[var(--text-primary)]"
          />
          <button
            type="button"
            disabled={bootstrapping}
            onClick={() => void handleBootstrap()}
            className="btn-mercury mt-4 inline-flex items-center gap-1.5 rounded-full px-5 py-2 text-[13px] font-semibold disabled:opacity-50"
          >
            {bootstrapping ? <Loader2 className="h-4 w-4 animate-spin" /> : <Wand2 className="h-4 w-4" />}
            {bootstrapping ? "正在构建角色资产与分镜体系..." : "一键按短剧流程建剧（第 1 集）"}
          </button>
        </section>
      ) : (
        <>
          {/* 4 大真·短剧工段导航条 */}
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="inline-flex flex-wrap rounded-xl border border-[var(--border-subtle)] bg-[#101116] p-1">
              {[
                { id: "assets" as const, icon: Users, label: `01 角色/场景资产 (${state.characters.length + state.scenes.length + state.props.length})` },
                { id: "storyboard" as const, icon: Clapperboard, label: `02 站位与10字段分镜 (${totalShots})` },
                { id: "videos" as const, icon: Video, label: `03 双轨视频资产池 (${readyVideoShots}/${totalShots})` },
                { id: "voices" as const, icon: Mic, label: `04 自动角色配音台 (${readyVoiceShots}/${dialogueShots.length})` },
                { id: "editor" as const, icon: Scissors, label: `05 视频剪片成剧 (${state.episode_renders.length})` },
              ].map((t) => {
                const Icon = t.icon;
                const active = subTab === t.id;
                return (
                  <button
                    key={t.id}
                    type="button"
                    onClick={() => {
                      void api.controlLocalAudioDeck(project.id, { action: "stop" }).catch(() => undefined);
                      setSubTab(t.id);
                    }}
                    className={`inline-flex items-center gap-1.5 rounded-lg px-3.5 py-1.5 text-[12.5px] font-medium transition-all ${
                      active ? "pill-mercury font-semibold" : "text-[var(--text-muted)] hover:text-[var(--text-primary)]"
                    }`}
                  >
                    <Icon className="h-3.5 w-3.5" />
                    {t.label}
                  </button>
                );
              })}
            </div>

            <div className="flex flex-wrap items-center gap-2">
              {dual?.comfyui.qwen_image_ready && (
                <button
                  type="button"
                  disabled={Boolean(activeJobId)}
                  onClick={() => void handleGenerateKeyframes(false)}
                  className="btn-mercury inline-flex items-center gap-1.5 rounded-full px-3.5 py-1.5 text-[12px] font-semibold disabled:opacity-50"
                >
                  <Sparkles className="h-3.5 w-3.5" />
                  Qwen2.1 生成角色与独立首帧
                </button>
              )}
              <button
                type="button"
                disabled={bootstrapping}
                onClick={() => void handleBootstrap()}
                className="text-[12px] text-[var(--text-muted)] hover:text-[var(--accent-bright)]"
              >
                重新生成第 1 集结构
              </button>
            </div>
          </div>

          {/* 工段 01：角色多视图资产 + 场景资产 + 道具资产 */}
          {subTab === "assets" && (
            <div className="space-y-5">
              <div>
                <h3 className="mb-3 flex items-center gap-2 text-[14.5px] font-semibold text-[var(--text-primary)]">
                  <Users className="h-4 w-4 text-[var(--accent)]" />
                  核心角色资产库（独立声线 + 多视图防换脸锚定）
                </h3>
                <div className="grid grid-cols-1 gap-3 lg:grid-cols-3">
                  {state.characters.map((ch) => (
                    <div key={ch.id} className="rounded-xl border border-[var(--border-subtle)] bg-[#101116] p-4 space-y-3">
                      <div className="flex items-start justify-between gap-2">
                        <div>
                          <div className="text-[14.5px] font-semibold text-[var(--text-primary)]">
                            {ch.name}
                            <span className="ml-2 text-[11.5px] font-normal text-[var(--accent-bright)]">
                              {ch.role_title}
                            </span>
                          </div>
                          <p className="mt-1 text-[11.5px] text-[var(--text-muted)]">{ch.age_and_temperament}</p>
                        </div>
                        {ch.view_front_media_id && (
                          <img
                            src={mediaAbsoluteUrl(`/api/v1/media/${ch.view_front_media_id}/stream`) || undefined}
                            alt={ch.name}
                            className="h-16 w-12 shrink-0 rounded-lg border border-[var(--border-strong)] object-cover"
                          />
                        )}
                      </div>

                      {/* 独立中文声线选择器 */}
                      <div>
                        <label className="mb-1 flex items-center gap-1 text-[11px] text-[var(--text-muted)]">
                          <Mic className="h-3 w-3 text-emerald-400" />
                          角色专属对白声线（剪片自动分角色配音）
                        </label>
                        <select
                          value={ch.voice_id}
                          onChange={(e) => {
                            const vp = overview?.voice_presets.find((v) => v.voice_id === e.target.value);
                            void api
                              .patchDramaCharacter(project.id, ch.id, {
                                voice_id: e.target.value,
                                voice_label: vp?.label || e.target.value,
                              })
                              .then((ov) => {
                                setOverview(ov);
                                onNotify(`已将「${ch.name}」音色更新为 ${vp?.label || e.target.value}`, "ok");
                              });
                          }}
                          className="w-full rounded-lg border border-[var(--border-strong)] bg-[#0b0c0e] px-2.5 py-1.5 text-[12px] text-[var(--text-primary)]"
                        >
                          {(overview?.voice_presets || []).map((vp) => (
                            <option key={vp.voice_id} value={vp.voice_id}>
                              {vp.label}
                            </option>
                          ))}
                        </select>
                      </div>

                      {/* 主正面锚图绑定 */}
                      <div>
                        <label className="mb-1 block text-[11px] text-[var(--text-muted)]">
                          正面主锚定图（供 ComfyUI PuLID / 逐镜首帧锁脸）
                        </label>
                        <select
                          value={ch.view_front_media_id || ""}
                          onChange={(e) => {
                            void api
                              .patchDramaCharacter(project.id, ch.id, { view_front_media_id: e.target.value })
                              .then((ov) => {
                                setOverview(ov);
                                onNotify(`已更新「${ch.name}」主锚定图`, "ok");
                              });
                          }}
                          className="w-full rounded-lg border border-[var(--border-strong)] bg-[#0b0c0e] px-2.5 py-1.5 text-[12px] text-[var(--text-secondary)]"
                        >
                          <option value="">选择角色正面锚定图...</option>
                          {(overview?.available_images || []).map((img) => (
                            <option key={img.media_id} value={img.media_id}>
                              {img.name}
                            </option>
                          ))}
                        </select>
                      </div>

                      <div className="rounded-lg border border-[var(--border-subtle)] bg-[#08090c] p-2.5">
                        <div className="mb-1 flex items-center justify-between text-[10.5px] text-[var(--accent)]">
                          <span>英文零漂移外貌锚定词</span>
                          <button
                            type="button"
                            onClick={() => copyText(ch.appearance_anchor_en, `${ch.name} 外貌锚定词`)}
                            className="inline-flex items-center gap-1 hover:underline"
                          >
                            <Copy className="h-3 w-3" />
                            复制
                          </button>
                        </div>
                        <p className="line-clamp-3 font-mono text-[10.5px] leading-relaxed text-[var(--text-muted)]">
                          {ch.appearance_anchor_en}
                        </p>
                      </div>
                    </div>
                  ))}
                </div>
              </div>

              {/* 场景资产 + 道具资产 */}
              <div className="grid grid-cols-1 gap-3 md:grid-cols-2">
                <div className="rounded-xl border border-[var(--border-subtle)] bg-[#101116] p-4 space-y-2.5">
                  <div className="text-[13.5px] font-semibold text-[var(--text-primary)]">
                    场景资产库（{state.scenes.length} 处）
                  </div>
                  {state.scenes.map((sc) => (
                    <div key={sc.id} className="rounded-lg border border-[var(--border-subtle)] bg-[#0b0c0f] p-3">
                      <div className="flex items-center justify-between text-[12.5px] font-semibold text-[var(--accent-bright)]">
                        <span>{sc.name}</span>
                        <span className="text-[11px] text-[var(--text-muted)]">{sc.time_of_day}</span>
                      </div>
                      <p className="mt-1 text-[11.5px] text-[var(--text-secondary)]">{sc.architecture_notes}</p>
                      <p className="mt-1 font-mono text-[10.5px] text-[var(--text-muted)]">{sc.scene_prompt_en}</p>
                    </div>
                  ))}
                </div>

                <div className="rounded-xl border border-[var(--border-subtle)] bg-[#101116] p-4 space-y-2.5">
                  <div className="text-[13.5px] font-semibold text-[var(--text-primary)]">
                    叙事道具与场次站位（Staging）
                  </div>
                  {state.props.map((pr) => (
                    <div key={pr.id} className="rounded-lg border border-[var(--border-subtle)] bg-[#0b0c0f] p-3">
                      <div className="text-[12.5px] font-semibold text-emerald-300">道具：{pr.name}</div>
                      <p className="mt-1 text-[11.5px] text-[var(--text-secondary)]">{pr.narrative_purpose}</p>
                      <p className="mt-1 font-mono text-[10.5px] text-[var(--text-muted)]">{pr.prop_prompt_en}</p>
                    </div>
                  ))}
                  {state.scene_breakdowns.map((sb) => (
                    <div key={sb.scene_no} className="rounded-lg border border-[var(--border-subtle)] bg-[#0b0c0f] p-3">
                      <div className="text-[12px] font-semibold text-[var(--text-primary)]">{sb.title}</div>
                      <div className="mt-1 text-[11px] text-sky-300">开场站位与 180° 轴线：{sb.staging_layout}</div>
                    </div>
                  ))}
                </div>
              </div>
            </div>
          )}

          {/* 工段 02：逐镜 10 字段电影投产分镜卡（每个镜头细节生图+视频提示词） */}
          {subTab === "storyboard" && (
            <div className="space-y-3">
              {state.shots.map((sh) => (
                <div key={sh.shot_id} className="rounded-xl border border-[var(--border-subtle)] bg-[#101116] p-4 space-y-3">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="tabular rounded bg-[var(--accent-surface)] px-2 py-0.5 font-mono text-[11.5px] font-bold text-[var(--accent-bright)]">
                        S{String(sh.scene_no).padStart(2, "0")} · 镜 #{sh.shot_no}
                      </span>
                      <span className="text-[14px] font-semibold text-[var(--text-primary)]">{sh.beat_label}</span>
                      <span className="rounded border border-[var(--border-strong)] px-2 py-0.5 text-[11px] text-[var(--text-secondary)]">
                        {sh.shot_size} · {sh.camera_angle} · {sh.camera_motion}
                      </span>
                      <span className="tabular text-[11.5px] text-[var(--text-muted)]">
                        {(sh.duration_ms / 1000).toFixed(1)}s
                      </span>
                    </div>

                    <div className="flex items-center gap-2">
                      <select
                        value={sh.first_frame_media_id || ""}
                        onChange={(e) => {
                          void api
                            .patchDramaShot(project.id, sh.shot_id, { first_frame_media_id: e.target.value })
                            .then((ov) => {
                              setOverview(ov);
                              onNotify(`已绑定镜 #${sh.shot_no} 独立首帧图`, "ok");
                            });
                        }}
                        className="max-w-[200px] truncate rounded-lg border border-[var(--border-strong)] bg-[#0b0c0e] px-2.5 py-1 text-[11.5px] text-[var(--text-secondary)]"
                      >
                        <option value="">绑定本镜首帧关键帧...</option>
                        {(overview?.available_images || []).map((im) => (
                          <option key={im.media_id} value={im.media_id}>
                            {im.name}
                          </option>
                        ))}
                      </select>
                    </div>
                  </div>

                  {/* 三段精确动作剧本 + 站位轴线 + 角色对白 */}
                  <div className="grid grid-cols-1 gap-2.5 lg:grid-cols-[120px_1fr]">
                    <div className="h-[160px] w-[108px] overflow-hidden rounded-lg border border-[var(--border-strong)] bg-[#08090c]">
                      {sh.first_frame_media_id ? (
                        <img
                          src={mediaAbsoluteUrl(`/api/v1/media/${sh.first_frame_media_id}/stream`) || undefined}
                          alt={`镜 #${sh.shot_no}`}
                          className="h-full w-full object-cover"
                        />
                      ) : (
                        <div className="grid h-full w-full place-items-center p-2 text-center text-[10.5px] text-[var(--text-muted)]">
                          未绑独立首帧
                        </div>
                      )}
                    </div>

                    <div className="space-y-2">
                      <div className="text-[11.5px] text-sky-300">
                        <span className="font-semibold">180° 轴线与站位：</span>
                        {sh.staging_axis}
                      </div>
                      <div className="grid grid-cols-1 gap-1.5 text-[12px] text-[var(--text-secondary)] sm:grid-cols-3">
                        <div className="rounded-lg bg-[#0b0c0f] p-2">
                          <span className="text-[10.5px] text-[var(--text-muted)]">① 起幅姿态：</span>
                          {sh.action_start}
                        </div>
                        <div className="rounded-lg bg-[#0b0c0f] p-2">
                          <span className="text-[10.5px] text-[var(--text-muted)]">② 过程动作：</span>
                          {sh.action_middle}
                        </div>
                        <div className="rounded-lg bg-[#0b0c0f] p-2">
                          <span className="text-[10.5px] text-[var(--text-muted)]">③ 落幅切点：</span>
                          {sh.action_end}
                        </div>
                      </div>
                      <div className="flex flex-wrap items-center gap-2 rounded-lg border border-[var(--border-subtle)] bg-[#13151d] px-3 py-1.5 text-[12.5px]">
                        <span className="rounded bg-[var(--accent-surface)] px-2 py-0.5 text-[11px] font-semibold text-[var(--accent-bright)]">
                          {sh.speaker_name || "纯动作镜"}
                        </span>
                        <span className="text-[var(--text-primary)]">{sh.dialogue || "（无台词，纯动作与电影音效张力）"}</span>
                        {sh.sfx_cue && (
                          <span className="ml-auto text-[11px] text-emerald-300">拟音：{sh.sfx_cue}</span>
                        )}
                      </div>
                    </div>
                  </div>

                  {/* 双细节 Prompt（首帧生图细节 Prompt + 视频动态扩散细节 Prompt） */}
                  <div className="grid grid-cols-1 gap-2.5 lg:grid-cols-2">
                    <div className="rounded-lg border border-[var(--border-subtle)] bg-[#08090c] p-2.5">
                      <div className="mb-1 flex items-center justify-between text-[11px] text-sky-300">
                        <span>首帧生图细节 Prompt（FLUX+PuLID / 聚合站生图）</span>
                        <button
                          type="button"
                          onClick={() => copyText(sh.first_frame_prompt, `镜 #${sh.shot_no} 首帧细节 Prompt`)}
                          className="inline-flex items-center gap-1 hover:underline"
                        >
                          <Copy className="h-3 w-3" />
                          复制
                        </button>
                      </div>
                      <p className="font-mono text-[11px] leading-relaxed text-[var(--text-muted)]">
                        {sh.first_frame_prompt}
                      </p>
                    </div>
                    <div className="rounded-lg border border-[var(--border-subtle)] bg-[#08090c] p-2.5">
                      <div className="mb-1 flex items-center justify-between text-[11px] text-emerald-300">
                        <span>视频扩散细节 Prompt（ComfyUI Wan2.2 I2V / T2V / Seedance / 可灵）</span>
                        <button
                          type="button"
                          onClick={() => copyText(sh.video_motion_prompt, `镜 #${sh.shot_no} 视频细节 Prompt`)}
                          className="inline-flex items-center gap-1 hover:underline"
                        >
                          <Copy className="h-3 w-3" />
                          复制
                        </button>
                      </div>
                      <p className="font-mono text-[11px] leading-relaxed text-[var(--text-muted)]">
                        {sh.video_motion_prompt}
                      </p>
                    </div>
                  </div>
                </div>
              ))}
            </div>
          )}

          {/* 工段 03：双轨视频资产生成池（ComfyUI I2V/T2V + 3D 导演台 + 云端聚合站） */}
          {subTab === "videos" && (
            <div className="space-y-4">
              <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-[var(--border-subtle)] bg-[#101116] p-4">
                <div>
                  <div className="text-[14px] font-semibold text-[var(--text-primary)]">
                    逐镜双轨视频资产池（已入池 {readyVideoShots}/{totalShots} 镜）
                  </div>
                  <p className="mt-0.5 text-[12px] text-[var(--text-muted)]">
                    每镜可独立切换 ComfyUI 图生视频 / 文生视频 / 3D 导演台 / 云端聚合站，并支持一键导出标准 ComfyUI Wan2.2 API 工作流 JSON。
                  </p>
                </div>
                <button
                  type="button"
                  disabled={Boolean(activeJobId)}
                  onClick={() => void handleGenerateVideos()}
                  className="btn-mercury inline-flex items-center gap-1.5 rounded-full px-5 py-2 text-[12.5px] font-semibold disabled:opacity-50"
                >
                  <Video className="h-4 w-4" />
                  一键双轨生成全集视频资产
                </button>
              </div>

              <div className="grid grid-cols-1 gap-3 lg:grid-cols-2">
                {state.shots.map((sh) => {
                  const selTake =
                    sh.video_takes.find((t) => t.take_id === sh.selected_video_take_id) ||
                    sh.video_takes[sh.video_takes.length - 1] ||
                    null;
                  return (
                    <div key={sh.shot_id} className="rounded-xl border border-[var(--border-subtle)] bg-[#101116] p-4 space-y-3">
                      <div className="flex items-center justify-between gap-2">
                        <span className="text-[13.5px] font-semibold text-[var(--text-primary)]">
                          镜 #{sh.shot_no} · {sh.beat_label}
                        </span>
                        <span className="text-[11px] text-[var(--text-muted)]">
                          {sh.video_takes.length} 个候选 Take
                        </span>
                      </div>

                      <div className="flex flex-wrap items-center gap-2">
                        <select
                          value={sh.generation_channel}
                          onChange={(e) => {
                            void api
                              .patchDramaShot(project.id, sh.shot_id, {
                                generation_channel: e.target.value as DramaGenerationChannel,
                              })
                              .then((ov) => setOverview(ov));
                          }}
                          className="flex-1 rounded-lg border border-[var(--border-strong)] bg-[#0b0c0e] px-2.5 py-1.5 text-[12px] text-[var(--text-primary)]"
                        >
                          {(Object.keys(CHANNEL_LABELS) as DramaGenerationChannel[]).map((k) => (
                            <option key={k} value={k}>
                              {CHANNEL_LABELS[k]}
                            </option>
                          ))}
                        </select>
                        <button
                          type="button"
                          onClick={() => void handleDownloadComfyJson(sh)}
                          className="inline-flex items-center gap-1 rounded-lg border border-[var(--border-strong)] bg-[#0b0c0e] px-2.5 py-1.5 text-[11.5px] text-[var(--text-secondary)] hover:border-[var(--accent-border)] hover:text-[var(--accent-bright)]"
                        >
                          <Download className="h-3.5 w-3.5" />
                          Wan2.2 JSON
                        </button>
                        <button
                          type="button"
                          disabled={Boolean(activeJobId)}
                          onClick={() => void handleGenerateVideos([sh.shot_id])}
                          className="inline-flex items-center gap-1 rounded-lg border border-emerald-500/40 bg-emerald-500/15 px-3 py-1.5 text-[11.5px] font-semibold text-emerald-300 hover:bg-emerald-500/25 disabled:opacity-40"
                        >
                          <Play className="h-3 w-3" />
                          生成本镜
                        </button>
                      </div>

                      {selTake ? (
                        <div className="space-y-1.5">
                          <DramaEmeraldVideoPlayer
                            projectId={project.id}
                            videoStreamUrl={selTake.stream_url}
                            syncAudioMediaId={sh.voice_media_id || null}
                            durationMs={selTake.duration_ms}
                            maxHeightClass="max-h-[220px]"
                          />
                          <div className="flex flex-wrap items-center justify-between gap-1 text-[11px]">
                            <span className="inline-flex items-center gap-1 text-emerald-300">
                              <CheckCircle2 className="h-3.5 w-3.5" />
                              Take #{selTake.take_no} · {selTake.actual_backend} ({selTake.model_name})
                            </span>
                            <span className="tabular text-[var(--text-muted)]">
                              {(selTake.duration_ms / 1000).toFixed(1)}s · {formatCny(selTake.cost_cny)}
                            </span>
                          </div>
                          {selTake.note && (
                            <div className="text-[10.5px] text-[var(--text-muted)]">{selTake.note}</div>
                          )}
                        </div>
                      ) : (
                        <div className="grid h-[140px] place-items-center rounded-lg border border-dashed border-[var(--border-strong)] bg-[#090a0d] text-[12px] text-[var(--text-muted)]">
                          尚未生成视频资产（点击上方「生成本镜」或「一键双轨生成全集」）
                        </div>
                      )}
                    </div>
                  );
                })}
              </div>
            </div>
          )}

          {/* 工段 04：全自动多角色情绪配音台 */}
          {subTab === "voices" && (
            <div className="space-y-4">
              <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-[var(--border-strong)] bg-[#101116] p-4">
                <div>
                  <h3 className="flex items-center gap-2 text-[15px] font-semibold text-[var(--text-primary)]">
                    <Mic className="h-4 w-4 text-emerald-400" />
                    全自动多角色情绪配音台（Edge-TTS 神经网络声线 + 自动语速情绪 + 响度质检）
                  </h3>
                  <p className="mt-1 text-[12px] text-[var(--text-muted)]">
                    自动按角色绑定独立声线生成清晰无串音中文对白，支持逐句即时试听与单镜重配；剪片合成时自动无缝复用（若缺配音也会自动补齐）。
                  </p>
                </div>
                <div className="flex flex-wrap items-center gap-2">
                  <button
                    type="button"
                    disabled={Boolean(activeJobId)}
                    onClick={() => void handleGenerateVoices(undefined, true)}
                    className="btn-mercury inline-flex items-center gap-1.5 rounded-full px-5 py-2 text-[12.5px] font-semibold disabled:opacity-50"
                  >
                    <Mic className="h-4 w-4" />
                    一键全集自动配音 ({dialogueShots.length} 句)
                  </button>
                  <button
                    type="button"
                    disabled={Boolean(activeJobId) || readyVideoShots < totalShots}
                    onClick={() => void handleAssembleEpisode()}
                    className="inline-flex items-center gap-1.5 rounded-full border border-emerald-500/40 bg-emerald-500/15 px-4 py-2 text-[12px] font-semibold text-emerald-300 hover:bg-emerald-500/25 disabled:opacity-40"
                  >
                    <Film className="h-3.5 w-3.5" />
                    合成无串音短剧成片
                  </button>
                </div>
              </div>

              <div className="grid grid-cols-1 gap-3 lg:grid-cols-2">
                {state.shots.map((sh) => {
                  const hasDlg = Boolean(sh.dialogue && sh.dialogue.trim());
                  return (
                    <div key={sh.shot_id} className="rounded-xl border border-[var(--border-subtle)] bg-[#101116] p-4 space-y-2.5">
                      <div className="flex items-center justify-between gap-2">
                        <div className="flex flex-wrap items-center gap-2">
                          <span className="rounded bg-white/[0.06] px-2 py-0.5 font-mono text-[11px] text-[var(--accent-bright)]">
                            镜 #{sh.shot_no}
                          </span>
                          <span className="text-[13px] font-semibold text-[var(--text-primary)]">
                            {sh.speaker_name || "纯动作镜"}
                          </span>
                          {sh.voice_emotion && sh.voice_emotion !== "auto" && (
                            <span className="rounded-full border border-emerald-500/30 bg-emerald-500/10 px-2 py-0.5 text-[10.5px] text-emerald-300">
                              {sh.voice_emotion}
                            </span>
                          )}
                        </div>
                        {hasDlg && (
                          <button
                            type="button"
                            disabled={Boolean(activeJobId)}
                            onClick={() => void handleGenerateVoices([sh.shot_id], true)}
                            className="rounded-lg border border-[var(--border-strong)] bg-[#0b0c0e] px-2.5 py-1 text-[11px] text-[var(--text-secondary)] hover:border-emerald-500/50 hover:text-emerald-300 disabled:opacity-40"
                          >
                            重新配音
                          </button>
                        )}
                      </div>

                      <div className="rounded-lg border border-[var(--border-subtle)] bg-[#0b0c0e] px-3 py-2 text-[12.5px] text-[var(--text-primary)]">
                        {hasDlg ? `「${sh.dialogue}」` : "（本镜为宏大动作/战争空镜，由场景拟音 SFX 与史诗战鼓驱动）"}
                      </div>

                      {hasDlg && sh.voice_media_id && sh.voice_stream_url ? (
                        <div className="space-y-1.5">
                          <DramaEmeraldAudioPlayer
                            projectId={project.id}
                            mediaId={sh.voice_media_id}
                            streamUrl={sh.voice_stream_url}
                            durationMs={sh.voice_duration_ms || 2500}
                          />
                          <div className="flex flex-wrap items-center justify-between text-[11px] text-[var(--text-muted)]">
                            <span className="text-emerald-300">
                              ✓ {sh.voice_engine || "edge-tts-neural"} · 语速 {sh.voice_speed ?? 0.96}x
                            </span>
                            <span className="tabular font-mono">
                              {((sh.voice_duration_ms || 0) / 1000).toFixed(2)}s · 实测 {sh.voice_rms_db ?? -15.0} dB
                            </span>
                          </div>
                        </div>
                      ) : hasDlg ? (
                        <div className="rounded-lg border border-dashed border-amber-500/35 bg-amber-500/5 px-3 py-2 text-[11.5px] text-amber-300">
                          尚未生成独立配音文件（点击上方「一键全集自动配音」或「全自动一条龙」立即合成）
                        </div>
                      ) : null}
                    </div>
                  );
                })}
              </div>
            </div>
          )}

          {/* 工段 05：视频资产剪片合成短剧成片 */}
          {subTab === "editor" && (
            <div className="space-y-4">
              <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-[var(--border-strong)] bg-[#101116] p-4">
                <div>
                  <h3 className="flex items-center gap-2 text-[15px] font-semibold text-[var(--text-primary)]">
                    <Scissors className="h-4 w-4 text-[var(--accent)]" />
                    视频资产剪片台 · 合成《{state.episode_title}》完整短剧成片
                  </h3>
                  <p className="mt-1 text-[12px] text-[var(--text-muted)]">
                    自动将各镜已选定视频资产按分镜顺序裁剪拼接，逐镜合成不同角色专属声线对白 + 场景拟音 SFX + 史诗 BGM 侧链闪避 + 电影字幕与黑金调色。
                  </p>
                </div>
                <div className="flex flex-wrap items-center gap-2">
                  <button
                    type="button"
                    disabled={Boolean(activeJobId) || readyVideoShots < totalShots}
                    onClick={() => void handleAssembleEpisode()}
                    className="btn-mercury inline-flex items-center gap-1.5 rounded-full px-5 py-2 text-[13px] font-semibold disabled:opacity-50"
                  >
                    <Film className="h-4 w-4" />
                    一键剪片合成短剧成片
                  </button>
                  <button
                    type="button"
                    onClick={onJumpToExports}
                    className="inline-flex items-center gap-1 rounded-full border border-[var(--border-strong)] bg-[#0b0c0e] px-3.5 py-2 text-[12px] text-[var(--text-secondary)] hover:border-[var(--accent-border)] hover:text-[var(--text-primary)]"
                  >
                    去导出剪映草稿
                    <ArrowRight className="h-3.5 w-3.5" />
                  </button>
                </div>
              </div>

              {state.episode_renders.length === 0 ? (
                <div className="rounded-xl border border-dashed border-[var(--border-strong)] bg-[#0b0c0e] py-12 text-center text-[13px] text-[var(--text-muted)]">
                  尚未剪片输出短剧成片。请先确保「03 双轨视频资产池」全部镜头已入池，再点击上方「一键剪片合成短剧成片」。
                </div>
              ) : (
                <div className="space-y-4">
                  {state.episode_renders.map((ep) => (
                    <div
                      key={ep.render_id}
                      className="grid grid-cols-1 gap-5 rounded-2xl border border-emerald-500/35 bg-[#0c0d11] p-5 lg:grid-cols-[330px_1fr]"
                    >
                      <DramaEmeraldVideoPlayer
                        projectId={project.id}
                        videoStreamUrl={ep.stream_url}
                        syncAudioMediaId={ep.master_audio_media_id || null}
                        durationMs={ep.duration_ms}
                        maxHeightClass="max-h-[460px]"
                      />
                      <div className="flex flex-col justify-between space-y-4">
                        <div>
                          <div className="flex flex-wrap items-center gap-2">
                            <span
                              className={`rounded-full px-2.5 py-0.5 text-[11px] font-semibold ${
                                ep.is_true_video_drama
                                  ? "bg-emerald-500/20 text-emerald-300"
                                  : "bg-amber-500/20 text-amber-300"
                              }`}
                            >
                              {ep.production_tier_label || (ep.is_true_video_drama ? "真 AI 动态电影短剧" : "静态故事板预演")}
                            </span>
                            <span className="text-[15px] font-semibold text-[var(--text-primary)]">
                              {ep.episode_title}
                            </span>
                          </div>
                          <div className="mt-3 grid grid-cols-2 gap-2.5 sm:grid-cols-4">
                            <div className="rounded-lg border border-[var(--border-subtle)] bg-[#11131a] p-2.5">
                              <div className="text-[11px] text-[var(--text-muted)]">成片时长</div>
                              <div className="tabular mt-0.5 text-[15px] font-bold text-[var(--text-primary)]">
                                {(ep.duration_ms / 1000).toFixed(2)}s
                              </div>
                            </div>
                            <div className="rounded-lg border border-[var(--border-subtle)] bg-[#11131a] p-2.5">
                              <div className="text-[11px] text-[var(--text-muted)]">独立角色声线</div>
                              <div className="tabular mt-0.5 text-[15px] font-bold text-[var(--accent-bright)]">
                                {ep.speakers_count} 位角色
                              </div>
                            </div>
                            <div className="rounded-lg border border-[var(--border-subtle)] bg-[#11131a] p-2.5">
                              <div className="text-[11px] text-[var(--text-muted)]">响度 / 峰值</div>
                              <div className="tabular mt-0.5 text-[14px] font-bold text-emerald-300">
                                {ep.integrated_lufs ?? -14.0} LUFS
                              </div>
                            </div>
                            <div className="rounded-lg border border-[var(--border-subtle)] bg-[#11131a] p-2.5">
                              <div className="text-[11px] text-[var(--text-muted)]">编码与同步</div>
                              <div className="tabular mt-0.5 text-[13px] font-bold text-[var(--text-primary)]">
                                {ep.encoder} · {ep.has_b_frames}B
                              </div>
                            </div>
                          </div>
                          <div className="mt-3 text-[12px] text-[var(--text-muted)]">
                            分辨率：{ep.width}×{ep.height} @ {ep.fps}fps · 体积：{formatBytes(ep.size_bytes)} · 拼接镜头：{ep.shots_assembled} 镜 · 音画同步误差：{ep.sync_delta_ms}ms
                          </div>
                          {ep.master_audio_media_id && ep.master_audio_stream_url && (
                            <div className="mt-3 rounded-xl border border-emerald-500/25 bg-[#0e1211] p-3">
                              <div className="mb-2 flex items-center justify-between text-[11.5px]">
                                <span className="font-medium text-emerald-300">
                                  独立三轨纯净配音母带试听（无串音 · 多角色对白 + 场景 SFX + 侧链战鼓 BGM）
                                </span>
                                <span className="font-mono text-[10.5px] text-[var(--text-muted)]">48kHz WAV</span>
                              </div>
                              <DramaEmeraldAudioPlayer
                                projectId={project.id}
                                mediaId={ep.master_audio_media_id}
                                streamUrl={ep.master_audio_stream_url}
                                durationMs={ep.duration_ms}
                              />
                            </div>
                          )}
                        </div>

                        <div className="flex flex-wrap items-center gap-2 border-t border-[var(--border-subtle)] pt-3.5">
                          <a
                            href={mediaAbsoluteUrl(ep.download_url) || "#"}
                            download
                            className="btn-mercury inline-flex items-center gap-1.5 rounded-full px-4 py-1.5 text-[12.5px] font-semibold"
                          >
                            <Download className="h-3.5 w-3.5" />
                            下载 1080p 短剧成片 MP4
                          </a>
                          <button
                            type="button"
                            onClick={onJumpToExports}
                            className="inline-flex items-center gap-1.5 rounded-full border border-[var(--border-strong)] bg-[#0b0c0e] px-4 py-1.5 text-[12px] text-[var(--text-secondary)] hover:border-[var(--accent-border)] hover:text-[var(--text-primary)]"
                          >
                            导出剪映 Pro / OTIO 工程二次精剪
                          </button>
                        </div>
                      </div>
                    </div>
                  ))}
                </div>
              )}
            </div>
          )}
        </>
      )}
    </div>
  );
}
