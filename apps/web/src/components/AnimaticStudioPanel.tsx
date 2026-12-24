"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  CheckCircle2,
  Download,
  ExternalLink,
  Eye,
  EyeOff,
  Film,
  Flame,
  Loader2,
  Lock,
  ShieldAlert,
  ShieldCheck,
  Sparkles,
  Unlock,
  Volume2,
} from "lucide-react";
import { API_BASE, ApiClientError, api, mediaAbsoluteUrl } from "@/lib/api";
import { STAGE_LABELS, STAGE_SEQUENCE, formatCny } from "@/lib/labels";
import type {
  AnimaticOverviewResponse,
  AnimaticRenderRecord,
  PlatformSafeZoneSpec,
  ProjectItem,
  ProjectStage,
} from "@/lib/types";

interface AnimaticStudioPanelProps {
  project: ProjectItem;
  mode: "gate" | "safezone";
  onToggleAnimatic: () => Promise<void>;
  onTransitionStage: (stage: ProjectStage) => Promise<void>;
  onRefreshProjectData: () => Promise<void>;
  onRefreshAll: () => Promise<void>;
  onNotify: (msg: string, tone?: "info" | "ok" | "error") => void;
}

const DEFAULT_SAFE_ZONES: Record<string, PlatformSafeZoneSpec> = {
  douyin: {
    platform: "douyin",
    label: "抖音 (Douyin)",
    top_blocked_end: 0.12,
    bottom_blocked_start: 0.78,
    left_blocked_end: 0.05,
    right_blocked_start: 0.83,
    subtitle_y_start: 0.66,
    subtitle_y_end: 0.76,
    notes: "顶部搜索栏 12%，底部文案进度条 22%，右侧点赞评论栏 17%",
  },
  wechat_channels: {
    platform: "wechat_channels",
    label: "微信视频号",
    top_blocked_end: 0.11,
    bottom_blocked_start: 0.8,
    left_blocked_end: 0.05,
    right_blocked_start: 0.84,
    subtitle_y_start: 0.68,
    subtitle_y_end: 0.78,
    notes: "顶部栏 11%，底部作者描述 20%，右侧互动栏 16%",
  },
  xiaohongshu: {
    platform: "xiaohongshu",
    label: "小红书 (竖屏)",
    top_blocked_end: 0.13,
    bottom_blocked_start: 0.77,
    left_blocked_end: 0.05,
    right_blocked_start: 0.85,
    subtitle_y_start: 0.65,
    subtitle_y_end: 0.75,
    notes: "顶部导航 13%，底部标题标签 23%，右侧互动图标 15%",
  },
  youtube: {
    platform: "youtube",
    label: "YouTube Shorts",
    top_blocked_end: 0.14,
    bottom_blocked_start: 0.79,
    left_blocked_end: 0.05,
    right_blocked_start: 0.82,
    subtitle_y_start: 0.66,
    subtitle_y_end: 0.76,
    notes: "顶部栏 14%，底部订阅与标题 21%，右侧互动栏 18%",
  },
};

export function AnimaticStudioPanel({
  project,
  mode,
  onToggleAnimatic,
  onTransitionStage,
  onRefreshProjectData,
  onRefreshAll,
  onNotify,
}: AnimaticStudioPanelProps) {
  const [overview, setOverview] = useState<AnimaticOverviewResponse | null>(null);
  const [selectedRenderId, setSelectedRenderId] = useState<string>("");
  const [regenKeyframes, setRegenKeyframes] = useState(false);

  const [showSafeZone, setShowSafeZone] = useState(true);
  const [safePlatform, setSafePlatform] = useState<string>(
    DEFAULT_SAFE_ZONES[project.target_platform] ? project.target_platform : "douyin"
  );
  const [currentTimeMs, setCurrentTimeMs] = useState<number>(0);

  const [submitting, setSubmitting] = useState(false);
  const [probingGate, setProbingGate] = useState(false);
  const [activeJobId, setActiveJobId] = useState<string | null>(null);
  const [liveProgress, setLiveProgress] = useState<number>(0);
  const [liveMessage, setLiveMessage] = useState<string>("");
  const [gateProbeResult, setGateProbeResult] = useState<{ ok: boolean; code?: string; message: string } | null>(null);
  const [audioLevels, setAudioLevels] = useState<number[]>([6, 10, 8, 12, 9, 11, 7, 10, 8, 6, 9, 7]);
  const [isPlaying, setIsPlaying] = useState(false);

  const videoRef = useRef<HTMLVideoElement | null>(null);
  const esRef = useRef<EventSource | null>(null);
  const audioCtxRef = useRef<AudioContext | null>(null);
  const analyserRef = useRef<AnalyserNode | null>(null);
  const rafRef = useRef<number | null>(null);

  const loadOverview = useCallback(
    async (preferId?: string) => {
      try {
        const data = await api.listAnimaticRenders(project.id);
        setOverview(data);
        if (preferId) {
          setSelectedRenderId(preferId);
        } else if (data.records.length > 0 && !data.records.some((r) => r.render_id === selectedRenderId)) {
          const latestOk = data.records.find((r) => r.status === "succeeded") || data.records[0];
          setSelectedRenderId(latestOk.render_id);
        }
      } catch (err) {
        onNotify(err instanceof Error ? err.message : "加载 Animatic 预演记录失败", "error");
      }
    },
    [project.id, selectedRenderId, onNotify]
  );

  useEffect(() => {
    setGateProbeResult(null);
    void loadOverview();
  }, [project.id]); // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => {
    return () => {
      if (esRef.current) {
        esRef.current.close();
        esRef.current = null;
      }
      if (rafRef.current !== null) {
        window.cancelAnimationFrame(rafRef.current);
        rafRef.current = null;
      }
      if (audioCtxRef.current) {
        void audioCtxRef.current.close().catch(() => undefined);
        audioCtxRef.current = null;
      }
    };
  }, []);

  const startAudioMeter = useCallback(() => {
    const videoEl = videoRef.current;
    if (!videoEl) return;
    setIsPlaying(true);
    try {
      if (!audioCtxRef.current) {
        const AudioCtx = window.AudioContext || (window as unknown as { webkitAudioContext: typeof AudioContext }).webkitAudioContext;
        const ctx = new AudioCtx();
        const src = ctx.createMediaElementSource(videoEl);
        const analyser = ctx.createAnalyser();
        analyser.fftSize = 64;
        src.connect(analyser);
        analyser.connect(ctx.destination);
        audioCtxRef.current = ctx;
        analyserRef.current = analyser;
      }
      if (audioCtxRef.current.state === "suspended") {
        void audioCtxRef.current.resume().catch(() => undefined);
      }
      const analyser = analyserRef.current;
      if (!analyser) return;
      const bins = new Uint8Array(analyser.frequencyBinCount);
      const tick = () => {
        if (!videoRef.current || videoRef.current.paused || videoRef.current.ended) {
          setIsPlaying(false);
          return;
        }
        analyser.getByteFrequencyData(bins);
        const bars: number[] = [];
        for (let i = 0; i < 12; i++) {
          const v = bins[i * 2] ?? 0;
          bars.push(Math.max(8, Math.min(100, Math.round((v / 255) * 100))));
        }
        setAudioLevels(bars);
        rafRef.current = window.requestAnimationFrame(tick);
      };
      if (rafRef.current !== null) window.cancelAnimationFrame(rafRef.current);
      rafRef.current = window.requestAnimationFrame(tick);
    } catch {
      // 若浏览器限制 Web Audio 接入，静默保持正常播放
    }
  }, []);

  const stopAudioMeter = useCallback(() => {
    setIsPlaying(false);
    if (rafRef.current !== null) {
      window.cancelAnimationFrame(rafRef.current);
      rafRef.current = null;
    }
    setAudioLevels([6, 10, 8, 12, 9, 11, 7, 10, 8, 6, 9, 7]);
  }, []);

  const watchRenderJob = useCallback(
    (jobId: string) => {
      if (esRef.current) {
        esRef.current.close();
        esRef.current = null;
      }
      setActiveJobId(jobId);
      setLiveProgress(5);
      setLiveMessage("Animatic 渲染任务已入队，正在连接实时 SSE 流...");

      let settled = false;
      const finish = async (ok: boolean, msg?: string) => {
        if (settled) return;
        settled = true;
        if (esRef.current) {
          esRef.current.close();
          esRef.current = null;
        }
        setActiveJobId(null);
        await loadOverview(jobId);
        await onRefreshProjectData();
        await onRefreshAll();
        if (ok) {
          setLiveProgress(100);
          onNotify("Animatic 动态预演片 MP4 渲染完成！零黑帧质检通过，可立即带安全区播放审片", "ok");
        } else {
          onNotify(msg || "Animatic 渲染失败", "error");
        }
      };

      const es = new EventSource(`${API_BASE}/api/v1/jobs/events?job_id=${encodeURIComponent(jobId)}`);
      esRef.current = es;

      const onFrame = (raw: string) => {
        try {
          const evt = JSON.parse(raw) as { status?: string; progress_pct?: number; message?: string };
          if (typeof evt.progress_pct === "number") setLiveProgress(evt.progress_pct);
          if (evt.message) setLiveMessage(evt.message);
          if (evt.status === "succeeded") void finish(true);
          else if (evt.status === "failed" || evt.status === "cancelled")
            void finish(false, evt.message || `任务状态：${evt.status}`);
        } catch {
          // 忽略心跳帧
        }
      };

      es.addEventListener("job.progress", (e) => onFrame((e as MessageEvent).data));
      es.addEventListener("job.started", (e) => onFrame((e as MessageEvent).data));
      es.addEventListener("job.succeeded", (e) => onFrame((e as MessageEvent).data));
      es.addEventListener("job.failed", (e) => onFrame((e as MessageEvent).data));
      es.addEventListener("job.cancelled", (e) => onFrame((e as MessageEvent).data));

      const poll = window.setInterval(async () => {
        if (settled) {
          window.clearInterval(poll);
          return;
        }
        try {
          const rec = await api.getAnimaticRender(project.id, jobId);
          setLiveProgress(rec.progress_pct);
          if (rec.status === "succeeded") {
            window.clearInterval(poll);
            void finish(true);
          } else if (rec.status === "failed" || rec.status === "cancelled") {
            window.clearInterval(poll);
            void finish(false, rec.error_message || "渲染失败");
          }
        } catch {
          // 静默重试
        }
      }, 1500);
    },
    [project.id, loadOverview, onRefreshProjectData, onRefreshAll, onNotify]
  );

  const handleStartRender = async () => {
    setSubmitting(true);
    setGateProbeResult(null);
    try {
      const queued = await api.submitAnimaticRender(project.id, {
        regenerate_keyframes: regenKeyframes,
        fps: 30,
      });
      onNotify(
        `已发起 Animatic 渲染（${queued.shot_count} 镜 · 新绘关键帧 ${queued.keyframes_to_generate} 张 · 预计 ${formatCny(queued.estimated_cost_cny)}）`,
        "info"
      );
      watchRenderJob(queued.job_id);
    } catch (err) {
      if (err instanceof ApiClientError) {
        setGateProbeResult({ ok: false, code: err.code, message: err.message });
        onNotify(`[${err.code}] ${err.message}`, "error");
      } else {
        onNotify(err instanceof Error ? err.message : "发起 Animatic 渲染失败", "error");
      }
    } finally {
      setSubmitting(false);
    }
  };

  const handleProbeVideoGate = async () => {
    setProbingGate(true);
    try {
      const res = await api.probeVideoGate(project.id);
      setGateProbeResult({ ok: true, message: `${res.message}（记账 ${formatCny(res.cost_cny)}）` });
      await onRefreshProjectData();
      onNotify("Animatic 已锁稿，付费视频工厂门禁放行成功！", "ok");
    } catch (err) {
      if (err instanceof ApiClientError) {
        setGateProbeResult({ ok: false, code: err.code, message: err.message });
        onNotify(`硬门禁拦截生效 [${err.code}]：${err.message}`, "info");
      } else {
        onNotify(err instanceof Error ? err.message : "门禁探测失败", "error");
      }
    } finally {
      setProbingGate(false);
    }
  };

  const activeRecord: AnimaticRenderRecord | null = useMemo(() => {
    if (!overview?.records.length) return null;
    return overview.records.find((r) => r.render_id === selectedRenderId) || overview.records[0];
  }, [overview, selectedRenderId]);

  const result = activeRecord?.result || null;
  const safeZones = overview?.safe_zones || DEFAULT_SAFE_ZONES;
  const currentSafeSpec = safeZones[safePlatform] || DEFAULT_SAFE_ZONES.douyin;

  const activeCue = useMemo(() => {
    if (!result?.subtitle_cues.length) return null;
    return (
      result.subtitle_cues.find((c) => currentTimeMs >= c.start_ms && currentTimeMs < c.end_ms) ||
      result.subtitle_cues[0]
    );
  }, [result, currentTimeMs]);

  const jumpToShot = (startMs: number) => {
    if (videoRef.current) {
      videoRef.current.currentTime = startMs / 1000;
      setCurrentTimeMs(startMs);
    }
  };

  // 若用户点的是「平台安全区规范」子目，置顶显示 4 平台归一化规范表 + 实时预览播放器
  return (
    <div className="@container w-full max-w-5xl min-w-0 space-y-5">
      {mode === "safezone" && (
        <section className="rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-4 @lg:p-5 space-y-3">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div>
              <h2 className="text-[15px] font-semibold text-[var(--text-primary)]">
                主流平台 Safe Zone 归一化安全区规范（0.00 – 1.00）
              </h2>
              <p className="mt-0.5 text-[12.5px] text-[var(--text-muted)]">
                前端预演遮罩与 Phase 4 质检门禁共享同一份归一化坐标，严防商业字幕或产品卖点落入点赞栏/底部文案遮挡区。
              </p>
            </div>
          </div>
          <div className="grid grid-cols-1 gap-2.5 @xl:grid-cols-2">
            {Object.values(safeZones).map((sz) => {
              const active = safePlatform === sz.platform;
              return (
                <button
                  key={sz.platform}
                  type="button"
                  onClick={() => {
                    setSafePlatform(sz.platform);
                    setShowSafeZone(true);
                  }}
                  className={`rounded-xl border p-3.5 text-left transition-colors ${
                    active
                      ? "border-[var(--accent-border)] bg-[#14161e]"
                      : "border-[var(--border-subtle)] bg-[#0b0c10] hover:border-[var(--border-strong)]"
                  }`}
                >
                  <div className="flex items-center justify-between gap-2">
                    <span className="text-[13px] font-semibold text-[var(--text-primary)]">{sz.label}</span>
                    {active && <span className="pill-mercury rounded-full px-2 py-0.5 text-[10.5px]">当前叠层</span>}
                  </div>
                  <div className="tabular mt-2 grid grid-cols-2 gap-1.5 text-[11.5px] text-[var(--text-secondary)]">
                    <span>顶部禁区：0–{Math.round(sz.top_blocked_end * 100)}%</span>
                    <span>底部禁区：{Math.round(sz.bottom_blocked_start * 100)}–100%</span>
                    <span>右侧互动：{Math.round(sz.right_blocked_start * 100)}–100%</span>
                    <span className="text-[var(--ok)]">
                      黄金字幕 Y：{Math.round(sz.subtitle_y_start * 100)}–{Math.round(sz.subtitle_y_end * 100)}%
                    </span>
                  </div>
                  <p className="mt-1.5 text-[11px] text-[var(--text-muted)]">{sz.notes}</p>
                </button>
              );
            })}
          </div>
        </section>
      )}

      {/* Animatic 渲染发起与锁稿硬门禁控制卡 */}
      <section className="rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-4 @lg:p-5 space-y-4">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div className="min-w-0 flex-1">
            <div className="flex flex-wrap items-center gap-2">
              <Film className="h-4 w-4 shrink-0 text-[var(--accent)]" />
              <h2 className="text-[15px] font-semibold text-[var(--text-primary)]">
                Animatic 动态预演片渲染 &amp; 锁稿硬门禁
              </h2>
              <span
                className={`inline-flex items-center gap-1 rounded-full border px-2 py-0.5 text-[11px] font-medium ${
                  project.animatic_locked
                    ? "border-[rgba(52,211,153,0.45)] bg-[var(--ok-surface)] text-[var(--ok)]"
                    : "border-[rgba(245,158,11,0.45)] bg-[var(--warn-surface)] text-[var(--warn)]"
                }`}
              >
                {project.animatic_locked ? <Lock className="h-3 w-3" /> : <Unlock className="h-3 w-3" />}
                {project.animatic_locked ? "预演已签字锁稿（放行视频工厂）" : "未锁稿（硬阻断付费视频生成）"}
              </span>
            </div>
            <p className="mt-1 text-[12.5px] text-[var(--text-muted)]">
              批量生成关键帧静图（绑定圣经锚图）并经 RTX 4080 NVENC 合成带 Ken Burns 运镜、真实配音、BGM 与精准字幕的动态预演片 MP4；未签字锁稿前严禁发起视频抽卡。
            </p>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <label className="inline-flex cursor-pointer items-center gap-1.5 rounded-lg border border-[var(--border-subtle)] bg-[#0b0c10] px-2.5 py-1.5 text-[11.5px] text-[var(--text-secondary)]">
              <input
                type="checkbox"
                checked={regenKeyframes}
                onChange={(e) => setRegenKeyframes(e.target.checked)}
                className="accent-[var(--accent)]"
              />
              重绘全部关键帧
            </label>
            <button
              type="button"
              disabled={submitting || Boolean(activeJobId)}
              onClick={() => void handleStartRender()}
              className="btn-mercury inline-flex items-center gap-1.5 rounded-xl px-4 py-2 text-[12.5px] font-semibold disabled:opacity-50"
            >
              {submitting || activeJobId ? (
                <Loader2 className="h-4 w-4 animate-spin" />
              ) : (
                <Sparkles className="h-4 w-4" />
              )}
              {activeJobId ? `渲染中 ${liveProgress}%` : "一键生成关键帧 & 合成 Animatic"}
            </button>
          </div>
        </div>

        {/* SSE 实时渲染进度 */}
        {activeJobId && (
          <div className="rounded-xl border border-[var(--accent-border)] bg-[#0b0c10] p-3.5">
            <div className="flex items-center justify-between text-[12.5px]">
              <span className="inline-flex items-center gap-2 text-[var(--accent-bright)]">
                <Loader2 className="h-3.5 w-3.5 animate-spin" />
                {liveMessage}
              </span>
              <span className="tabular font-semibold text-[var(--text-primary)]">{liveProgress}%</span>
            </div>
            <div className="mt-2 h-1.5 w-full overflow-hidden rounded-full bg-white/[0.06]">
              <div
                className="h-full rounded-full bg-gradient-to-r from-emerald-600 via-emerald-400 to-emerald-300 transition-all duration-300"
                style={{ width: `${Math.max(4, liveProgress)}%` }}
              />
            </div>
          </div>
        )}

        {/* 签字锁稿 + 红队 409 门禁实时探测 */}
        <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-[var(--border-subtle)] bg-[#0b0c10] p-3.5">
          <div className="flex flex-wrap items-center gap-2">
            <button
              type="button"
              onClick={() => void onToggleAnimatic()}
              className={`inline-flex items-center gap-1.5 rounded-xl px-4 py-2 text-[12.5px] font-semibold ${
                project.animatic_locked
                  ? "border border-[rgba(52,211,153,0.45)] bg-[var(--ok-surface)] text-[var(--ok)]"
                  : "btn-mercury"
              }`}
            >
              {project.animatic_locked ? <Lock className="h-3.5 w-3.5" /> : <ShieldCheck className="h-3.5 w-3.5" />}
              {project.animatic_locked ? "预演已锁定（点击解锁返工）" : "确认锁定预演（签字放行）"}
            </button>

            <button
              type="button"
              disabled={probingGate}
              onClick={() => void handleProbeVideoGate()}
              className="inline-flex items-center gap-1.5 rounded-xl border border-[rgba(245,158,11,0.45)] bg-[var(--warn-surface)] px-3 py-2 text-[12px] font-medium text-[var(--warn)] hover:brightness-110 disabled:opacity-50"
            >
              {probingGate ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Flame className="h-3.5 w-3.5" />}
              {project.animatic_locked ? "验证视频工厂放行" : "红队实测 409 硬阻断"}
            </button>
          </div>

          {result && (
            <div className="flex flex-wrap items-center gap-2">
              <a
                href={`${API_BASE}/api/v1/projects/${project.id}/animatic/${result.render_id}/download`}
                download={`AIVS_Animatic_${result.render_id.slice(0, 8)}.mp4`}
                className="btn-mercury inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-[12px] font-semibold"
              >
                <Download className="h-3.5 w-3.5" />
                下载 MP4 本地播放
              </a>
              <a
                href={`${API_BASE}/api/v1/projects/${project.id}/animatic/${result.render_id}/subtitles.srt`}
                target="_blank"
                rel="noreferrer"
                className="inline-flex items-center gap-1.5 rounded-lg border border-[var(--border-strong)] bg-[var(--bg-surface)] px-3 py-1.5 text-[12px] text-[var(--text-secondary)] hover:text-white"
              >
                <Download className="h-3.5 w-3.5 text-[var(--accent)]" />
                导出 .SRT 字幕
              </a>
            </div>
          )}
        </div>

        {gateProbeResult && (
          <div
            role="alert"
            className={`flex items-start gap-2.5 rounded-xl border px-4 py-3 text-[12.5px] ${
              gateProbeResult.ok
                ? "border-[rgba(52,211,153,0.45)] bg-[var(--ok-surface)] text-[var(--ok)]"
                : "border-[rgba(248,113,113,0.45)] bg-[var(--danger-surface)] text-[#fecaca]"
            }`}
          >
            {gateProbeResult.ok ? (
              <CheckCircle2 className="mt-0.5 h-4 w-4 shrink-0" />
            ) : (
              <ShieldAlert className="mt-0.5 h-4 w-4 shrink-0 text-[var(--danger)]" />
            )}
            <div>
              {gateProbeResult.code && <span className="font-semibold text-[var(--danger)]">[{gateProbeResult.code}] </span>}
              <span>{gateProbeResult.message}</span>
            </div>
          </div>
        )}
      </section>

      {/* Animatic 安全区实时审片播放器 + 关键帧胶片带 */}
      {result ? (
        <div className="space-y-4">
          {/* 诚实画源状态栏：若仍为离线场记占位图必须显式告警，绝不拿线框冒充商业成片 */}
          {result.is_mock_visual ? (
            <div className="flex items-start gap-2.5 rounded-xl border border-[rgba(245,158,11,0.5)] bg-[var(--warn-surface)] px-4 py-3 text-[12.5px] text-amber-200">
              <ShieldAlert className="mt-0.5 h-4 w-4 shrink-0 text-[var(--warn)]" />
              <div>
                <span className="font-semibold text-amber-100">当前为离线场记占位模式（非真实摄影画面）：</span>
                <span>
                  未检测到云端生图 API Key 且无圣经产品实拍图。请前往左侧「大模型」配置 Token6688 / Gemini / OpenAI 生图通道，或在「01 圣经资产」上传产品实拍照片后勾选「重绘全部关键帧」。
                </span>
              </div>
            </div>
          ) : (
            <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-[rgba(52,211,153,0.3)] bg-[rgba(16,185,129,0.08)] px-4 py-2.5 text-[12px] text-emerald-200">
              <span className="inline-flex items-center gap-1.5 font-medium">
                <CheckCircle2 className="h-3.5 w-3.5 text-[var(--ok)]" />
                真实商业摄影关键帧已就绪（画源：{result.visual_source === "cloud_image" ? `云端生图 ${result.image_model || ""}` : result.visual_source === "bible_photo_studio" ? "圣经实拍多机位影棚合成" : "高定商业实拍分镜组"}）
              </span>
              <span className="tabular text-[11.5px] text-emerald-300/90">
                配音引擎：{result.tts_engine || "edge_tts/edge-tts-free"} · {(result.audio_channels || 2) >= 2 ? "44.1kHz 立体声" : "44.1kHz"}
              </span>
            </div>
          )}

          {/* 4 项实测质检指标卡 */}
          <div className="grid grid-cols-1 gap-3 @md:grid-cols-2 @3xl:grid-cols-4">
            <div className="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-3.5">
              <div className="text-[11.5px] text-[var(--text-muted)]">预演片时长 &amp; 渲染耗时</div>
              <div className="tabular mt-1 text-[19px] font-semibold text-[var(--text-primary)]">
                {(result.video_duration_ms / 1000).toFixed(2)}s
              </div>
              <div className="tabular mt-0.5 text-[11.5px] text-[var(--ok)]">
                {result.encoder} · 用时 {(result.render_elapsed_ms / 1000).toFixed(1)}s（≤60s）
              </div>
            </div>

            <div className="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-3.5">
              <div className="text-[11.5px] text-[var(--text-muted)]">声画同步与混音</div>
              <div className="tabular mt-1 text-[19px] font-semibold text-[var(--text-primary)]">
                误差 {result.sync_delta_ms >= 0 ? `+${result.sync_delta_ms}` : result.sync_delta_ms}ms
              </div>
              <div className="mt-0.5 text-[11.5px] text-[var(--text-secondary)]">
                {result.has_audio ? "含真实主配音" : "纯画面"} {result.has_bgm ? "+ 闪避 BGM" : ""}
              </div>
            </div>

            <div className="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-3.5">
              <div className="text-[11.5px] text-[var(--text-muted)]">黑帧质检（blackdetect）</div>
              <div className="tabular mt-1 flex items-center gap-1.5 text-[19px] font-semibold text-[var(--ok)]">
                {result.black_frame_count} 黑帧
                {result.black_frame_count === 0 && <CheckCircle2 className="h-4 w-4" />}
              </div>
              <div className="tabular mt-0.5 text-[11.5px] text-[var(--text-secondary)]">
                {result.width}×{result.height} · {result.fps}fps · {result.shot_count} 镜
              </div>
            </div>

            <div className="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-3.5">
              <div className="text-[11.5px] text-[var(--text-muted)]">关键帧实耗入账</div>
              <div className="tabular mt-1 text-[19px] font-semibold text-[var(--text-primary)]">
                {formatCny(result.total_cost_cny)}
              </div>
              <div className="tabular mt-0.5 text-[11.5px] text-[var(--text-muted)]">
                {result.ledger_ids.length} 笔写入 cost_ledger
              </div>
            </div>
          </div>

          {/* 带安全区遮罩的预演播放器 */}
          <section className="rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-4 @lg:p-5 space-y-3.5">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="flex flex-wrap items-center gap-1.5">
                {Object.values(safeZones).map((sz) => (
                  <button
                    key={sz.platform}
                    type="button"
                    onClick={() => {
                      setSafePlatform(sz.platform);
                      setShowSafeZone(true);
                    }}
                    className={`rounded-full px-2.5 py-1 text-[11.5px] font-medium ${
                      safePlatform === sz.platform && showSafeZone
                        ? "pill-mercury"
                        : "border border-[var(--border-subtle)] bg-[#0b0c10] text-[var(--text-secondary)]"
                    }`}
                  >
                    {sz.label}
                  </button>
                ))}
              </div>
              <button
                type="button"
                onClick={() => setShowSafeZone((v) => !v)}
                className="inline-flex items-center gap-1.5 rounded-lg border border-[var(--border-strong)] bg-[#0b0c10] px-3 py-1 text-[12px] text-[var(--text-primary)]"
              >
                {showSafeZone ? <EyeOff className="h-3.5 w-3.5 text-[var(--accent)]" /> : <Eye className="h-3.5 w-3.5" />}
                {showSafeZone ? "隐藏安全区遮罩" : "开启安全区遮罩"}
              </button>
            </div>

            <div className="flex flex-col items-center gap-4 @2xl:flex-row @2xl:items-start">
              {/* 影片容器 + Safe Zone 归一化精准遮罩 + 黄金区同步字幕 */}
              <div
                className="relative mx-auto overflow-hidden rounded-2xl border border-[var(--border-strong)] bg-black shadow-2xl"
                style={{
                  width: result.height > result.width ? "min(100%, 310px)" : "min(100%, 560px)",
                  aspectRatio: `${result.width} / ${result.height}`,
                }}
              >
                <video
                  ref={videoRef}
                  controls
                  playsInline
                  crossOrigin="anonymous"
                  preload="metadata"
                  src={mediaAbsoluteUrl(result.video_stream_url) ?? undefined}
                  onPlay={startAudioMeter}
                  onPause={stopAudioMeter}
                  onEnded={stopAudioMeter}
                  onTimeUpdate={(e) => setCurrentTimeMs(Math.round(e.currentTarget.currentTime * 1000))}
                  className="h-full w-full object-cover"
                />

                {/* Safe Zone 四周红框禁区、绿色黄金字幕区与严格同坐标系的同步字幕（底部留 48px 给原生播放控制条） */}
                <div className="pointer-events-none absolute inset-x-0 bottom-[48px] top-0">
                  {activeCue?.text && (
                    <div
                      className="pointer-events-none absolute left-[6%] right-[18%] z-10 flex justify-center text-center"
                      style={{
                        top: `${((currentSafeSpec.subtitle_y_start + currentSafeSpec.subtitle_y_end) / 2) * 100}%`,
                        transform: "translateY(-50%)",
                      }}
                    >
                      <span className="rounded-lg bg-black/80 px-2.5 py-1 text-[12px] font-semibold leading-snug text-white shadow-lg backdrop-blur-sm">
                        {activeCue.text}
                      </span>
                    </div>
                  )}
                  {showSafeZone && (
                    <>
                      <div
                        className="absolute left-0 right-0 top-0 border-b border-dashed border-red-400/70 bg-red-500/20"
                        style={{ height: `${currentSafeSpec.top_blocked_end * 100}%` }}
                      >
                        <span className="absolute bottom-1 left-2 text-[9px] font-medium text-red-200">
                          顶部禁区 {Math.round(currentSafeSpec.top_blocked_end * 100)}%
                        </span>
                      </div>
                      <div
                        className="absolute bottom-0 left-0 right-0 border-t border-dashed border-red-400/70 bg-red-500/20"
                        style={{ height: `${(1 - currentSafeSpec.bottom_blocked_start) * 100}%` }}
                      >
                        <span className="absolute left-2 top-1 text-[9px] font-medium text-red-200">
                          底部文案遮挡区
                        </span>
                      </div>
                      <div
                        className="absolute bottom-0 right-0 top-0 border-l border-dashed border-red-400/70 bg-red-500/20"
                        style={{ width: `${(1 - currentSafeSpec.right_blocked_start) * 100}%` }}
                      >
                        <span className="absolute right-1 top-1/2 -translate-y-1/2 text-[9px] font-medium text-red-200 [writing-mode:vertical-rl]">
                          互动点赞禁区
                        </span>
                      </div>
                      <div
                        className="absolute left-[5%] right-[17%] border border-dashed border-emerald-400/80 bg-emerald-400/10"
                        style={{
                          top: `${currentSafeSpec.subtitle_y_start * 100}%`,
                          height: `${(currentSafeSpec.subtitle_y_end - currentSafeSpec.subtitle_y_start) * 100}%`,
                        }}
                      >
                        <span className="absolute -top-3.5 left-1 text-[9px] font-semibold text-emerald-300">
                          黄金字幕安全区
                        </span>
                      </div>
                    </>
                  )}
                </div>
              </div>

              {/* 右侧当前帧镜头情报 + 实时人声电平表 + 关键帧点播跳转列表 */}
              <div className="w-full min-w-0 flex-1 space-y-3">
                {/* 实时人声电平检测与有声试听指南 */}
                <div className="rounded-xl border border-[var(--border-subtle)] bg-[#0b0c10] px-3.5 py-2.5">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div className="flex items-center gap-2 text-[12px]">
                      <Volume2 className={`h-3.5 w-3.5 ${isPlaying ? "text-[var(--ok)]" : "text-[var(--accent)]"}`} />
                      <span className="font-medium text-[var(--text-primary)]">
                        {isPlaying ? "实时人声轨输出中（立体声 AAC）" : "立体声神经网络中文配音已封入 MP4"}
                      </span>
                    </div>
                    <div className="flex h-4 items-end gap-[3px]" aria-label="实时音频电平表">
                      {audioLevels.map((lvl, idx) => (
                        <span
                          key={idx}
                          className={`w-[3px] rounded-full transition-all duration-75 ${
                            isPlaying ? "bg-[var(--ok)]" : "bg-white/20"
                          }`}
                          style={{ height: `${Math.max(18, lvl)}%` }}
                        />
                      ))}
                    </div>
                  </div>
                  <div className="mt-1.5 flex flex-wrap items-center justify-between gap-2 text-[11px] text-[var(--text-muted)]">
                    <span>IDE 内置预览窗默认屏蔽系统扬声器输出；点击右侧下载或在 Chrome / Edge 打开即可听见清晰真人配音。</span>
                    <a
                      href={mediaAbsoluteUrl(result.video_stream_url) ?? "#"}
                      target="_blank"
                      rel="noreferrer"
                      className="inline-flex items-center gap-1 text-[var(--accent-bright)] hover:underline"
                    >
                      新标签直开视频流
                      <ExternalLink className="h-3 w-3" />
                    </a>
                  </div>
                </div>

                {activeCue && (
                  <div className="rounded-xl border border-[var(--accent-border)] bg-[#0b0c10] p-3.5 text-[12.5px]">
                    <div className="flex items-center justify-between gap-2">
                      <span className="font-semibold text-[var(--accent-bright)]">
                        当前播放镜头 #{activeCue.shot_index} · {activeCue.beat_label}
                      </span>
                      <span className="tabular text-[11.5px] text-[var(--text-muted)]">
                        {(activeCue.start_ms / 1000).toFixed(2)}s – {(activeCue.end_ms / 1000).toFixed(2)}s
                      </span>
                    </div>
                    <div className="mt-1 text-[12px] text-[var(--text-secondary)]">
                      {activeCue.shot_size} · {activeCue.camera_motion}
                    </div>
                    {activeCue.text && (
                      <div className="mt-1.5 text-[12.5px] text-[var(--text-primary)]">字幕：「{activeCue.text}」</div>
                    )}
                  </div>
                )}

                <div>
                  <div className="mb-2 text-[12px] font-semibold text-[var(--text-secondary)]">
                    关键帧故事板胶片带（点击任意帧秒跳对应时间点 · 共 {result.keyframes.length} 帧）
                  </div>
                  <div className="grid max-h-[340px] grid-cols-2 gap-2 overflow-y-auto pr-1 @lg:grid-cols-3">
                    {result.keyframes.map((kf) => {
                      const cue = result.subtitle_cues.find((c) => c.shot_index === kf.shot_index);
                      const isCurrent = activeCue?.shot_index === kf.shot_index;
                      return (
                        <button
                          key={kf.shot_id}
                          type="button"
                          onClick={() => jumpToShot(cue?.start_ms ?? 0)}
                          className={`overflow-hidden rounded-lg border text-left transition-all ${
                            isCurrent
                              ? "border-[var(--accent)] ring-1 ring-[var(--accent)]"
                              : "border-[var(--border-subtle)] bg-[#0b0c10] hover:border-[var(--border-strong)]"
                          }`}
                        >
                          <div className="relative aspect-video w-full bg-black">
                            {/* eslint-disable-next-line @next/next/no-img-element */}
                            <img
                              src={mediaAbsoluteUrl(kf.stream_url) ?? undefined}
                              alt={`关键帧 #${kf.shot_index}`}
                              className="h-full w-full object-cover"
                            />
                            <span className="tabular absolute left-1 top-1 rounded bg-black/75 px-1 py-0.5 text-[10px] font-semibold text-white">
                              #{kf.shot_index}
                            </span>
                            <span className="tabular absolute bottom-1 right-1 rounded bg-black/75 px-1 py-0.5 text-[10px] text-white/90">
                              {(kf.duration_ms / 1000).toFixed(1)}s
                            </span>
                          </div>
                          <div className="truncate px-2 py-1 text-[11px] text-[var(--text-secondary)]">
                            {kf.camera_motion}
                          </div>
                        </button>
                      );
                    })}
                  </div>
                </div>
              </div>
            </div>
          </section>
        </div>
      ) : (
        <div className="rounded-2xl border border-dashed border-[var(--border-strong)] bg-[#0c0d11] px-6 py-10 text-center">
          <Film className="mx-auto h-7 w-7 text-[var(--accent)] opacity-80" />
          <div className="mt-2.5 text-[14px] font-medium text-[var(--text-primary)]">尚未渲染 Animatic 动态预演片</div>
          <p className="mx-auto mt-1 max-w-md text-[12.5px] text-[var(--text-muted)]">
            点击上方「一键生成关键帧 &amp; 合成 Animatic」，系统将批量绘制关键帧并用 RTX 4080 NVENC 极速合成带配音与安全区遮罩的预演大片。
          </p>
        </div>
      )}

      {/* 状态机流转联调条（保留在底部方便审片后直接推进） */}
      <section className="rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-4">
        <div className="mb-2.5 text-[12px] text-[var(--text-muted)]">
          项目状态机流转联调（点击目标阶段实时校验 Asset-First / Animatic-First / 版权门禁）：
        </div>
        <div className="grid grid-cols-2 gap-2 @md:grid-cols-5">
          {STAGE_SEQUENCE.map((st) => (
            <button
              key={st}
              type="button"
              disabled={project.stage === st}
              onClick={() => void onTransitionStage(st)}
              className={`rounded-lg border px-2.5 py-1.5 text-[12px] ${
                project.stage === st
                  ? "border-[var(--accent)] bg-[var(--accent-surface)] font-semibold text-[var(--accent-bright)]"
                  : "border-[var(--border-subtle)] bg-[#0c0d11] text-[var(--text-secondary)] hover:border-[var(--border-strong)]"
              }`}
            >
              {STAGE_LABELS[st]}
            </button>
          ))}
        </div>
      </section>
    </div>
  );
}
