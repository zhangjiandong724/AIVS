"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  ArrowRight,
  CheckCircle2,
  FolderOpen,
  Loader2,
  Mic,
  Music,
  Pause,
  Play,
  RotateCcw,
  ShieldAlert,
  Sparkles,
  Volume2,
  Waves,
} from "lucide-react";
import { ApiClientError, api, mediaAbsoluteUrl } from "@/lib/api";
import { formatCny, formatDurationMs } from "@/lib/labels";
import type { AudioAlignmentPayload, MediaFileItem, PlanVersionItem, ProjectItem } from "@/lib/types";

interface AudioLockPanelProps {
  project: ProjectItem;
  media: MediaFileItem[];
  onOpenFileDrawer: () => void;
  onJumpToShots: () => void;
  onRefreshProjectData: () => Promise<void>;
  onRefreshAll: () => Promise<void>;
  onNotify: (msg: string, tone?: "info" | "ok" | "error") => void;
}

const VOICE_PRESETS = [
  { id: "zh_commercial_warm_male", label: "商业质感沉稳男声（产品大片首选）" },
  { id: "zh_luxury_calm_female", label: "高定优雅知性女声（轻奢/美妆/品牌）" },
  { id: "zh_founder_storyteller", label: "主理人温暖独白声（生活方式共鸣）" },
  { id: "zh_energetic_promo", label: "高能节奏带货男声（短视频强转化）" },
] as const;

function EmeraldAudioTrackPlayer({
  src,
  durationMsFallback,
}: {
  src?: string;
  durationMsFallback: number;
}) {
  const audioRef = useRef<HTMLAudioElement | null>(null);
  const [playing, setPlaying] = useState(false);
  const [curSec, setCurSec] = useState(0);
  const [durSec, setDurSec] = useState(Math.max(0.1, durationMsFallback / 1000));

  useEffect(() => {
    setDurSec(Math.max(0.1, durationMsFallback / 1000));
    setCurSec(0);
    setPlaying(false);
  }, [src, durationMsFallback]);

  useEffect(() => {
    let raf = 0;
    const tick = () => {
      const a = audioRef.current;
      if (a && !a.paused) {
        setCurSec(a.currentTime || 0);
        if (Number.isFinite(a.duration) && a.duration > 0) setDurSec(a.duration);
        raf = requestAnimationFrame(tick);
      }
    };
    if (playing) raf = requestAnimationFrame(tick);
    return () => {
      if (raf) cancelAnimationFrame(raf);
    };
  }, [playing]);

  const togglePlay = () => {
    const a = audioRef.current;
    if (!a || !src) return;
    if (a.paused) {
      void a.play();
    } else {
      a.pause();
    }
  };

  const seekToRatio = (ratio: number) => {
    const a = audioRef.current;
    if (!a) return;
    const target = Math.max(0, Math.min(durSec, durSec * ratio));
    a.currentTime = target;
    setCurSec(target);
  };

  const pct = Math.max(0, Math.min(100, (curSec / Math.max(0.1, durSec)) * 100));
  const fmt = (sec: number) => {
    const m = Math.floor(sec / 60);
    const s = Math.floor(sec % 60);
    const ms = Math.floor((sec - Math.floor(sec)) * 10);
    return `${String(m).padStart(2, "0")}:${String(s).padStart(2, "0")}.${ms}`;
  };

  return (
    <div className="space-y-2">
      <audio
        ref={audioRef}
        preload="metadata"
        src={src}
        onPlay={() => setPlaying(true)}
        onPause={() => setPlaying(false)}
        onEnded={() => {
          setPlaying(false);
          setCurSec(durSec);
        }}
        onLoadedMetadata={(e) => {
          const d = e.currentTarget.duration;
          if (Number.isFinite(d) && d > 0) setDurSec(d);
        }}
      />
      <div className="flex items-center gap-2.5">
        <button
          type="button"
          onClick={togglePlay}
          className="btn-mercury inline-flex h-8 w-8 shrink-0 items-center justify-center rounded-full"
          title={playing ? "暂停" : "播放主配音"}
        >
          {playing ? <Pause className="h-3.5 w-3.5" /> : <Play className="ml-0.5 h-3.5 w-3.5" />}
        </button>
        <button
          type="button"
          onClick={() => {
            if (audioRef.current) {
              audioRef.current.pause();
              audioRef.current.currentTime = 0;
            }
            setPlaying(false);
            setCurSec(0);
          }}
          className="inline-flex h-7 w-7 shrink-0 items-center justify-center rounded-full border border-[var(--border-subtle)] bg-white/[0.03] text-[var(--text-muted)] hover:text-[var(--text-primary)]"
          title="归零"
        >
          <RotateCcw className="h-3 w-3" />
        </button>
        <div
          role="slider"
          aria-label="主配音时间轴进度"
          aria-valuemin={0}
          aria-valuemax={Math.round(durSec * 1000)}
          aria-valuenow={Math.round(curSec * 1000)}
          tabIndex={0}
          onClick={(e) => {
            const rect = e.currentTarget.getBoundingClientRect();
            seekToRatio((e.clientX - rect.left) / Math.max(1, rect.width));
          }}
          className="relative h-2.5 flex-1 cursor-pointer overflow-hidden rounded-full bg-white/10"
        >
          <div
            className="h-full rounded-full"
            style={{
              width: `${pct}%`,
              background: "linear-gradient(90deg, #10B981 0%, #34D399 100%)",
              boxShadow: "0 0 10px rgba(16,185,129,0.55)",
            }}
          />
        </div>
        <span className="tabular shrink-0 font-mono text-[11px] text-emerald-300">
          {fmt(curSec)} / {fmt(durSec)}
        </span>
      </div>
    </div>
  );
}

export function AudioLockPanel({
  project,
  media,
  onOpenFileDrawer,
  onJumpToShots,
  onRefreshProjectData,
  onRefreshAll,
  onNotify,
}: AudioLockPanelProps) {
  const audioFiles = useMemo(() => media.filter((m) => m.mime_type.startsWith("audio/")), [media]);

  const [activePlan, setActivePlan] = useState<PlanVersionItem | null>(null);
  const [alignment, setAlignment] = useState<AudioAlignmentPayload | null>(null);

  const [sourceMode, setSourceMode] = useState<"ai_tts" | "uploaded_voice">("ai_tts");
  const [uploadedMediaId, setUploadedMediaId] = useState<string>(audioFiles[0]?.id || "");
  const [voiceId, setVoiceId] = useState<string>(VOICE_PRESETS[0].id);
  const [speed, setSpeed] = useState<number>(1.0);
  const [includeBgm, setIncludeBgm] = useState<boolean>(true);
  const [bgmMood, setBgmMood] = useState<string>("暗黑影棚高定电子律动");

  const [busy, setBusy] = useState(false);
  const [errorBanner, setErrorBanner] = useState<{ code: string; message: string } | null>(null);

  useEffect(() => {
    if (!uploadedMediaId && audioFiles.length > 0) {
      setUploadedMediaId(audioFiles[0].id);
    }
  }, [uploadedMediaId, audioFiles]);

  const loadAudioState = useCallback(async () => {
    try {
      const plans = await api.listPlans(project.id);
      const act = plans.find((p) => p.is_active) || plans[0] || null;
      setActivePlan(act);
      if (act) {
        const st = await api.getAudioLock(project.id, act.id);
        setAlignment(st.alignment);
      } else {
        setAlignment(null);
      }
    } catch (err) {
      onNotify(err instanceof Error ? err.message : "加载音轨对齐状态失败", "error");
    }
  }, [project.id, onNotify]);

  useEffect(() => {
    setErrorBanner(null);
    void loadAudioState();
  }, [project.id, loadAudioState]);

  const handleRunAudioLock = async () => {
    if (!activePlan) {
      onNotify("请先在「脚本与广告法」生成并激活商业脚本文案", "error");
      return;
    }
    if (sourceMode === "uploaded_voice" && !uploadedMediaId) {
      onNotify("请先选择或导入一条真人实拍音频（WAV/MP3）", "error");
      return;
    }
    setBusy(true);
    setErrorBanner(null);
    try {
      const res = await api.runAudioLock(project.id, activePlan.id, {
        source_mode: sourceMode,
        uploaded_audio_media_id: sourceMode === "uploaded_voice" ? uploadedMediaId : null,
        voice_id: voiceId,
        speed,
        include_bgm: includeBgm,
        bgm_mood: bgmMood.trim() || "暗黑影棚高定电子律动",
      });
      setAlignment(res.alignment);
      await onRefreshProjectData();
      await onRefreshAll();
      const cost = res.ledger_entries.reduce((acc, x) => acc + x.amount_cny, 0);
      onNotify(
        `Audio-Locked 对齐完成！已生成 ${res.shots.length} 个 2–5s 原子镜头，音画误差 ${res.alignment.sync_delta_ms}ms（记账 ${formatCny(cost)}）`,
        "ok"
      );
    } catch (err) {
      if (err instanceof ApiClientError) {
        setErrorBanner({ code: err.code, message: err.message });
        onNotify(`音频锁定被门禁拦截 [${err.code}]：${err.message}`, "error");
      } else {
        onNotify(err instanceof Error ? err.message : "配音对齐失败", "error");
      }
    } finally {
      setBusy(false);
    }
  };

  const syncOk = alignment ? Math.abs(alignment.sync_delta_ms) <= 150 : false;

  return (
    <div className="@container w-full max-w-5xl min-w-0 space-y-5">
      {errorBanner && (
        <div
          role="alert"
          className="flex items-start gap-2.5 rounded-xl border border-[rgba(248,113,113,0.45)] bg-[var(--danger-surface)] px-4 py-3 text-[12.5px] text-[#fecaca]"
        >
          <ShieldAlert className="mt-0.5 h-4 w-4 shrink-0 text-[var(--danger)]" />
          <div>
            <span className="font-semibold text-[var(--danger)]">[{errorBanner.code}] </span>
            <span>{errorBanner.message}</span>
          </div>
        </div>
      )}

      {/* Audio-Locked 配音与强制对齐发起台 */}
      <section className="rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-4 @lg:p-5 space-y-4">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div className="min-w-0 flex-1">
            <div className="flex flex-wrap items-center gap-2">
              <Volume2 className="h-4 w-4 shrink-0 text-[var(--accent)]" />
              <h2 className="text-[15px] font-semibold text-[var(--text-primary)]">
                Audio-Locked 音轨优先强制对齐管线
              </h2>
              <span className="rounded border border-[var(--border-strong)] bg-[#0b0c0e] px-2 py-0.5 text-[11px] text-[var(--text-muted)]">
                {activePlan ? `基于激活脚本 v${activePlan.version_no}` : "待生成脚本"}
              </span>
            </div>
            <p className="mt-1 text-[12.5px] text-[var(--text-muted)]">
              先产出或导入真实人声配音 + BGM，执行毫秒级字词强制对齐后反推 2–5 秒原子镜头（声画同步误差强制 ≤ 150ms；含《广告法》ERROR 违禁词自动拦截）。
            </p>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <button
              type="button"
              onClick={onOpenFileDrawer}
              className="inline-flex items-center gap-1.5 rounded-lg border border-[var(--border-strong)] bg-[#0c0d11] px-3 py-1.5 text-[12px] text-[var(--text-secondary)] hover:border-[var(--accent-border)] hover:text-[var(--text-primary)]"
            >
              <FolderOpen className="h-3.5 w-3.5 text-[var(--accent)]" />
              导入真人音频
            </button>
            {alignment && (
              <button
                type="button"
                onClick={onJumpToShots}
                className="inline-flex items-center gap-1.5 rounded-lg border border-[var(--accent-border)] bg-[var(--accent-surface)] px-3 py-1.5 text-[12px] font-medium text-[var(--accent-bright)]"
              >
                进入原子分镜表编辑
                <ArrowRight className="h-3.5 w-3.5" />
              </button>
            )}
          </div>
        </div>

        {/* 双模音轨来源切换 */}
        <div className="flex flex-wrap gap-2">
          <button
            type="button"
            onClick={() => setSourceMode("ai_tts")}
            className={`inline-flex items-center gap-1.5 rounded-full px-3.5 py-1.5 text-[12px] font-medium ${
              sourceMode === "ai_tts"
                ? "pill-mercury"
                : "border border-[var(--border-subtle)] bg-[#0b0c0e] text-[var(--text-secondary)]"
            }`}
          >
            <Sparkles className="h-3.5 w-3.5" />
            AI 商业配音合成（TTS）
          </button>
          <button
            type="button"
            onClick={() => setSourceMode("uploaded_voice")}
            className={`inline-flex items-center gap-1.5 rounded-full px-3.5 py-1.5 text-[12px] font-medium ${
              sourceMode === "uploaded_voice"
                ? "pill-mercury"
                : "border border-[var(--border-subtle)] bg-[#0b0c0e] text-[var(--text-secondary)]"
            }`}
          >
            <Mic className="h-3.5 w-3.5" />
            选用真人实拍音频（{audioFiles.length} 可用）
          </button>
        </div>

        {sourceMode === "ai_tts" ? (
          <div className="grid grid-cols-1 gap-3 @xl:grid-cols-12">
            <div className="@xl:col-span-6">
              <label className="mb-1.5 block text-[12px] font-medium text-[var(--text-secondary)]">
                商业配音声线（CosyVoice2 / 云端 TTS 路由）
              </label>
              <select
                value={voiceId}
                onChange={(e) => setVoiceId(e.target.value)}
                className="w-full px-3 py-2 text-[13px]"
              >
                {VOICE_PRESETS.map((v) => (
                  <option key={v.id} value={v.id}>
                    {v.label}
                  </option>
                ))}
              </select>
            </div>
            <div className="@xl:col-span-3">
              <label className="mb-1.5 flex items-center justify-between text-[12px] font-medium text-[var(--text-secondary)]">
                <span>播音语速</span>
                <span className="tabular text-[var(--accent-bright)]">{speed.toFixed(2)}x</span>
              </label>
              <input
                type="range"
                min={0.75}
                max={1.35}
                step={0.05}
                value={speed}
                onChange={(e) => setSpeed(Number(e.target.value))}
                className="mt-2 w-full accent-[var(--accent)]"
              />
            </div>
            <div className="@xl:col-span-3">
              <label className="mb-1.5 block text-[12px] font-medium text-[var(--text-secondary)]">
                选配商业 BGM
              </label>
              <button
                type="button"
                onClick={() => setIncludeBgm((v) => !v)}
                className={`flex w-full items-center justify-center gap-1.5 rounded-lg border px-3 py-2 text-[12.5px] font-medium ${
                  includeBgm
                    ? "border-[var(--accent-border)] bg-[var(--accent-surface)] text-[var(--accent-bright)]"
                    : "border-[var(--border-subtle)] bg-[#0b0c0e] text-[var(--text-muted)]"
                }`}
              >
                <Music className="h-3.5 w-3.5" />
                {includeBgm ? "同步生成配乐 BGM" : "暂不生成 BGM"}
              </button>
            </div>
          </div>
        ) : (
          <div className="grid grid-cols-1 gap-3 @xl:grid-cols-12">
            <div className="@xl:col-span-8">
              <label className="mb-1.5 block text-[12px] font-medium text-[var(--text-secondary)]">
                选择已入库真人配音文件（WAV / MP3 / M4A）
              </label>
              <select
                value={uploadedMediaId}
                onChange={(e) => setUploadedMediaId(e.target.value)}
                className="w-full px-3 py-2 text-[13px]"
              >
                {audioFiles.length === 0 ? (
                  <option value="">暂未导入音频文件，请点击右上角「导入真人音频」</option>
                ) : (
                  audioFiles.map((a) => (
                    <option key={a.id} value={a.id}>
                      {a.original_name} ({formatDurationMs(a.duration_ms)})
                    </option>
                  ))
                )}
              </select>
            </div>
            <div className="@xl:col-span-4">
              <label className="mb-1.5 block text-[12px] font-medium text-[var(--text-secondary)]">
                选配 BGM 轨道
              </label>
              <button
                type="button"
                onClick={() => setIncludeBgm((v) => !v)}
                className={`flex w-full items-center justify-center gap-1.5 rounded-lg border px-3 py-2 text-[12.5px] font-medium ${
                  includeBgm
                    ? "border-[var(--accent-border)] bg-[var(--accent-surface)] text-[var(--accent-bright)]"
                    : "border-[var(--border-subtle)] bg-[#0b0c0e] text-[var(--text-muted)]"
                }`}
              >
                <Music className="h-3.5 w-3.5" />
                {includeBgm ? "同步生成配乐 BGM" : "仅保留真人人声"}
              </button>
            </div>
          </div>
        )}

        <div className="flex flex-col gap-2.5 @lg:flex-row @lg:items-center">
          <input
            value={bgmMood}
            onChange={(e) => setBgmMood(e.target.value)}
            placeholder="BGM 配乐风格提示（如：暗黑影棚高定电子律动 / 温暖钢琴弦乐）"
            className="min-w-0 flex-1 px-3.5 py-2 text-[13px]"
          />
          <button
            type="button"
            disabled={busy || !activePlan}
            onClick={() => void handleRunAudioLock()}
            className="btn-mercury inline-flex shrink-0 items-center justify-center gap-2 whitespace-nowrap rounded-xl px-5 py-2.5 text-[13px] font-semibold disabled:opacity-50"
          >
            {busy ? <Loader2 className="h-4 w-4 animate-spin" /> : <Waves className="h-4 w-4" />}
            {busy ? "合成与强制对齐中..." : "合成配音并执行毫秒强制对齐"}
          </button>
        </div>
      </section>

      {/* 已锁定主音轨试听 + 毫秒级对齐面板 */}
      {alignment ? (
        <div className="space-y-4">
          <div className="grid grid-cols-1 gap-3 @md:grid-cols-2 @3xl:grid-cols-4">
            <div className="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-4">
              <div className="text-[12px] text-[var(--text-muted)]">主配音真实时长</div>
              <div className="tabular mt-1 text-[20px] font-semibold text-[var(--text-primary)]">
                {(alignment.audio_duration_ms / 1000).toFixed(2)}s
              </div>
              <div className="tabular mt-0.5 text-[11.5px] text-[var(--text-muted)]">
                {alignment.audio_duration_ms} ms · {alignment.voice_id}
              </div>
            </div>

            <div className="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-4">
              <div className="text-[12px] text-[var(--text-muted)]">原子分镜总时长</div>
              <div className="tabular mt-1 text-[20px] font-semibold text-[var(--text-primary)]">
                {(alignment.shots_total_duration_ms / 1000).toFixed(2)}s
              </div>
              <div className="tabular mt-0.5 text-[11.5px] text-[var(--text-muted)]">
                {alignment.shots_total_duration_ms} ms（共 {alignment.words.length} 字词锚点）
              </div>
            </div>

            <div className="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-4">
              <div className="text-[12px] text-[var(--text-muted)]">音画同步误差（红线 ≤ 150ms）</div>
              <div className="mt-1 flex items-center gap-2">
                <span className={`tabular text-[20px] font-semibold ${syncOk ? "text-[var(--ok)]" : "text-[var(--danger)]"}`}>
                  {alignment.sync_delta_ms >= 0 ? `+${alignment.sync_delta_ms}` : alignment.sync_delta_ms}ms
                </span>
                {syncOk && <CheckCircle2 className="h-4 w-4 text-[var(--ok)]" />}
              </div>
              <div className="mt-0.5 text-[11.5px] text-[var(--text-muted)]">
                {syncOk ? "Audio-Locked 精确锁死" : "请进入分镜表点击一键对齐"}
              </div>
            </div>

            <div className="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-4">
              <div className="text-[12px] text-[var(--text-muted)]">声学集成响度</div>
              <div className="tabular mt-1 text-[20px] font-semibold text-[var(--text-primary)]">
                {alignment.integrated_lufs !== null ? `${alignment.integrated_lufs} LUFS` : "已检测"}
              </div>
              <div className="tabular mt-0.5 text-[11.5px] text-[var(--text-muted)]">
                语音活跃占比 {alignment.speech_ratio_pct}%
              </div>
            </div>
          </div>

          {/* Range 206 原生音轨试听器 */}
          <section className="rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-4 space-y-3">
            <div className="grid grid-cols-1 gap-3 @xl:grid-cols-2">
              <div className="rounded-xl border border-[var(--border-subtle)] bg-[#0b0c10] p-3.5">
                <div className="mb-2 flex items-center justify-between text-[12px]">
                  <span className="font-semibold text-[var(--text-primary)]">A1 · 主配音音轨（60fps 翡翠绿时间轴）</span>
                  <span className="truncate text-[var(--text-muted)]">{alignment.audio_master_name}</span>
                </div>
                <EmeraldAudioTrackPlayer
                  src={mediaAbsoluteUrl(alignment.audio_stream_url) ?? undefined}
                  durationMsFallback={alignment.audio_duration_ms}
                />
              </div>

              <div className="rounded-xl border border-[var(--border-subtle)] bg-[#0b0c10] p-3.5">
                <div className="mb-2 flex items-center justify-between text-[12px]">
                  <span className="font-semibold text-[var(--text-primary)]">A3 · 伴奏 BGM 音轨</span>
                  <span className="truncate text-[var(--text-muted)]">
                    {alignment.bgm ? alignment.bgm.original_name : "未挂载 BGM"}
                  </span>
                </div>
                {alignment.bgm ? (
                  <EmeraldAudioTrackPlayer
                    src={mediaAbsoluteUrl(alignment.bgm.stream_url) ?? undefined}
                    durationMsFallback={alignment.bgm.duration_ms || alignment.audio_duration_ms}
                  />
                ) : (
                  <div className="flex h-9 items-center text-[12px] text-[var(--text-muted)]">
                    可在上方勾选「同步生成配乐 BGM」后重新对齐
                  </div>
                )}
              </div>
            </div>

            {/* 毫秒级分句与字词时间戳预览 */}
            <div>
              <div className="mb-2 text-[12px] font-semibold text-[var(--text-secondary)]">
                毫秒级强制对齐字词时间码（前 {Math.min(alignment.words.length, 48)} / {alignment.words.length} 词）
              </div>
              <div className="flex flex-wrap gap-1.5 rounded-xl border border-[var(--border-subtle)] bg-[#090a0d] p-3">
                {alignment.words.slice(0, 48).map((w) => (
                  <span
                    key={w.index}
                    className="inline-flex items-center gap-1 rounded-md border border-[var(--border-subtle)] bg-white/[0.03] px-2 py-0.5 text-[11.5px]"
                  >
                    <span className="text-[var(--text-primary)]">{w.word}</span>
                    <span className="tabular font-mono text-[10px] text-[var(--accent)]">
                      {(w.start_ms / 1000).toFixed(2)}s
                    </span>
                  </span>
                ))}
                {alignment.words.length > 48 && (
                  <span className="self-center px-2 text-[11px] text-[var(--text-muted)]">
                    ... 其余 {alignment.words.length - 48} 个字词锚点已落库
                  </span>
                )}
              </div>
            </div>
          </section>
        </div>
      ) : (
        <div className="rounded-2xl border border-dashed border-[var(--border-strong)] bg-[#0c0d11] px-6 py-10 text-center">
          <Volume2 className="mx-auto h-7 w-7 text-[var(--accent)] opacity-80" />
          <div className="mt-2.5 text-[14px] font-medium text-[var(--text-primary)]">尚未锁定主配音音轨</div>
          <p className="mx-auto mt-1 max-w-md text-[12.5px] text-[var(--text-muted)]">
            点击上方「合成配音并执行毫秒强制对齐」，系统将先产出真实主音轨并精确反推 2–5 秒原子分镜清单。
          </p>
        </div>
      )}
    </div>
  );
}
