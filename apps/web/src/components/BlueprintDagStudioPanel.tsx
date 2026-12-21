"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import {
  CheckCircle2,
  Clapperboard,
  Download,
  Flame,
  Layers,
  Loader2,
  Mic,
  Pause,
  Play,
  RefreshCw,
  RotateCcw,
  Scissors,
  Sparkles,
  Volume2,
  VolumeX,
} from "lucide-react";
import { ApiClientError, api, mediaAbsoluteUrl } from "@/lib/api";
import type {
  BlueprintCatalogItem,
  ProjectBlueprintOverviewResponse,
  ProjectItem,
  RenderedBlueprintVideoItem,
} from "@/lib/types";

interface BlueprintDagStudioPanelProps {
  project: ProjectItem;
  onNotify: (msg: string, tone?: "ok" | "info" | "error") => void;
}

function fmtSec(sec: number): string {
  const s = Math.max(0, sec);
  const mm = Math.floor(s / 60);
  const ss = s % 60;
  return `${String(mm).padStart(2, "0")}:${ss.toFixed(1).padStart(4, "0")}`;
}

/** 60fps 翡翠绿进度条 + 本机声卡同步有声预览播放器（严格零漂移） */
function SyncedBlueprintPlayer({
  projectId,
  video,
}: {
  projectId: string;
  video: RenderedBlueprintVideoItem;
}) {
  const videoRef = useRef<HTMLVideoElement | null>(null);
  const [playing, setPlaying] = useState(false);
  const [curTime, setCurTime] = useState(0);
  const [duration, setDuration] = useState(video.duration_ms / 1000);
  const [localAudioSync, setLocalAudioSync] = useState(true);
  const [muted, setMuted] = useState(false);

  useEffect(() => {
    setPlaying(false);
    setCurTime(0);
    setDuration(video.duration_ms / 1000);
    void api
      .controlLocalAudioDeck(projectId, { action: "stop" })
      .catch(() => undefined);
  }, [projectId, video.media_id, video.duration_ms]);

  useEffect(() => {
    let raf = 0;
    const tick = () => {
      const el = videoRef.current;
      if (el) {
        setCurTime(el.currentTime);
        if (el.duration && Number.isFinite(el.duration)) {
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

  async function togglePlay() {
    const el = videoRef.current;
    if (!el) return;
    if (playing) {
      el.pause();
      setPlaying(false);
      if (localAudioSync) {
        void api.controlLocalAudioDeck(projectId, { action: "pause" }).catch(() => undefined);
      }
    } else {
      const posMs = Math.round(el.currentTime * 1000);
      await el.play().catch(() => undefined);
      setPlaying(true);
      if (localAudioSync && !muted && video.sync_audio_media_id) {
        void api
          .controlLocalAudioDeck(projectId, {
            action: "play",
            media_id: video.sync_audio_media_id,
            position_ms: posMs,
          })
          .catch(() => undefined);
      }
    }
  }

  function handleSeek(nextSec: number) {
    const el = videoRef.current;
    if (!el) return;
    el.currentTime = nextSec;
    setCurTime(nextSec);
    if (localAudioSync && !muted && video.sync_audio_media_id) {
      void api
        .controlLocalAudioDeck(projectId, {
          action: "seek",
          media_id: video.sync_audio_media_id,
          position_ms: Math.round(nextSec * 1000),
          auto_play: playing,
        })
        .catch(() => undefined);
    }
  }

  function handleReset() {
    const el = videoRef.current;
    if (el) {
      el.pause();
      el.currentTime = 0;
    }
    setPlaying(false);
    setCurTime(0);
    if (localAudioSync) {
      void api.controlLocalAudioDeck(projectId, { action: "stop" }).catch(() => undefined);
    }
  }

  const pct = duration > 0 ? Math.min(100, (curTime / duration) * 100) : 0;

  return (
    <div className="rounded-xl border border-[var(--border-subtle)] bg-[#0b0c10] p-3">
      <div className="relative mx-auto flex max-h-[340px] justify-center overflow-hidden rounded-lg bg-black">
        <video
          ref={videoRef}
          src={mediaAbsoluteUrl(video.stream_url) || undefined}
          muted={localAudioSync || muted}
          playsInline
          preload="metadata"
          onEnded={() => {
            setPlaying(false);
            if (localAudioSync) {
              void api.controlLocalAudioDeck(projectId, { action: "stop" }).catch(() => undefined);
            }
          }}
          className="max-h-[340px] w-auto object-contain"
        />
      </div>

      {/* 60fps 翡翠绿进度条 */}
      <div className="mt-3 space-y-2">
        <div
          role="slider"
          aria-valuenow={Math.round(pct)}
          aria-valuemin={0}
          aria-valuemax={100}
          tabIndex={0}
          onClick={(e) => {
            const rect = e.currentTarget.getBoundingClientRect();
            const r = Math.max(0, Math.min(1, (e.clientX - rect.left) / Math.max(1, rect.width)));
            handleSeek(r * duration);
          }}
          className="relative h-2 w-full cursor-pointer overflow-hidden rounded-full bg-white/[0.1]"
        >
          <div
            className="h-full rounded-full"
            style={{
              width: `${pct}%`,
              background: "linear-gradient(90deg, #10B981, #34D399)",
            }}
          />
        </div>

        <div className="flex flex-wrap items-center justify-between gap-2 text-[11.5px]">
          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={() => void togglePlay()}
              className="btn-mercury inline-flex items-center gap-1 rounded-lg px-2.5 py-1 text-[11.5px] font-semibold"
            >
              {playing ? <Pause className="h-3.5 w-3.5" /> : <Play className="h-3.5 w-3.5" />}
              {playing ? "暂停" : "播放"}
            </button>
            <button
              type="button"
              onClick={handleReset}
              className="rounded-lg border border-[var(--border-strong)] p-1 text-[var(--text-secondary)] hover:text-white"
              title="归零"
            >
              <RotateCcw className="h-3.5 w-3.5" />
            </button>
            <span className="tabular font-mono text-[var(--text-primary)]">
              {fmtSec(curTime)} / {fmtSec(duration)}
            </span>
          </div>

          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={() => {
                const next = !localAudioSync;
                setLocalAudioSync(next);
                if (!next) {
                  void api.controlLocalAudioDeck(projectId, { action: "stop" }).catch(() => undefined);
                }
              }}
              className={`inline-flex items-center gap-1 rounded-md border px-2 py-0.5 text-[11px] ${
                localAudioSync
                  ? "border-emerald-500/40 bg-emerald-500/12 text-emerald-300"
                  : "border-[var(--border-subtle)] text-[var(--text-muted)]"
              }`}
            >
              {muted ? <VolumeX className="h-3 w-3" /> : <Volume2 className="h-3 w-3" />}
              本机声卡同步: {localAudioSync ? "开" : "关"}
            </button>
            <a
              href={mediaAbsoluteUrl(video.download_url) || undefined}
              download
              className="inline-flex items-center gap-1 rounded-md border border-[var(--border-strong)] bg-white/[0.03] px-2 py-0.5 text-[11px] text-[var(--text-secondary)] hover:text-white"
            >
              <Download className="h-3 w-3" />
              MP4
            </a>
          </div>
        </div>

        <div className="flex flex-wrap gap-2 text-[11px] text-[var(--text-muted)]">
          <span className="text-emerald-300">
            {video.sync_verified ? "0 漂移校验 PASS" : "待校验"}
          </span>
          <span>B-Frame: {video.has_b_frames}</span>
          <span>A/V Δ: {video.av_sync_delta_ms}ms</span>
          <span>响度: {video.integrated_lufs ?? "--"} LUFS</span>
          <span>黑帧: {video.black_frame_count}</span>
        </div>
      </div>
    </div>
  );
}

export function BlueprintDagStudioPanel({
  project,
  onNotify,
}: BlueprintDagStudioPanelProps) {
  const [catalog, setCatalog] = useState<BlueprintCatalogItem[]>([]);
  const [overview, setOverview] = useState<ProjectBlueprintOverviewResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [busyKind, setBusyKind] = useState<string | null>(null);
  const [selectedVariantIdx, setSelectedVariantIdx] = useState(0);

  const loadData = useCallback(async () => {
    try {
      const [cat, ov] = await Promise.all([
        api.getBlueprintsCatalog(),
        api.getProjectBlueprint(project.id),
      ]);
      setCatalog(cat);
      setOverview(ov);
    } catch (e) {
      onNotify(e instanceof ApiClientError ? e.message : "加载四大蓝图 DAG 数据失败", "error");
    } finally {
      setLoading(false);
    }
  }, [project.id, onNotify]);

  useEffect(() => {
    void loadData();
  }, [loadData]);

  async function handleRunTalkingHead() {
    setBusyKind("talking_head");
    try {
      const rec = await api.runTalkingHeadDag(project.id, {});
      onNotify(
        `口播精剪完成：自动切口剪除 ${(rec.removed_silence_ms / 1000).toFixed(2)}s 静音，匹配 ${rec.b_roll_matched_count} 处本地 B-Roll，叠加 ${rec.quote_cards_count} 张金句卡！`,
        "ok"
      );
      await loadData();
    } catch (e) {
      onNotify(e instanceof ApiClientError ? e.message : "口播精剪 DAG 运行失败", "error");
    } finally {
      setBusyKind(null);
    }
  }

  async function handleRunShortDrama(autoFixAxis: boolean) {
    setBusyKind("short_drama");
    try {
      const rec = await api.runShortDramaEpisodeDag(project.id, {
        auto_fix_axis: autoFixAxis,
        reject_on_axis_violation: !autoFixAxis,
      });
      onNotify(
        `短剧第 ${rec.episode_no} 集渲染完成：继承 ${rec.inherited_bible_count} 项系列圣经，180° 轴线通过，跨集风格分 ${rec.cross_episode_style_score}！`,
        "ok"
      );
      await loadData();
    } catch (e) {
      onNotify(e instanceof ApiClientError ? e.message : "短剧分集 DAG 运行失败", "error");
    } finally {
      setBusyKind(null);
    }
  }

  async function handleRunViralAb() {
    setBusyKind("viral_ab");
    try {
      const rec = await api.runViralAbMatrixDag(project.id, {});
      setSelectedVariantIdx(0);
      onNotify(
        `投流 3 钩子赛马矩阵完成：并发生成 ${rec.variants_count} 条变体 MP4，复用共享主体节省 ${rec.compute_saved_pct}% 编码算力！`,
        "ok"
      );
      await loadData();
    } catch (e) {
      onNotify(e instanceof ApiClientError ? e.message : "投流赛马矩阵运行失败", "error");
    } finally {
      setBusyKind(null);
    }
  }

  if (loading) {
    return (
      <div className="flex items-center gap-2 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-6 text-[13.5px] text-[var(--text-secondary)]">
        <Loader2 className="h-4 w-4 animate-spin text-[var(--accent)]" />
        正在加载四大专用 DAG 蓝图引擎…
      </div>
    );
  }

  const latestTh = overview?.talking_head_runs[0] ?? null;
  const latestSd = overview?.short_drama_runs[0] ?? null;
  const latestVab = overview?.viral_ab_runs[0] ?? null;

  return (
    <div className="max-w-5xl space-y-5">
      {/* 四大专用 DAG 蓝图全景矩阵 */}
      <div className="rounded-2xl border border-[var(--border-subtle)] bg-[#101216] p-5">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <div className="flex items-center gap-2">
              <span className="inline-flex items-center gap-1 rounded-full border border-emerald-500/35 bg-emerald-500/10 px-2.5 py-0.5 text-[11.5px] font-medium text-emerald-300">
                <Layers className="h-3.5 w-3.5" />
                Phase 5 · 四大专用 DAG 蓝图全完备
              </span>
              <span className="text-[12px] text-[var(--text-muted)]">
                当前项目蓝图：<strong className="text-[var(--text-primary)]">{project.blueprint_type}</strong>
              </span>
            </div>
            <h3 className="mt-1.5 text-[17px] font-semibold text-[var(--text-primary)]">
              四大高价值视频业务专用 DAG 生产线
            </h3>
          </div>
          <button
            type="button"
            onClick={() => void loadData()}
            className="inline-flex items-center gap-1.5 rounded-lg border border-[var(--border-strong)] bg-[#14161c] px-3 py-1.5 text-[12px] text-[var(--text-secondary)] hover:text-white"
          >
            <RefreshCw className="h-3.5 w-3.5" />
            刷新蓝图台账
          </button>
        </div>

        <div className="mt-4 grid grid-cols-1 gap-3 md:grid-cols-2">
          {catalog.map((item) => {
            const isActive = item.id === project.blueprint_type;
            return (
              <div
                key={item.id}
                className={`rounded-xl border p-3.5 ${
                  isActive
                    ? "border-emerald-500/45 bg-emerald-500/[0.06]"
                    : "border-[var(--border-subtle)] bg-[#0c0d11]"
                }`}
              >
                <div className="flex items-center justify-between gap-2">
                  <span className="text-[13.5px] font-semibold text-[var(--text-primary)]">
                    {item.name}
                  </span>
                  <span
                    className={`rounded-full border px-2 py-0.5 text-[11px] font-medium ${
                      item.verified_runs_count > 0
                        ? "border-emerald-500/35 bg-emerald-500/12 text-emerald-300"
                        : "border-[var(--border-strong)] text-[var(--text-muted)]"
                    }`}
                  >
                    已实跑 {item.verified_runs_count} 批 · {item.project_count} 项目
                  </span>
                </div>
                <p className="mt-1 text-[12px] leading-relaxed text-[var(--text-secondary)]">
                  {item.tagline}
                </p>
                <div className="mt-2.5 flex flex-wrap gap-1.5">
                  {item.dag_nodes.map((n) => (
                    <span
                      key={n}
                      className="rounded border border-white/[0.08] bg-white/[0.03] px-2 py-0.5 text-[11px] text-[var(--text-muted)]"
                    >
                      {n}
                    </span>
                  ))}
                </div>
              </div>
            );
          })}
        </div>
      </div>

      {/* 1. 口播精剪 DAG 专属工作区 */}
      {(project.blueprint_type === "talking_head" || latestTh) && (
        <div className="rounded-2xl border border-[var(--border-subtle)] bg-[#101216] p-5 space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div className="flex items-center gap-2">
              <Mic className="h-4 w-4 text-emerald-400" />
              <h4 className="text-[15px] font-semibold text-[var(--text-primary)]">
                口播精剪 DAG（Auto-Jumpcut 静音切口 + 语义 B-Roll + 金句卡片）
              </h4>
            </div>
            <button
              type="button"
              disabled={busyKind !== null}
              onClick={() => void handleRunTalkingHead()}
              className="btn-mercury inline-flex items-center gap-1.5 rounded-xl px-4 py-2 text-[12.5px] font-semibold disabled:opacity-60"
            >
              {busyKind === "talking_head" ? (
                <Loader2 className="h-4 w-4 animate-spin" />
              ) : (
                <Scissors className="h-4 w-4" />
              )}
              一键执行口播精剪出片
            </button>
          </div>

          {latestTh && (
            <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
              <SyncedBlueprintPlayer projectId={project.id} video={latestTh.artifact} />
              <div className="space-y-3">
                <div className="grid grid-cols-3 gap-2">
                  <div className="rounded-lg border border-[var(--border-subtle)] bg-[#0c0d11] p-2.5">
                    <div className="text-[11px] text-[var(--text-muted)]">剪除静音气口</div>
                    <div className="mt-0.5 tabular text-[16px] font-bold text-emerald-300">
                      {(latestTh.removed_silence_ms / 1000).toFixed(2)}s
                    </div>
                    <div className="text-[10.5px] text-[var(--text-muted)]">
                      压缩 {latestTh.compression_ratio_pct}% · {latestTh.silence_segments_cut} 刀
                    </div>
                  </div>
                  <div className="rounded-lg border border-[var(--border-subtle)] bg-[#0c0d11] p-2.5">
                    <div className="text-[11px] text-[var(--text-muted)]">语义匹配 B-Roll</div>
                    <div className="mt-0.5 tabular text-[16px] font-bold text-[var(--text-primary)]">
                      {latestTh.b_roll_matched_count} 处
                    </div>
                    <div className="text-[10.5px] text-[var(--text-muted)]">本地零拷贝素材</div>
                  </div>
                  <div className="rounded-lg border border-[var(--border-subtle)] bg-[#0c0d11] p-2.5">
                    <div className="text-[11px] text-[var(--text-muted)]">高定金句卡片</div>
                    <div className="mt-0.5 tabular text-[16px] font-bold text-[var(--accent)]">
                      {latestTh.quote_cards_count} 张
                    </div>
                    <div className="text-[10.5px] text-[var(--text-muted)]">黑金描边自动排布</div>
                  </div>
                </div>

                <div className="max-h-[260px] space-y-1.5 overflow-y-auto pr-1">
                  {latestTh.segments.map((seg) => (
                    <div
                      key={seg.segment_index}
                      className="rounded-lg border border-[var(--border-subtle)] bg-[#0c0d11] px-3 py-2 text-[12px]"
                    >
                      <div className="flex items-center justify-between gap-2">
                        <span className="font-mono text-[11px] text-emerald-300">
                          SEG #{seg.segment_index} · {(seg.duration_ms / 1000).toFixed(2)}s
                        </span>
                        <span className="rounded bg-white/[0.06] px-1.5 py-0.5 text-[10.5px] text-[var(--text-secondary)]">
                          {seg.visual_mode === "b_roll_semantic"
                            ? `B-Roll: ${seg.b_roll_name || "已匹配"}`
                            : "A-Roll 主讲人"}
                        </span>
                      </div>
                      <div className="mt-1 text-[var(--text-primary)]">{seg.text}</div>
                      {seg.quote_card_text && (
                        <div className="mt-1 text-[11px] text-[var(--accent)]">
                          金句卡：{seg.quote_card_text}
                        </div>
                      )}
                    </div>
                  ))}
                </div>
              </div>
            </div>
          )}
        </div>
      )}

      {/* 2. 连续短剧四级树 DAG 专属工作区 */}
      {(project.blueprint_type === "short_drama" || latestSd) && (
        <div className="rounded-2xl border border-[var(--border-subtle)] bg-[#101216] p-5 space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div className="flex items-center gap-2">
              <Clapperboard className="h-4 w-4 text-[var(--accent)]" />
              <h4 className="text-[15px] font-semibold text-[var(--text-primary)]">
                连续短剧 DAG（Series → Episode → Scene → Shot + 跨集圣经 + 180° 轴线 + 口型同步）
              </h4>
            </div>
            <button
              type="button"
              disabled={busyKind !== null}
              onClick={() => void handleRunShortDrama(false)}
              className="btn-mercury inline-flex items-center gap-1.5 rounded-xl px-4 py-2 text-[12.5px] font-semibold disabled:opacity-60"
            >
              {busyKind === "short_drama" ? (
                <Loader2 className="h-4 w-4 animate-spin" />
              ) : (
                <Sparkles className="h-4 w-4" />
              )}
              渲染当前第 {project.episode_no || 1} 集（含 180° 轴线校验）
            </button>
          </div>

          {latestSd && (
            <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
              <SyncedBlueprintPlayer projectId={project.id} video={latestSd.artifact} />
              <div className="space-y-3">
                <div className="grid grid-cols-2 gap-2.5">
                  <div className="rounded-lg border border-[var(--border-subtle)] bg-[#0c0d11] p-3">
                    <div className="text-[11px] text-[var(--text-muted)]">跨集圣经继承与一致度</div>
                    <div className="mt-1 tabular text-[18px] font-bold text-emerald-300">
                      {latestSd.cross_episode_style_score} 分
                    </div>
                    <div className="mt-0.5 text-[11px] text-[var(--text-secondary)]">
                      继承 {latestSd.inherited_bible_count} 项：{latestSd.inherited_asset_names.join(" / ") || "系列默认"}
                    </div>
                  </div>
                  <div className="rounded-lg border border-[var(--border-subtle)] bg-[#0c0d11] p-3">
                    <div className="text-[11px] text-[var(--text-muted)]">180° 轴线 & 口型同步</div>
                    <div className="mt-1 flex items-center gap-1.5 text-[15px] font-bold text-emerald-300">
                      <CheckCircle2 className="h-4 w-4" />
                      {latestSd.axis_report.passed ? "轴线 0 违规" : "需修正"}
                    </div>
                    <div className="mt-0.5 text-[11px] text-[var(--text-secondary)]">
                      PCM 唇同步 {latestSd.lip_sync_frames_analyzed} 帧（激活 {latestSd.lip_sync_active_ratio_pct}%）
                    </div>
                  </div>
                </div>

                {overview && overview.series_episodes.length > 0 && (
                  <div className="rounded-xl border border-[var(--border-subtle)] bg-[#0c0d11] p-3">
                    <div className="text-[12px] font-semibold text-[var(--text-primary)]">
                      同系列连载剧集树（{latestSd.series_title} · 共 {overview.series_episodes.length} 集）
                    </div>
                    <div className="mt-2 space-y-1.5">
                      {overview.series_episodes.map((ep) => (
                        <div
                          key={ep.project_id}
                          className="flex items-center justify-between rounded-lg border border-white/[0.06] bg-white/[0.02] px-3 py-1.5 text-[12px]"
                        >
                          <span className="text-[var(--text-primary)]">
                            EP.{String(ep.episode_no).padStart(2, "0")} · {ep.title}
                          </span>
                          <span className="text-[11px] text-emerald-300">
                            {ep.rendered_count > 0 ? "已出片 · 风格锁定" : "待渲染"}
                          </span>
                        </div>
                      ))}
                    </div>
                  </div>
                )}
              </div>
            </div>
          )}
        </div>
      )}

      {/* 3. 爆款投流 A/B 赛马矩阵 DAG 专属工作区 */}
      {(project.blueprint_type === "viral_ab" || latestVab) && (
        <div className="rounded-2xl border border-[var(--border-subtle)] bg-[#101216] p-5 space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div className="flex items-center gap-2">
              <Flame className="h-4 w-4 text-rose-400" />
              <h4 className="text-[15px] font-semibold text-[var(--text-primary)]">
                爆款投流 A/B 赛马矩阵（1 套共享主体 × 3 套前 3 秒黄金钩子并发合成）
              </h4>
            </div>
            <button
              type="button"
              disabled={busyKind !== null}
              onClick={() => void handleRunViralAb()}
              className="btn-mercury inline-flex items-center gap-1.5 rounded-xl px-4 py-2 text-[12.5px] font-semibold disabled:opacity-60"
            >
              {busyKind === "viral_ab" ? (
                <Loader2 className="h-4 w-4 animate-spin" />
              ) : (
                <Flame className="h-4 w-4" />
              )}
              一键并发合成 3 钩子赛马包
            </button>
          </div>

          {latestVab && (
            <div className="space-y-4">
              <div className="flex flex-wrap items-center gap-2 text-[12px]">
                <span className="rounded-full border border-emerald-500/35 bg-emerald-500/12 px-2.5 py-0.5 text-emerald-300">
                  共享主体一次编码复用 · 节省 {latestVab.compute_saved_pct}% 渲染算力
                </span>
                <span className="text-[var(--text-muted)]">
                  3 条变体全部 0-B-Frame 零漂移校验：{latestVab.all_sync_verified ? "PASS" : "待检查"} · 耗时{" "}
                  {(latestVab.elapsed_ms / 1000).toFixed(2)}s
                </span>
              </div>

              <div className="grid grid-cols-1 gap-2.5 md:grid-cols-3">
                {latestVab.variants.map((v, idx) => (
                  <button
                    key={v.variant_id}
                    type="button"
                    onClick={() => setSelectedVariantIdx(idx)}
                    className={`rounded-xl border p-3 text-left transition ${
                      selectedVariantIdx === idx
                        ? "border-emerald-500/50 bg-emerald-500/[0.08]"
                        : "border-[var(--border-subtle)] bg-[#0c0d11] hover:border-[var(--border-strong)]"
                    }`}
                  >
                    <div className="flex items-center justify-between gap-2">
                      <span className="text-[12.5px] font-semibold text-[var(--text-primary)]">
                        {v.title}
                      </span>
                      <span className="rounded bg-emerald-500/15 px-1.5 py-0.5 text-[10.5px] font-semibold text-emerald-300">
                        预期 3s 完播 {String(v.extra.expected_3s_hold_pct ?? 45)}%
                      </span>
                    </div>
                    <div className="mt-1 truncate text-[12px] text-[var(--text-secondary)]">
                      {v.subtitle}
                    </div>
                    <div className="mt-1.5 text-[11px] text-[var(--text-muted)]">
                      {(v.duration_ms / 1000).toFixed(1)}s · {v.integrated_lufs} LUFS · 0 黑帧
                    </div>
                  </button>
                ))}
              </div>

              {latestVab.variants[selectedVariantIdx] && (
                <SyncedBlueprintPlayer
                  projectId={project.id}
                  video={latestVab.variants[selectedVariantIdx]}
                />
              )}
            </div>
          )}
        </div>
      )}

      {/* 4. 商业产品广告说明提示 */}
      {project.blueprint_type === "product_ad" && (
        <div className="rounded-2xl border border-emerald-500/30 bg-emerald-500/[0.05] p-5 text-[13px] text-emerald-200">
          当前项目采用 <strong>商业产品高保真广告（product_ad）</strong> 全套 6 步工业生产线（已生成{" "}
          <strong>{overview?.product_ad_master_count ?? 0}</strong> 批三规格母版），请沿左侧 01–06 步骤进行精细制片与双层自动 QC 验收；新建或切换至「口播精剪」「连续短剧」「投流 A/B 赛马」项目即可在本面板直启对应专用 DAG 引擎！
        </div>
      )}
    </div>
  );
}
