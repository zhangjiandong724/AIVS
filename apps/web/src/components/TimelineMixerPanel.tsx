"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  Activity,
  CheckCircle2,
  Download,
  ExternalLink,
  Film,
  Layers,
  Music,
  Pause,
  Play,
  Plus,
  RefreshCw,
  ShieldAlert,
  ShieldCheck,
  Sliders,
  Sparkles,
  Square,
  Trash2,
  Volume2,
  Waves,
} from "lucide-react";
import { API_BASE, ApiClientError, api } from "@/lib/api";
import { formatBytes } from "@/lib/labels";
import type {
  AudioMixConfigItem,
  ProjectItem,
  SfxPresetId,
  TimelineClipIRItem,
  TimelineOverviewResponse,
} from "@/lib/types";

interface TimelineMixerPanelProps {
  project: ProjectItem;
  onRefreshAll: () => Promise<void>;
  onNotify: (msg: string, tone?: "info" | "ok" | "error") => void;
}

function formatMs(ms: number): string {
  const s = Math.max(0, ms) / 1000;
  const mins = Math.floor(s / 60);
  const rem = s - mins * 60;
  return `${String(mins).padStart(2, "0")}:${rem.toFixed(1).padStart(4, "0")}`;
}

function clipStyleByTrack(clip: TimelineClipIRItem): string {
  if (clip.track_id === "V1") {
    if (clip.source_kind === "upscaled_4k") {
      return "border-[var(--accent-border)] bg-[rgba(242,201,76,0.16)] text-[var(--accent-bright)]";
    }
    if (clip.source_kind === "selected_take") {
      return "border-sky-400/40 bg-sky-500/15 text-sky-200";
    }
    return "border-zinc-600/50 bg-zinc-800/70 text-zinc-200";
  }
  if (clip.track_id === "V2") {
    return "border-violet-400/40 bg-violet-500/15 text-violet-200";
  }
  if (clip.track_id === "V3") {
    return "border-emerald-400/35 bg-emerald-500/12 text-emerald-200";
  }
  if (clip.track_id === "A1") {
    return "border-amber-400/40 bg-amber-500/15 text-amber-200";
  }
  if (clip.track_id === "A2") {
    return "border-cyan-400/45 bg-cyan-500/15 text-cyan-200";
  }
  return "border-indigo-400/40 bg-indigo-500/15 text-indigo-200";
}

export function TimelineMixerPanel({
  project,
  onRefreshAll,
  onNotify,
}: TimelineMixerPanelProps) {
  const [data, setData] = useState<TimelineOverviewResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [compiling, setCompiling] = useState(false);
  const [savingMix, setSavingMix] = useState(false);
  const [selectedClip, setSelectedClip] = useState<TimelineClipIRItem | null>(null);

  // 混音参数表单状态
  const [mixCfg, setMixCfg] = useState<AudioMixConfigItem | null>(null);

  // 新增 SFX 拟音控件
  const [newSfxPreset, setNewSfxPreset] = useState<SfxPresetId>("cinematic_whoosh");
  const [newSfxSec, setNewSfxSec] = useState<number>(3.0);

  // 异步母带混音任务状态
  const [mixJobId, setMixJobId] = useState<string | null>(null);
  const [mixProgress, setMixProgress] = useState(0);
  const [mixStatusText, setMixStatusText] = useState("");

  // 统一广播级本机声卡精准播控状态（支持 Play / Pause / Resume / Seek / Instant A-B 切轨）
  const [abTrack, setAbTrack] = useState<"master" | "dry">("master");
  const [deckState, setDeckState] = useState<"playing" | "paused" | "stopped">("stopped");
  const [deckPosMs, setDeckPosMs] = useState<number>(0);
  const [deckDurMs, setDeckDurMs] = useState<number>(0);
  const [deckBusy, setDeckBusy] = useState(false);
  const [wavePeaks, setWavePeaks] = useState<number[]>(() =>
    Array.from({ length: 72 }, (_, i) => 18 + Math.round(Math.abs(Math.sin(i * 0.35)) * 55))
  );
  const deckStateRef = useRef(deckState);
  deckStateRef.current = deckState;

  // 组件卸载或切项目时自动停播，防止残留背景声音
  useEffect(() => {
    return () => {
      if (deckStateRef.current === "playing" || deckStateRef.current === "paused") {
        void api.controlLocalAudioDeck(project.id, { action: "stop" }).catch(() => undefined);
      }
    };
  }, [project.id]);

  // 播放期间每 220ms 校准本机 MCI 物理硬件真实位置（到尾自动停止归零）
  useEffect(() => {
    if (deckState !== "playing") return;
    const timer = window.setInterval(async () => {
      try {
        const st = await api.getLocalAudioDeckStatus(project.id);
        setDeckPosMs(st.position_ms || 0);
        if (st.duration_ms > 0) setDeckDurMs(st.duration_ms);
        if (st.state !== "playing") {
          setDeckState(st.state);
        }
      } catch {
        // ignore transient poll
      }
    }, 220);
    return () => window.clearInterval(timer);
  }, [deckState, project.id]);

  const loadTimeline = useCallback(async () => {
    setLoading(true);
    try {
      const res = await api.getTimeline(project.id);
      setData(res);
      setMixCfg(res.timeline.mix_config);
      setSelectedClip((prev) => {
        if (prev) {
          for (const tr of res.timeline.tracks) {
            const hit = tr.clips.find((c) => c.clip_id === prev.clip_id);
            if (hit) return hit;
          }
        }
        return res.timeline.tracks[0]?.clips[0] || null;
      });
    } catch (err) {
      const msg = err instanceof ApiClientError ? err.message : "加载 6 轨 Timeline IR 失败";
      onNotify(msg, "error");
    } finally {
      setLoading(false);
    }
  }, [onNotify, project.id]);

  useEffect(() => {
    void loadTimeline();
  }, [loadTimeline]);

  // SSE 监听三轨母带混音进度
  useEffect(() => {
    if (!mixJobId) return;
    let closed = false;
    const es = new EventSource(`${API_BASE}/api/v1/jobs/events?job_id=${mixJobId}`);

    const finish = async (ok: boolean, msg?: string) => {
      if (closed) return;
      closed = true;
      es.close();
      setMixJobId(null);
      if (ok) {
        setMixProgress(100);
        setMixStatusText(msg || "三轨侧链闪避与 -14 LUFS 两遍响度母带已完成并校验达标");
        onNotify("三轨母带混音完成：-14 LUFS 响度校验 PASS", "ok");
        await loadTimeline();
        await onRefreshAll();
      } else {
        setMixStatusText(msg || "混音母带失败");
        onNotify(msg || "三轨母带混音失败", "error");
      }
    };

    es.addEventListener("progress", (ev: MessageEvent) => {
      try {
        const d = JSON.parse(ev.data);
        if (typeof d.progress_pct === "number") setMixProgress(d.progress_pct);
        if (typeof d.message === "string") setMixStatusText(d.message);
      } catch {
        // ignore
      }
    });
    es.addEventListener("completed", () => void finish(true));
    es.addEventListener("failed", (ev: MessageEvent) => {
      try {
        const d = JSON.parse(ev.data);
        void finish(false, d.error_message || "混音异常");
      } catch {
        void finish(false);
      }
    });

    const poll = window.setInterval(async () => {
      if (closed) return;
      try {
        const j = await api.getJob(mixJobId);
        setMixProgress(j.progress_pct || 0);
        if (j.status === "succeeded") void finish(true);
        else if (j.status === "failed" || j.status === "cancelled") {
          void finish(false, j.error_message || `任务状态：${j.status}`);
        }
      } catch {
        // ignore
      }
    }, 1000);

    return () => {
      closed = true;
      es.close();
      window.clearInterval(poll);
    };
  }, [loadTimeline, mixJobId, onNotify, onRefreshAll]);

  const handleRecompile = async () => {
    setCompiling(true);
    try {
      const res = await api.compileTimeline(project.id, { auto_populate_sfx: true, fps: 30 });
      setData(res);
      setMixCfg(res.timeline.mix_config);
      onNotify("已同步最新 4K 升格镜头、安全区字幕与拟音至 6 轨 Timeline IR", "ok");
    } catch (err) {
      onNotify(err instanceof ApiClientError ? err.message : "重新编译时间轴失败", "error");
    } finally {
      setCompiling(false);
    }
  };

  const handleSaveMixConfig = async (cfgToSave: AudioMixConfigItem) => {
    setSavingMix(true);
    try {
      const res = await api.updateTimelineMixConfig(project.id, cfgToSave);
      setData(res);
      setMixCfg(res.timeline.mix_config);
      onNotify("三轨混音与侧链压缩参数已保存至 Timeline IR", "ok");
    } catch (err) {
      onNotify(err instanceof ApiClientError ? err.message : "保存混音参数失败", "error");
    } finally {
      setSavingMix(false);
    }
  };

  const handleLaunchMixMaster = async () => {
    try {
      if (mixCfg) {
        await api.updateTimelineMixConfig(project.id, mixCfg);
      }
      setMixProgress(6);
      setMixStatusText("提交三轨 sidechaincompress + 两遍 loudnorm (-14 LUFS) 混音任务...");
      const res = await api.submitTimelineAudioMix(project.id);
      setMixJobId(res.job_id);
      onNotify("已启动三轨侧链闪避与两遍 -14 LUFS 响度母带混音", "info");
    } catch (err) {
      setMixProgress(0);
      setMixStatusText("");
      onNotify(err instanceof ApiClientError ? err.message : "发起母带混音失败", "error");
    }
  };

  const handleAddSfx = async () => {
    try {
      const res = await api.addTimelineSfx(project.id, {
        preset_id: newSfxPreset,
        timeline_start_ms: Math.max(0, Math.round(newSfxSec * 1000)),
      });
      setData(res);
      onNotify(`已在 ${newSfxSec.toFixed(1)}s 处插入 A2 拟音片段`, "ok");
    } catch (err) {
      onNotify(err instanceof ApiClientError ? err.message : "插入 SFX 拟音失败", "error");
    }
  };

  const handleRemoveSfx = async (clipId: string) => {
    try {
      const res = await api.removeTimelineSfx(project.id, clipId);
      setData(res);
      if (selectedClip?.clip_id === clipId) setSelectedClip(null);
      onNotify("已移除 A2 拟音片段", "info");
    } catch (err) {
      onNotify(err instanceof ApiClientError ? err.message : "移除拟音失败", "error");
    }
  };

  const ir = data?.timeline || null;
  const report = ir?.last_mix_report || null;
  const totalMs = Math.max(1000, ir?.total_duration_ms || 1000);

  const a1Clip = useMemo(
    () => ir?.tracks.find((t) => t.id === "A1")?.clips[0] || null,
    [ir]
  );
  const activeDeckMediaId = useMemo(() => {
    if (abTrack === "dry" && a1Clip?.media_id) return a1Clip.media_id;
    return report?.mix_media_id || a1Clip?.media_id || null;
  }, [a1Clip, abTrack, report]);

  const activeDeckTotalMs = useMemo(() => {
    if (deckDurMs > 0) return deckDurMs;
    if (abTrack === "dry" && a1Clip?.duration_ms) return a1Clip.duration_ms;
    return report?.duration_ms || totalMs;
  }, [a1Clip, abTrack, deckDurMs, report, totalMs]);

  // 加载当前选定母带/干声的真实 72 段 PCM 波形轮廓
  useEffect(() => {
    if (!activeDeckMediaId) return;
    let cancelled = false;
    api
      .getAudioWaveform(project.id, activeDeckMediaId, 72)
      .then((res) => {
        if (!cancelled && res.peaks.length > 0) {
          setWavePeaks(res.peaks);
          if (res.duration_ms > 0) setDeckDurMs(res.duration_ms);
        }
      })
      .catch(() => undefined);
    return () => {
      cancelled = true;
    };
  }, [activeDeckMediaId, project.id]);

  const handleDeckTogglePlay = async () => {
    if (!activeDeckMediaId || deckBusy) return;
    setDeckBusy(true);
    try {
      if (deckState === "playing") {
        const st = await api.controlLocalAudioDeck(project.id, { action: "pause" });
        setDeckState(st.state);
        setDeckPosMs(st.position_ms);
      } else if (deckState === "paused") {
        const st = await api.controlLocalAudioDeck(project.id, {
          action: "resume",
          media_id: activeDeckMediaId,
          position_ms: deckPosMs,
        });
        setDeckState(st.state);
        setDeckPosMs(st.position_ms);
        if (st.duration_ms > 0) setDeckDurMs(st.duration_ms);
      } else {
        const startAt = deckPosMs >= activeDeckTotalMs - 150 ? 0 : deckPosMs;
        const st = await api.controlLocalAudioDeck(project.id, {
          action: "play",
          media_id: activeDeckMediaId,
          position_ms: startAt,
        });
        setDeckState(st.state);
        setDeckPosMs(st.position_ms);
        if (st.duration_ms > 0) setDeckDurMs(st.duration_ms);
      }
    } catch (err) {
      onNotify(err instanceof ApiClientError ? err.message : "音频播控失败", "error");
    } finally {
      setDeckBusy(false);
    }
  };

  const handleDeckStop = async () => {
    setDeckBusy(true);
    try {
      const st = await api.controlLocalAudioDeck(project.id, { action: "stop" });
      setDeckState(st.state);
      setDeckPosMs(0);
    } catch (err) {
      onNotify(err instanceof ApiClientError ? err.message : "停止播放失败", "error");
    } finally {
      setDeckBusy(false);
    }
  };

  const handleDeckSeek = async (targetMs: number) => {
    if (!activeDeckMediaId) return;
    const clamped = Math.max(0, Math.min(activeDeckTotalMs, Math.round(targetMs)));
    setDeckPosMs(clamped);
    try {
      const st = await api.controlLocalAudioDeck(project.id, {
        action: "seek",
        media_id: activeDeckMediaId,
        position_ms: clamped,
        auto_play: deckState === "playing",
      });
      setDeckState(st.state);
      setDeckPosMs(st.position_ms);
    } catch (err) {
      onNotify(err instanceof ApiClientError ? err.message : "定位跳转失败", "error");
    }
  };

  const handleSwitchAB = async (target: "master" | "dry") => {
    if (target === abTrack) return;
    const nextMediaId = target === "dry" ? a1Clip?.media_id : report?.mix_media_id;
    if (!nextMediaId) return;
    setAbTrack(target);
    if (deckState === "playing") {
      try {
        const st = await api.controlLocalAudioDeck(project.id, {
          action: "play",
          media_id: nextMediaId,
          position_ms: deckPosMs,
        });
        setDeckState(st.state);
        setDeckPosMs(st.position_ms);
      } catch (err) {
        onNotify(err instanceof ApiClientError ? err.message : "A/B 实时切轨失败", "error");
      }
    } else if (deckState === "paused") {
      try {
        const st = await api.controlLocalAudioDeck(project.id, {
          action: "seek",
          media_id: nextMediaId,
          position_ms: deckPosMs,
          auto_play: false,
        });
        setDeckState(st.state);
        setDeckPosMs(st.position_ms);
      } catch {
        // ignore
      }
    }
  };

  const handleOpenSystemApp = async (mediaId: string) => {
    try {
      const res = await api.playTimelineAudioLocal(project.id, mediaId, "system_app");
      onNotify(res.message, "info");
    } catch (err) {
      onNotify(err instanceof ApiClientError ? err.message : "调用系统播放器失败", "error");
    }
  };
  const a2Clips = useMemo(
    () => ir?.tracks.find((t) => t.id === "A2")?.clips || [],
    [ir]
  );
  const v1Stats = useMemo(() => {
    const v1 = ir?.tracks.find((t) => t.id === "V1")?.clips || [];
    return {
      total: v1.length,
      k4: v1.filter((c) => c.source_kind === "upscaled_4k").length,
      takes: v1.filter((c) => c.source_kind === "selected_take").length,
    };
  }, [ir]);

  if (loading && !ir) {
    return (
      <div className="flex items-center justify-center rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] py-16 text-[13.5px] text-[var(--text-muted)]">
        <RefreshCw className="mr-2 h-4 w-4 animate-spin text-[var(--accent)]" />
        正在装配 6 轨声明式 AIVS Timeline IR 与三轨音频混音母带...
      </div>
    );
  }

  if (!ir || !mixCfg) return null;

  return (
    <div className="space-y-5">
      {/* 1. 顶部 6 轨 Timeline IR 广播母带总览与响度表盘 */}
      <div className="rounded-2xl border border-[var(--border-subtle)] bg-[#0f1014] p-5">
        <div className="flex flex-wrap items-start justify-between gap-4">
          <div className="space-y-1.5">
            <div className="flex flex-wrap items-center gap-2">
              <span className="inline-flex items-center gap-1.5 rounded-full border border-[var(--accent-border)] bg-[var(--accent-surface)] px-2.5 py-0.5 text-[11.5px] font-medium text-[var(--accent-bright)]">
                <Layers className="h-3.5 w-3.5" />
                AIVS Timeline IR v{ir.schema_version} · 6 轨声明式
              </span>
              <span className="rounded-full border border-[var(--border-strong)] bg-[var(--bg-surface)] px-2.5 py-0.5 text-[11.5px] text-[var(--text-secondary)]">
                {ir.canvas.width}×{ir.canvas.height} ({ir.canvas.aspect_ratio}) · {ir.fps} fps · {formatMs(ir.total_duration_ms)}
              </span>
              {ir.watermark_enforced ? (
                <span className="inline-flex items-center gap-1 rounded-full border border-red-500/40 bg-red-500/15 px-2.5 py-0.5 text-[11.5px] font-medium text-red-300">
                  <ShieldAlert className="h-3.5 w-3.5" />
                  版权水印强制开启（{ir.blocked_license_count} 项未核验）
                </span>
              ) : (
                <span className="inline-flex items-center gap-1 rounded-full border border-emerald-500/35 bg-emerald-500/10 px-2.5 py-0.5 text-[11.5px] font-medium text-emerald-300">
                  <ShieldCheck className="h-3.5 w-3.5" />
                  版权门禁绿灯 · 可商发干净母版
                </span>
              )}
            </div>
            <h2 className="text-[17px] font-semibold tracking-tight text-[var(--text-primary)]">
              6 轨声明式时间轴 IR & 三轨专业音频混音器（Sidechain + -14 LUFS）
            </h2>
            <p className="text-[13px] text-[var(--text-secondary)]">
              统一挂载 V1（4K/定稿主画）/ V2（卖点与尾版）/ V3（平台安全区字幕）与 A1（人声触发）/ A2（拟音 SFX）/ A3（BGM 闪避），经两遍 EBU R128 loudnorm 锁定广播级响度并作为剪映 / OTIO 双轨导出的唯一权威源。
            </p>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <button
              type="button"
              disabled={compiling || Boolean(mixJobId)}
              onClick={() => void handleRecompile()}
              className="inline-flex items-center gap-1.5 rounded-xl border border-[var(--border-strong)] bg-[var(--bg-surface)] px-3 py-2 text-[12.5px] text-[var(--text-secondary)] hover:text-[var(--text-primary)]"
            >
              <RefreshCw className={`h-3.5 w-3.5 ${compiling ? "animate-spin" : ""}`} />
              同步最新镜头编译 IR
            </button>
            <button
              type="button"
              disabled={Boolean(mixJobId)}
              onClick={() => void handleLaunchMixMaster()}
              className="btn-mercury inline-flex items-center gap-1.5 rounded-xl px-4 py-2 text-[13px] font-semibold disabled:opacity-45"
            >
              <Sparkles className="h-3.5 w-3.5" />
              {mixJobId ? `母带混音中 ${mixProgress}%` : "一键三轨闪避 + 两遍 -14 LUFS 母带混音"}
            </button>
          </div>
        </div>

        {/* 4 格广播级响度与轨道实测指标 */}
        <div className="mt-4 grid grid-cols-2 gap-3 lg:grid-cols-4">
          <div className="rounded-xl border border-[var(--border-subtle)] bg-[#0b0c0f] p-3.5">
            <div className="text-[11.5px] text-[var(--text-muted)]">EBU R128 实测集成响度</div>
            <div className="tabular mt-1 flex items-baseline gap-2">
              <span
                className={`text-[20px] font-semibold ${
                  report
                    ? report.lufs_within_spec
                      ? "text-emerald-300"
                      : "text-amber-300"
                    : "text-[var(--text-muted)]"
                }`}
              >
                {report ? `${report.integrated_lufs.toFixed(2)} LUFS` : "待混音"}
              </span>
              <span className="text-[11.5px] text-[var(--text-muted)]">红线 -15 ~ -13</span>
            </div>
          </div>

          <div className="rounded-xl border border-[var(--border-subtle)] bg-[#0b0c0f] p-3.5">
            <div className="text-[11.5px] text-[var(--text-muted)]">True Peak 真峰值 / 削波</div>
            <div className="tabular mt-1 flex items-baseline gap-2">
              <span
                className={`text-[20px] font-semibold ${
                  report
                    ? report.true_peak_within_spec && !report.clipping_detected
                      ? "text-emerald-300"
                      : "text-red-300"
                    : "text-[var(--text-muted)]"
                }`}
              >
                {report ? `${report.true_peak_dbtp.toFixed(2)} dBTP` : "待检测"}
              </span>
              <span className="text-[11.5px] text-[var(--text-muted)]">上限 ≤ -1.0</span>
            </div>
          </div>

          <div className="rounded-xl border border-[var(--border-subtle)] bg-[#0b0c0f] p-3.5">
            <div className="text-[11.5px] text-[var(--text-muted)]">BGM 侧链闪避实测衰减</div>
            <div className="tabular mt-1 flex items-baseline gap-2">
              <span className="text-[20px] font-semibold text-[var(--accent-bright)]">
                {report ? `-${report.bgm_ducking_depth_db.toFixed(1)} dB` : "待测量"}
              </span>
              <span className="text-[11.5px] text-[var(--text-muted)]">人声触发闪避</span>
            </div>
          </div>

          <div className="rounded-xl border border-[var(--border-subtle)] bg-[#0b0c0f] p-3.5">
            <div className="text-[11.5px] text-[var(--text-muted)]">V1 画面装配统计</div>
            <div className="tabular mt-1 text-[16px] font-semibold text-[var(--text-primary)]">
              {v1Stats.total} 镜{" "}
              <span className="text-[12px] font-normal text-[var(--accent-bright)]">
                （{v1Stats.k4} 镜 4K · {v1Stats.takes} 镜 Take）
              </span>
            </div>
          </div>
        </div>

        {(mixJobId || mixStatusText) && (
          <div className="mt-4 rounded-xl border border-[var(--accent-border)] bg-[var(--accent-surface)] px-4 py-3">
            <div className="flex items-center justify-between text-[12.5px]">
              <span className="font-medium text-[var(--accent-bright)]">{mixStatusText}</span>
              <span className="tabular font-semibold text-[var(--text-primary)]">{mixProgress}%</span>
            </div>
            <div className="mt-2 h-1.5 overflow-hidden rounded-full bg-black/50">
              <div
                className="h-full rounded-full bg-gradient-to-r from-[#8b95a7] via-[#f2c94c] to-[#e5e9f0] transition-all duration-300"
                style={{ width: `${Math.max(5, Math.min(100, mixProgress))}%` }}
              />
            </div>
          </div>
        )}
      </div>

      {/* 2. 6 轨声明式可视化时间轴（NLE Multi-Track Viewer） */}
      <div className="rounded-2xl border border-[var(--border-subtle)] bg-[#0b0c0f] p-4">
        <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-2 text-[14px] font-semibold text-[var(--text-primary)]">
            <Film className="h-4 w-4 text-[var(--accent)]" />
            6 轨声明式时间轴视图（V1–V3 视觉轨 + A1–A3 专业音频轨）
          </div>
          <div className="flex flex-wrap items-center gap-3 text-[11.5px] text-[var(--text-muted)]">
            <span className="inline-flex items-center gap-1">
              <span className="h-2.5 w-2.5 rounded-sm bg-[rgba(242,201,76,0.55)]" /> 4K 升格母版
            </span>
            <span className="inline-flex items-center gap-1">
              <span className="h-2.5 w-2.5 rounded-sm bg-sky-400/50" /> 720p 定稿 Take
            </span>
            <span className="inline-flex items-center gap-1">
              <span className="h-2.5 w-2.5 rounded-sm bg-emerald-400/45" /> 安全区字幕
            </span>
            <span className="inline-flex items-center gap-1">
              <span className="h-2.5 w-2.5 rounded-sm bg-cyan-400/50" /> 拟音 SFX
            </span>
          </div>
        </div>

        {/* 时间标尺 */}
        <div className="mb-2 flex items-center pl-[172px] text-[10.5px] text-[var(--text-muted)]">
          <div className="tabular flex w-full justify-between border-b border-[var(--border-subtle)] pb-1">
            <span>00:00.0</span>
            <span>{formatMs(totalMs * 0.25)}</span>
            <span>{formatMs(totalMs * 0.5)}</span>
            <span>{formatMs(totalMs * 0.75)}</span>
            <span>{formatMs(totalMs)}</span>
          </div>
        </div>

        {/* 6 条轨道 */}
        <div className="space-y-2">
          {ir.tracks.map((tr) => (
            <div key={tr.id} className="flex items-stretch gap-2">
              <div className="flex w-[164px] shrink-0 flex-col justify-center rounded-lg border border-[var(--border-subtle)] bg-[#121318] px-2.5 py-2">
                <div className="flex items-center justify-between text-[12px] font-semibold text-[var(--text-primary)]">
                  <span>{tr.id}</span>
                  <span className="tabular text-[10.5px] text-[var(--text-muted)]">{tr.clips.length} 段</span>
                </div>
                <div className="truncate text-[11px] text-[var(--text-secondary)]">
                  {tr.name.replace(`${tr.id} · `, "")}
                </div>
                {tr.duck_under_track && (
                  <span className="mt-0.5 text-[10px] text-[var(--accent-bright)]">
                    Duck → {tr.duck_target_db} dBFS
                  </span>
                )}
              </div>

              <div className="relative h-12 min-w-0 flex-1 overflow-hidden rounded-lg border border-[var(--border-subtle)] bg-[#090a0d]">
                {tr.clips.length === 0 ? (
                  <div className="flex h-full items-center px-3 text-[11.5px] text-[var(--text-muted)]">
                    空轨道（可编译或手动插入片段）
                  </div>
                ) : (
                  tr.clips.map((clip) => {
                    const leftPct = Math.min(98, (clip.timeline_start_ms / totalMs) * 100);
                    const widthPct = Math.max(1.8, Math.min(100 - leftPct, (clip.duration_ms / totalMs) * 100));
                    const isSel = selectedClip?.clip_id === clip.clip_id;
                    return (
                      <button
                        key={clip.clip_id}
                        type="button"
                        onClick={() => setSelectedClip(clip)}
                        style={{ left: `${leftPct}%`, width: `${widthPct}%` }}
                        title={`${clip.label} (${formatMs(clip.timeline_start_ms)} · ${(clip.duration_ms / 1000).toFixed(2)}s)`}
                        className={`absolute top-1 bottom-1 overflow-hidden rounded-md border px-1.5 text-left text-[10.5px] font-medium transition-all ${clipStyleByTrack(
                          clip
                        )} ${isSel ? "ring-1 ring-[#F2C94C] brightness-125" : "hover:brightness-115"}`}
                      >
                        <div className="truncate leading-tight">{clip.label}</div>
                        <div className="tabular truncate text-[9.5px] opacity-75">
                          {(clip.duration_ms / 1000).toFixed(1)}s
                          {clip.source_kind === "upscaled_4k" ? " · 4K" : ""}
                        </div>
                      </button>
                    );
                  })
                )}
              </div>
            </div>
          ))}
        </div>

        {/* 选中片段 IR 检视条 */}
        {selectedClip && (
          <div className="mt-3 flex flex-wrap items-center justify-between gap-2 rounded-xl border border-[var(--border-subtle)] bg-[#121318] px-3.5 py-2.5 text-[12px]">
            <div className="flex flex-wrap items-center gap-3">
              <span className="rounded bg-[var(--accent-surface)] px-2 py-0.5 font-semibold text-[var(--accent-bright)]">
                {selectedClip.track_id} · {selectedClip.clip_id}
              </span>
              <span className="font-medium text-[var(--text-primary)]">{selectedClip.label}</span>
              <span className="tabular text-[var(--text-muted)]">
                起止：{formatMs(selectedClip.timeline_start_ms)} →{" "}
                {formatMs(selectedClip.timeline_start_ms + selectedClip.duration_ms)}（
                {selectedClip.duration_ms}ms / {selectedClip.timeline_start_ms * 1000}μs）
              </span>
              {selectedClip.source_kind && (
                <span className="rounded border border-[var(--border-strong)] px-1.5 py-0.5 text-[11px] text-[var(--text-secondary)]">
                  {selectedClip.source_kind}
                </span>
              )}
            </div>
            {selectedClip.text && (
              <span className="max-w-md truncate text-[12px] text-[var(--text-secondary)]">
                「{selectedClip.text}」
              </span>
            )}
          </div>
        )}
      </div>

      {/* 3. 下半区：三轨混音控制台 & 广播级母带质检试听 */}
      <div className="grid grid-cols-1 gap-5 xl:grid-cols-12">
        {/* 左侧 7 栏：三轨增益 + 侧链压缩 + A2 拟音片段编辑器 */}
        <div className="space-y-4 rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-5 xl:col-span-7">
          <div className="flex items-center justify-between">
            <div className="flex items-center gap-2 text-[14px] font-semibold text-[var(--text-primary)]">
              <Sliders className="h-4 w-4 text-[var(--accent)]" />
              三轨混音推子与侧链压缩器（Sidechain Compressor）
            </div>
            <button
              type="button"
              disabled={savingMix}
              onClick={() => void handleSaveMixConfig(mixCfg)}
              className="rounded-lg border border-[var(--accent-border)] bg-[var(--accent-surface)] px-3 py-1 text-[12px] font-medium text-[var(--accent-bright)]"
            >
              {savingMix ? "保存中..." : "保存混音参数"}
            </button>
          </div>

          <div className="grid grid-cols-1 gap-4 sm:grid-cols-3">
            <div className="rounded-xl border border-[var(--border-subtle)] bg-[#0c0d10] p-3">
              <div className="flex items-center justify-between text-[12px]">
                <span className="font-medium text-amber-200">A1 人声增益</span>
                <span className="tabular font-semibold text-[var(--text-primary)]">
                  {mixCfg.a1_dialogue_gain_db >= 0 ? "+" : ""}
                  {mixCfg.a1_dialogue_gain_db.toFixed(1)} dB
                </span>
              </div>
              <input
                type="range"
                min={-12}
                max={6}
                step={0.5}
                value={mixCfg.a1_dialogue_gain_db}
                onChange={(e) => setMixCfg({ ...mixCfg, a1_dialogue_gain_db: Number(e.target.value) })}
                className="mt-2 w-full accent-[#F2C94C]"
              />
            </div>

            <div className="rounded-xl border border-[var(--border-subtle)] bg-[#0c0d10] p-3">
              <div className="flex items-center justify-between text-[12px]">
                <span className="font-medium text-cyan-200">A2 拟音 SFX</span>
                <span className="tabular font-semibold text-[var(--text-primary)]">
                  {mixCfg.a2_sfx_gain_db.toFixed(1)} dB
                </span>
              </div>
              <input
                type="range"
                min={-20}
                max={0}
                step={0.5}
                value={mixCfg.a2_sfx_gain_db}
                onChange={(e) => setMixCfg({ ...mixCfg, a2_sfx_gain_db: Number(e.target.value) })}
                className="mt-2 w-full accent-[#F2C94C]"
              />
            </div>

            <div className="rounded-xl border border-[var(--border-subtle)] bg-[#0c0d10] p-3">
              <div className="flex items-center justify-between text-[12px]">
                <span className="font-medium text-indigo-200">A3 BGM 铺底</span>
                <span className="tabular font-semibold text-[var(--text-primary)]">
                  {mixCfg.a3_bgm_gain_db.toFixed(1)} dB
                </span>
              </div>
              <input
                type="range"
                min={-26}
                max={-6}
                step={0.5}
                value={mixCfg.a3_bgm_gain_db}
                onChange={(e) => setMixCfg({ ...mixCfg, a3_bgm_gain_db: Number(e.target.value) })}
                className="mt-2 w-full accent-[#F2C94C]"
              />
            </div>
          </div>

          {/* 侧链压缩与目标 LUFS */}
          <div className="grid grid-cols-1 gap-3 rounded-xl border border-[var(--border-subtle)] bg-[#0c0d10] p-3.5 sm:grid-cols-3">
            <label className="flex cursor-pointer items-center gap-2 text-[12.5px] text-[var(--text-primary)]">
              <input
                type="checkbox"
                checked={mixCfg.sidechain_enabled}
                onChange={(e) => setMixCfg({ ...mixCfg, sidechain_enabled: e.target.checked })}
                className="h-4 w-4 accent-[#F2C94C]"
              />
              人声触发 BGM 闪避
            </label>
            <div className="text-[12px]">
              <span className="text-[var(--text-muted)]">目标响度：</span>
              <span className="tabular font-semibold text-emerald-300">
                {mixCfg.target_lufs.toFixed(1)} LUFS（±1.0）
              </span>
            </div>
            <div className="text-[12px]">
              <span className="text-[var(--text-muted)]">压缩比 / 释音：</span>
              <span className="tabular font-semibold text-[var(--text-primary)]">
                {mixCfg.sidechain_ratio}:1 · {mixCfg.sidechain_release_ms}ms
              </span>
            </div>
          </div>

          {/* A2 拟音 SFX 快捷排布 */}
          <div className="border-t border-[var(--border-subtle)] pt-3.5">
            <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
              <span className="text-[12.5px] font-semibold text-[var(--text-primary)]">
                A2 画面拟音 SFX 排布（{a2Clips.length} 段）
              </span>
              <div className="flex flex-wrap items-center gap-2">
                <select
                  value={newSfxPreset}
                  onChange={(e) => setNewSfxPreset(e.target.value as SfxPresetId)}
                  className="px-2.5 py-1 text-[12px]"
                >
                  {data?.sfx_presets.map((p) => (
                    <option key={p.id} value={p.id}>
                      {p.label}
                    </option>
                  ))}
                </select>
                <input
                  type="number"
                  min={0}
                  max={Math.round(totalMs / 1000)}
                  step={0.5}
                  value={newSfxSec}
                  onChange={(e) => setNewSfxSec(Number(e.target.value))}
                  className="tabular w-20 px-2 py-1 text-[12px]"
                  title="插入时间点（秒）"
                />
                <button
                  type="button"
                  onClick={() => void handleAddSfx()}
                  className="inline-flex items-center gap-1 rounded-lg border border-[var(--border-strong)] bg-[#14161c] px-2.5 py-1 text-[12px] text-[var(--text-primary)] hover:border-[var(--accent-border)]"
                >
                  <Plus className="h-3.5 w-3.5" />
                  插入拟音
                </button>
              </div>
            </div>

            <div className="max-h-36 space-y-1.5 overflow-y-auto pr-1">
              {a2Clips.map((c) => (
                <div
                  key={c.clip_id}
                  className="flex items-center justify-between rounded-lg border border-[var(--border-subtle)] bg-[#0c0d10] px-3 py-1.5 text-[12px]"
                >
                  <div className="flex items-center gap-2 truncate">
                    <Music className="h-3.5 w-3.5 shrink-0 text-cyan-300" />
                    <span className="tabular text-[var(--accent-bright)]">{formatMs(c.timeline_start_ms)}</span>
                    <span className="truncate text-[var(--text-primary)]">{c.label}</span>
                  </div>
                  <button
                    type="button"
                    onClick={() => void handleRemoveSfx(c.clip_id)}
                    className="rounded p-1 text-[var(--text-muted)] hover:text-red-300"
                    title="删除拟音"
                  >
                    <Trash2 className="h-3.5 w-3.5" />
                  </button>
                </div>
              ))}
            </div>
          </div>
        </div>

        {/* 右侧 5 栏：广播级母带试听与 EBU R128 终检报告 */}
        <div className="space-y-4 rounded-2xl border border-[var(--border-subtle)] bg-[#0c0d10] p-5 xl:col-span-5">
          <div className="flex items-center justify-between">
            <div className="flex items-center gap-2 text-[14px] font-semibold text-[var(--text-primary)]">
              <Waves className="h-4 w-4 text-[var(--accent)]" />
              广播级 -14 LUFS 成品母带试听与质检
            </div>
            {report && (
              <a
                href={api.timelineMasterDownloadUrl(project.id, report.mix_media_id)}
                download
                className="inline-flex items-center gap-1 rounded-lg border border-[var(--accent-border)] bg-[var(--accent-surface)] px-2.5 py-1 text-[11.5px] font-medium text-[var(--accent-bright)]"
              >
                <Download className="h-3.5 w-3.5" />
                下载 48kHz WAV
              </a>
            )}
          </div>

          {report ? (
            <div className="space-y-3.5">
              <div
                className={`rounded-xl border p-3.5 ${
                  report.qc_passed
                    ? "border-emerald-500/35 bg-emerald-500/10"
                    : "border-amber-500/35 bg-amber-500/10"
                }`}
              >
                <div className="flex items-center justify-between text-[13px] font-semibold">
                  <span className={report.qc_passed ? "text-emerald-300" : "text-amber-300"}>
                    <CheckCircle2 className="mr-1.5 inline h-4 w-4" />
                    EBU R128 两遍母带终检：{report.qc_passed ? "100% 达标 PASS" : "需微调"}
                  </span>
                  <span className="tabular text-[12px] text-[var(--text-secondary)]">
                    误差 {report.lufs_error_db.toFixed(2)} dB
                  </span>
                </div>
                <div className="mt-2.5 grid grid-cols-2 gap-2 text-[11.5px]">
                  <div className="rounded-lg bg-black/40 px-2.5 py-1.5">
                    <span className="text-[var(--text-muted)]">混前预混响度：</span>
                    <span className="tabular font-medium text-[var(--text-primary)]">
                      {report.premix_integrated_lufs?.toFixed(2) ?? "-"} LUFS
                    </span>
                  </div>
                  <div className="rounded-lg bg-black/40 px-2.5 py-1.5">
                    <span className="text-[var(--text-muted)]">最终母带响度：</span>
                    <span className="tabular font-semibold text-emerald-300">
                      {report.integrated_lufs.toFixed(2)} LUFS
                    </span>
                  </div>
                  <div className="rounded-lg bg-black/40 px-2.5 py-1.5">
                    <span className="text-[var(--text-muted)]">True Peak：</span>
                    <span className="tabular font-semibold text-emerald-300">
                      {report.true_peak_dbtp.toFixed(2)} dBTP
                    </span>
                  </div>
                  <div className="rounded-lg bg-black/40 px-2.5 py-1.5">
                    <span className="text-[var(--text-muted)]">动态范围 LRA：</span>
                    <span className="tabular font-medium text-[var(--text-primary)]">
                      {report.loudness_range_lu.toFixed(2)} LU
                    </span>
                  </div>
                </div>
              </div>

              {/* 统一广播棚拍级精准听音台（单一播放/暂停/断点续播/毫秒波形拖动 + A/B 实时无缝切轨） */}
              <div className="rounded-xl border border-[var(--accent-border)] bg-[#121318] p-4">
                {/* A/B 实时对照切换胶囊 */}
                <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
                  <div className="inline-flex rounded-lg border border-[var(--border-strong)] bg-[#090a0d] p-0.5 text-[11.5px]">
                    <button
                      type="button"
                      onClick={() => void handleSwitchAB("master")}
                      className={`rounded-md px-2.5 py-1 font-medium transition-colors ${
                        abTrack === "master"
                          ? "bg-[var(--accent-surface)] text-[var(--accent-bright)]"
                          : "text-[var(--text-muted)] hover:text-[var(--text-primary)]"
                      }`}
                    >
                      A · 三轨混音母带 ({report.integrated_lufs.toFixed(1)} LUFS)
                    </button>
                    {a1Clip?.media_id && (
                      <button
                        type="button"
                        onClick={() => void handleSwitchAB("dry")}
                        className={`rounded-md px-2.5 py-1 font-medium transition-colors ${
                          abTrack === "dry"
                            ? "bg-[var(--accent-surface)] text-[var(--accent-bright)]"
                            : "text-[var(--text-muted)] hover:text-[var(--text-primary)]"
                        }`}
                      >
                        B · A1 人声干声对照
                      </button>
                    )}
                  </div>
                  <span className="tabular text-[11.5px] text-[var(--text-muted)]">
                    48kHz 立体声 · {formatBytes(report.size_bytes)}
                  </span>
                </div>

                {/* 72 段真实 PCM 可点击波形轨 */}
                <div
                  className="mb-2.5 flex h-14 cursor-pointer items-end gap-[2px] rounded-xl border border-[var(--border-subtle)] bg-[#08090c] px-2.5 py-2"
                  title="点击波形任意位置精准跳转"
                >
                  {wavePeaks.map((pk, idx) => {
                    const ratio = activeDeckTotalMs > 0 ? deckPosMs / activeDeckTotalMs : 0;
                    const barPos = (idx + 0.5) / wavePeaks.length;
                    const passed = barPos <= ratio;
                    const isHead = Math.abs(barPos - ratio) < 1 / wavePeaks.length;
                    return (
                      <button
                        key={idx}
                        type="button"
                        onClick={() => void handleDeckSeek((idx / wavePeaks.length) * activeDeckTotalMs)}
                        className="h-full flex-1 flex items-end focus:outline-none"
                        aria-label={`跳转至 ${formatMs((idx / wavePeaks.length) * activeDeckTotalMs)}`}
                      >
                        <span
                          className="w-full rounded-[2px] transition-all duration-100"
                          style={{
                            height: `${pk}%`,
                            background: isHead
                              ? "#FFFFFF"
                              : passed
                                ? deckState === "playing"
                                  ? "#F2C94C"
                                  : "#D4AF37"
                                : "rgba(148,163,184,0.28)",
                          }}
                        />
                      </button>
                    );
                  })}
                </div>

                {/* 精确毫秒拖动进度滑块 */}
                <div className="mb-3 flex items-center gap-2.5">
                  <span className="tabular w-12 text-[11.5px] font-semibold text-[var(--accent-bright)]">
                    {formatMs(deckPosMs)}
                  </span>
                  <input
                    type="range"
                    min={0}
                    max={Math.max(1000, activeDeckTotalMs)}
                    step={100}
                    value={Math.min(deckPosMs, Math.max(1000, activeDeckTotalMs))}
                    onChange={(e) => void handleDeckSeek(Number(e.target.value))}
                    className="h-1.5 flex-1 cursor-pointer accent-[#F2C94C]"
                  />
                  <span className="tabular w-12 text-right text-[11.5px] text-[var(--text-muted)]">
                    {formatMs(activeDeckTotalMs)}
                  </span>
                </div>

                {/* 唯一统一播控按键栏 */}
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="flex items-center gap-2">
                    <button
                      type="button"
                      disabled={deckBusy || !activeDeckMediaId}
                      onClick={() => void handleDeckTogglePlay()}
                      className="btn-mercury inline-flex items-center gap-1.5 rounded-xl px-4 py-1.5 text-[12.5px] font-semibold disabled:opacity-50"
                    >
                      {deckState === "playing" ? (
                        <>
                          <Pause className="h-3.5 w-3.5 fill-current" />
                          暂停播放
                        </>
                      ) : (
                        <>
                          <Play className="h-3.5 w-3.5 fill-current" />
                          {deckState === "paused" ? "继续播放" : "开始播放"}
                        </>
                      )}
                    </button>

                    <button
                      type="button"
                      disabled={deckBusy || deckState === "stopped"}
                      onClick={() => void handleDeckStop()}
                      className="inline-flex items-center gap-1 rounded-xl border border-[var(--border-strong)] bg-[#0c0d10] px-3 py-1.5 text-[12px] text-[var(--text-secondary)] hover:text-[var(--text-primary)] disabled:opacity-40"
                    >
                      <Square className="h-3 w-3 fill-current" />
                      停止归零
                    </button>
                  </div>

                  <button
                    type="button"
                    onClick={() => activeDeckMediaId && void handleOpenSystemApp(activeDeckMediaId)}
                    className="inline-flex items-center gap-1 rounded-lg border border-[var(--border-strong)] bg-[#0c0d10] px-2.5 py-1 text-[11.5px] text-[var(--text-secondary)] hover:text-[var(--text-primary)]"
                    title="使用 Windows 系统默认播放器打开"
                  >
                    <ExternalLink className="h-3 w-3" />
                    系统播放器
                  </button>
                </div>

                <p className="mt-2.5 text-[11px] leading-relaxed text-[var(--text-muted)]">
                  <Volume2 className="mr-1 inline h-3 w-3 text-emerald-300" />
                  本机声卡精准播控已接管：点暂停即毫秒刹停、再点从断点续播，点击波形或拖动滑块可任意跳转，播放中切换 A/B 可同时间点无缝对比母带与人声干声。
                </p>
              </div>
            </div>
          ) : (
            <div className="flex flex-col items-center justify-center rounded-xl border border-dashed border-[var(--border-strong)] py-10 text-center">
              <Activity className="h-7 w-7 text-[var(--accent)]" />
              <div className="mt-2 text-[13.5px] font-medium text-[var(--text-primary)]">
                尚未生成 -14 LUFS 广播母带
              </div>
              <p className="mt-1 max-w-xs text-[12px] text-[var(--text-muted)]">
                点击右上角水银按钮，立即将 A1 人声 + A2 拟音 + A3 侧链闪避 BGM 混合为广播级母带并出具实测响度报告。
              </p>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
