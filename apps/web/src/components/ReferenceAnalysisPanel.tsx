"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  Activity,
  Check,
  Code2,
  Copy,
  Film,
  Flame,
  FolderOpen,
  Loader2,
  Scissors,
  ShieldAlert,
  Sparkles,
  Volume2,
  Wand2,
} from "lucide-react";
import { API_BASE, ApiClientError, api, mediaAbsoluteUrl } from "@/lib/api";
import { formatCny, formatDurationMs } from "@/lib/labels";
import type { MediaFileItem, ReferenceAnalysisRecord, ReferenceBeatDetail } from "@/lib/types";

interface ReferenceAnalysisPanelProps {
  projectId: string;
  media: MediaFileItem[];
  onOpenFileDrawer: () => void;
  onRefreshProjectData: () => Promise<void>;
  onRefreshAll: () => Promise<void>;
  onNotify: (msg: string, tone?: "info" | "ok" | "error") => void;
}

const THRESHOLD_PRESETS = [
  { label: "细腻", hint: "0.14", value: 0.14 },
  { label: "标准", hint: "0.20", value: 0.20 },
  { label: "强切", hint: "0.32", value: 0.32 },
] as const;

export function ReferenceAnalysisPanel({
  projectId,
  media,
  onOpenFileDrawer,
  onRefreshProjectData,
  onRefreshAll,
  onNotify,
}: ReferenceAnalysisPanelProps) {
  const videoFiles = useMemo(() => media.filter((m) => m.mime_type.startsWith("video/")), [media]);

  const [selectedMediaId, setSelectedMediaId] = useState<string>(videoFiles[0]?.id || "");
  const [threshold, setThreshold] = useState<number>(0.20);
  const [modelTier, setModelTier] = useState<"fast" | "balanced" | "pro">("balanced");
  const [customFocus, setCustomFocus] = useState("");

  const [records, setRecords] = useState<ReferenceAnalysisRecord[]>([]);
  const [selectedAnalysisId, setSelectedAnalysisId] = useState<string>("");
  const [selectedBeatIdx, setSelectedBeatIdx] = useState<number>(1);
  const [showJson, setShowJson] = useState(false);
  const [copiedJson, setCopiedJson] = useState(false);

  const [submitting, setSubmitting] = useState(false);
  const [applyingBrief, setApplyingBrief] = useState(false);
  const [activeJobId, setActiveJobId] = useState<string | null>(null);
  const [liveProgress, setLiveProgress] = useState<number>(0);
  const [liveMessage, setLiveMessage] = useState<string>("");
  const [errorBanner, setErrorBanner] = useState<{ code: string; message: string } | null>(null);

  const esRef = useRef<EventSource | null>(null);

  useEffect(() => {
    if (!selectedMediaId && videoFiles.length > 0) {
      setSelectedMediaId(videoFiles[0].id);
    }
  }, [selectedMediaId, videoFiles]);

  const loadRecords = useCallback(
    async (preferId?: string) => {
      try {
        const list = await api.listReferenceAnalyses(projectId);
        setRecords(list);
        if (preferId) {
          setSelectedAnalysisId(preferId);
        } else if (list.length > 0 && !list.some((r) => r.analysis_id === selectedAnalysisId)) {
          setSelectedAnalysisId(list[0].analysis_id);
        }
      } catch (err) {
        onNotify(err instanceof Error ? err.message : "加载参考片拆解历史失败", "error");
      }
    },
    [projectId, selectedAnalysisId, onNotify]
  );

  useEffect(() => {
    void loadRecords();
  }, [projectId]); // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => {
    return () => {
      if (esRef.current) {
        esRef.current.close();
        esRef.current = null;
      }
    };
  }, []);

  const watchJobProgress = useCallback(
    (jobId: string) => {
      if (esRef.current) {
        esRef.current.close();
        esRef.current = null;
      }
      setActiveJobId(jobId);
      setLiveProgress(5);
      setLiveMessage("任务已入队，正在连接后端 SSE 实时拆解流...");

      let settled = false;
      const finish = async (ok: boolean, msg?: string) => {
        if (settled) return;
        settled = true;
        if (esRef.current) {
          esRef.current.close();
          esRef.current = null;
        }
        setActiveJobId(null);
        await loadRecords(jobId);
        await onRefreshProjectData();
        if (ok) {
          setLiveProgress(100);
          setSelectedBeatIdx(1);
          onNotify("多模态参考片拆解完成，已生成《爆款节奏骨架 JSON》并精准入账", "ok");
        } else {
          onNotify(msg || "参考片拆解任务失败", "error");
        }
      };

      // 直连 127.0.0.1:8000 SSE（避免 Next 代理缓冲）
      const es = new EventSource(`${API_BASE}/api/v1/jobs/events?job_id=${encodeURIComponent(jobId)}`);
      esRef.current = es;

      const handleFrame = (raw: string) => {
        try {
          const evt = JSON.parse(raw) as { status?: string; progress_pct?: number; message?: string };
          if (typeof evt.progress_pct === "number") setLiveProgress(evt.progress_pct);
          if (evt.message) setLiveMessage(evt.message);
          if (evt.status === "succeeded") {
            void finish(true);
          } else if (evt.status === "failed" || evt.status === "cancelled") {
            void finish(false, evt.message || `任务状态：${evt.status}`);
          }
        } catch {
          // 忽略非 JSON 心跳帧
        }
      };

      es.addEventListener("job.progress", (e) => handleFrame((e as MessageEvent).data));
      es.addEventListener("job.started", (e) => handleFrame((e as MessageEvent).data));
      es.addEventListener("job.succeeded", (e) => handleFrame((e as MessageEvent).data));
      es.addEventListener("job.failed", (e) => handleFrame((e as MessageEvent).data));
      es.addEventListener("job.cancelled", (e) => handleFrame((e as MessageEvent).data));

      // 短视频可能毫秒级结束，在 SSE 建立前就已完成，配 1.2s 兜底状态核查
      const timer = window.setInterval(async () => {
        if (settled) {
          window.clearInterval(timer);
          return;
        }
        try {
          const rec = await api.getReferenceAnalysis(projectId, jobId);
          setLiveProgress(rec.progress_pct);
          if (rec.status === "succeeded") {
            window.clearInterval(timer);
            void finish(true);
          } else if (rec.status === "failed" || rec.status === "cancelled") {
            window.clearInterval(timer);
            void finish(false, rec.error_message || "参考片拆解失败");
          }
        } catch {
          // 静默重试
        }
      }, 1200);
    },
    [projectId, loadRecords, onRefreshProjectData, onNotify]
  );

  const handleStartAnalysis = async () => {
    if (!selectedMediaId) {
      onNotify("请先选择或导入一条本地参考视频", "error");
      return;
    }
    setSubmitting(true);
    setErrorBanner(null);
    try {
      const queued = await api.submitReferenceAnalysis(projectId, {
        media_id: selectedMediaId,
        scene_threshold: threshold,
        custom_focus: customFocus.trim(),
        model_tier: modelTier,
      });
      onNotify(
        `已发起多模态拆解（${queued.provider}/${queued.model_name} · 预计 ${formatCny(queued.estimated_cost_cny)}）`,
        "info"
      );
      watchJobProgress(queued.job_id);
    } catch (err) {
      if (err instanceof ApiClientError) {
        setErrorBanner({ code: err.code, message: err.message });
        onNotify(`拆解被门禁拦截 [${err.code}]：${err.message}`, "error");
      } else {
        onNotify(err instanceof Error ? err.message : "提交参考片拆解失败", "error");
      }
    } finally {
      setSubmitting(false);
    }
  };

  const activeRecord = useMemo(() => {
    if (!records.length) return null;
    return records.find((r) => r.analysis_id === selectedAnalysisId) || records[0];
  }, [records, selectedAnalysisId]);

  const result = activeRecord?.result || null;
  const activeBeat: ReferenceBeatDetail | null = useMemo(() => {
    if (!result || !result.beats.length) return null;
    return result.beats.find((b) => b.beat_index === selectedBeatIdx) || result.beats[0];
  }, [result, selectedBeatIdx]);

  const handleApplyBrief = async () => {
    if (!result) return;
    setApplyingBrief(true);
    try {
      await api.applyReferenceToBrief(projectId, result.analysis_id);
      await onRefreshAll();
      onNotify("《爆款节奏骨架》已幂等注入本项目需求简报，后续 Step 2.3 编剧专家可直接继承", "ok");
    } catch (err) {
      onNotify(err instanceof Error ? err.message : "注入项目简报失败", "error");
    } finally {
      setApplyingBrief(false);
    }
  };

  const handleCopyJson = async () => {
    if (!result) return;
    try {
      await navigator.clipboard.writeText(JSON.stringify(result.dna, null, 2));
      setCopiedJson(true);
      onNotify("已复制《爆款节奏骨架 JSON》至剪贴板", "ok");
      window.setTimeout(() => setCopiedJson(false), 1800);
    } catch {
      onNotify("剪贴板复制受限，请展开 JSON 面板手动复制", "info");
    }
  };

  const hookToneClass =
    result?.hook.hook_intensity === "high"
      ? "border-[rgba(52,211,153,0.4)] bg-[var(--ok-surface)] text-[var(--ok)]"
      : result?.hook.hook_intensity === "medium"
        ? "border-[var(--accent-border)] bg-[var(--accent-surface)] text-[var(--accent-bright)]"
        : "border-[var(--border-strong)] bg-white/[0.04] text-[var(--text-secondary)]";

  return (
    <div className="@container w-full max-w-5xl min-w-0 space-y-5">
      {/* 发起拆解控制台 */}
      <section className="rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-4 @lg:p-5">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div className="min-w-0 flex-1">
            <div className="flex flex-wrap items-center gap-2">
              <Scissors className="h-4 w-4 shrink-0 text-[var(--accent)]" />
              <h2 className="text-[15px] font-semibold text-[var(--text-primary)]">
                入口 01 · 多模态参考片物理拆解引擎
              </h2>
              <span className="rounded border border-[var(--border-strong)] bg-[#0b0c0e] px-2 py-0.5 text-[11px] text-[var(--text-muted)]">
                RGB24 硬切 · EBU R128 响度 · Vision 融合
              </span>
            </div>
            <p className="mt-1.5 text-[12.5px] leading-relaxed text-[var(--text-muted)]">
              直接对本机零拷贝挂载的视频逐帧侦测物理硬切、测量人声气口与前 3 秒钩子密度，并经{" "}
              <code className="text-[var(--accent-bright)]">@billable_call</code> 精准落账输出《爆款节奏骨架 JSON》。
            </p>
          </div>
          <button
            type="button"
            onClick={onOpenFileDrawer}
            className="inline-flex shrink-0 items-center gap-1.5 rounded-lg border border-[var(--border-strong)] bg-[#0c0d11] px-3 py-1.5 text-[12px] text-[var(--text-secondary)] hover:border-[var(--accent-border)] hover:text-[var(--text-primary)]"
          >
            <FolderOpen className="h-3.5 w-3.5 text-[var(--accent)]" />
            导入新参考片
          </button>
        </div>

        <div className="mt-4 grid grid-cols-1 gap-3 @2xl:grid-cols-12">
          <div className="min-w-0 @2xl:col-span-5">
            <label className="mb-1.5 block text-[12px] font-medium text-[var(--text-secondary)]">
              选择已入库参考视频（{videoFiles.length} 个可用）
            </label>
            <select
              value={selectedMediaId}
              onChange={(e) => setSelectedMediaId(e.target.value)}
              className="w-full min-w-0 truncate px-3 py-2 text-[13px]"
            >
              {videoFiles.length === 0 ? (
                <option value="">暂无本地视频，请先点击右上角「导入新参考片」</option>
              ) : (
                videoFiles.map((v) => (
                  <option key={v.id} value={v.id}>
                    {v.original_name} ({v.width || "?"}×{v.height || "?"} · {formatDurationMs(v.duration_ms)})
                  </option>
                ))
              )}
            </select>
          </div>

          <div className="min-w-0 @2xl:col-span-4">
            <label className="mb-1.5 block text-[12px] font-medium text-[var(--text-secondary)]">
              硬切侦测灵敏度（RGB24 阈值）
            </label>
            <div className="grid grid-cols-3 gap-1.5">
              {THRESHOLD_PRESETS.map((p) => {
                const active = Math.abs(threshold - p.value) < 0.005;
                return (
                  <button
                    key={p.value}
                    type="button"
                    onClick={() => setThreshold(p.value)}
                    className={`whitespace-nowrap rounded-lg px-2 py-2 text-center text-[12px] font-medium transition-colors ${
                      active
                        ? "pill-mercury"
                        : "border border-[var(--border-subtle)] bg-[#0b0c0e] text-[var(--text-secondary)] hover:text-[var(--text-primary)]"
                    }`}
                  >
                    {p.label}
                  </button>
                );
              })}
            </div>
          </div>

          <div className="min-w-0 @2xl:col-span-3">
            <label className="mb-1.5 block text-[12px] font-medium text-[var(--text-secondary)]">
              Vision 理解档位
            </label>
            <select
              value={modelTier}
              onChange={(e) => setModelTier(e.target.value as "fast" | "balanced" | "pro")}
              className="w-full min-w-0 px-3 py-2 text-[13px]"
            >
              <option value="fast">快速档 (Fast)</option>
              <option value="balanced">商业均衡 (Balanced)</option>
              <option value="pro">旗舰精析 (Pro)</option>
            </select>
          </div>
        </div>

        <div className="mt-3.5 flex flex-col gap-2.5 @xl:flex-row @xl:items-center">
          <input
            value={customFocus}
            onChange={(e) => setCustomFocus(e.target.value)}
            placeholder="可选：导演拆解关注重点（如：前 3 秒高光切镜与配音停顿点）"
            className="min-w-0 flex-1 px-3.5 py-2 text-[13px]"
          />
          <button
            type="button"
            disabled={submitting || Boolean(activeJobId) || !selectedMediaId}
            onClick={() => void handleStartAnalysis()}
            className="btn-mercury inline-flex shrink-0 items-center justify-center gap-2 whitespace-nowrap rounded-xl px-4 py-2.5 text-[13px] font-semibold disabled:cursor-not-allowed disabled:opacity-50"
          >
            {submitting || activeJobId ? (
              <Loader2 className="h-4 w-4 animate-spin" />
            ) : (
              <Sparkles className="h-4 w-4" />
            )}
            {activeJobId ? `拆解中 ${liveProgress}%` : "启动多模态参考片拆解"}
          </button>
        </div>

        {/* 门禁报错条（如 402 预算熔断 / 422 非视频拦截） */}
        {errorBanner && (
          <div
            role="alert"
            className="mt-4 flex items-start gap-2.5 rounded-xl border border-[rgba(248,113,113,0.45)] bg-[var(--danger-surface)] px-4 py-3 text-[12.5px] text-[#fecaca]"
          >
            <ShieldAlert className="mt-0.5 h-4 w-4 shrink-0 text-[var(--danger)]" />
            <div>
              <span className="font-semibold text-[var(--danger)]">[{errorBanner.code}] </span>
              <span>{errorBanner.message}</span>
            </div>
          </div>
        )}

        {/* SSE 实时进度条 */}
        {activeJobId && (
          <div className="mt-4 rounded-xl border border-[var(--accent-border)] bg-[#0b0c10] p-3.5">
            <div className="flex items-center justify-between text-[12.5px]">
              <span className="inline-flex items-center gap-2 text-[var(--accent-bright)]">
                <Loader2 className="h-3.5 w-3.5 animate-spin" />
                {liveMessage}
              </span>
              <span className="tabular font-semibold text-[var(--text-primary)]">{liveProgress}%</span>
            </div>
            <div className="mt-2 h-1.5 w-full overflow-hidden rounded-full bg-white/[0.06]">
              <div
                className="h-full rounded-full bg-[var(--accent)] transition-all duration-300"
                style={{ width: `${Math.max(4, liveProgress)}%` }}
              />
            </div>
          </div>
        )}
      </section>

      {/* 拆解历史切换胶囊 */}
      {records.length > 0 && (
        <div className="flex flex-wrap items-center gap-2">
          <span className="text-[12px] text-[var(--text-muted)]">本项目拆解记录（{records.length}）：</span>
          {records.map((rec) => {
            const active = rec.analysis_id === activeRecord?.analysis_id;
            const title = rec.result?.media_name || `任务 ${rec.analysis_id.slice(0, 8)}`;
            return (
              <button
                key={rec.analysis_id}
                type="button"
                onClick={() => {
                  setSelectedAnalysisId(rec.analysis_id);
                  setSelectedBeatIdx(1);
                }}
                className={`rounded-full px-3 py-1 text-[12px] font-medium transition-colors ${
                  active
                    ? "pill-mercury"
                    : "border border-[var(--border-subtle)] bg-[var(--bg-surface)] text-[var(--text-secondary)] hover:text-[var(--text-primary)]"
                }`}
              >
                {title} · {rec.status === "succeeded" ? `${rec.result?.total_beats ?? 0} 镜` : rec.status}
              </button>
            );
          })}
        </div>
      )}

      {/* 核心拆解结果展示区 */}
      {result ? (
        <div className="space-y-5">
          {/* 四大高密工业量化指标卡（容器自适应，绝不拥挤） */}
          <div className="grid grid-cols-1 gap-3 @md:grid-cols-2 @3xl:grid-cols-4">
            <div className="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-4">
              <div className="flex items-center justify-between text-[12px] text-[var(--text-muted)]">
                <span>物理媒体规格</span>
                <Film className="h-3.5 w-3.5 text-[var(--accent)]" />
              </div>
              <div className="tabular mt-1.5 text-[20px] font-semibold text-[var(--text-primary)]">
                {formatDurationMs(result.video_meta.duration_ms)}
              </div>
              <div className="mt-1 text-[12px] text-[var(--text-secondary)]">
                {result.video_meta.resolution} · {result.video_meta.fps}fps · {result.video_meta.aspect_ratio_label}
              </div>
            </div>

            <div className="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-4">
              <div className="flex items-center justify-between text-[12px] text-[var(--text-muted)]">
                <span>物理硬切与节拍</span>
                <Scissors className="h-3.5 w-3.5 text-[var(--accent)]" />
              </div>
              <div className="tabular mt-1.5 text-[20px] font-semibold text-[var(--text-primary)]">
                {result.hard_cut_count} 硬切{" "}
                <span className="text-[13px] font-normal text-[var(--text-muted)]">/ {result.total_beats} 镜</span>
              </div>
              <div className="tabular mt-1 text-[12px] text-[var(--text-secondary)]">
                均镜 {(result.average_shot_ms / 1000).toFixed(2)}s · {result.cuts_per_minute.toFixed(1)} 切/分
              </div>
            </div>

            <div className="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-4">
              <div className="flex items-center justify-between text-[12px] text-[var(--text-muted)]">
                <span>前 3 秒黄金钩子</span>
                <Flame className="h-3.5 w-3.5 text-[var(--accent)]" />
              </div>
              <div className="mt-1.5 flex items-center gap-2">
                <span className="tabular text-[20px] font-semibold text-[var(--text-primary)]">
                  {result.hook.cuts_in_hook} 次切镜
                </span>
                <span className={`rounded border px-1.5 py-0.5 text-[10.5px] font-semibold uppercase ${hookToneClass}`}>
                  {result.hook.hook_intensity}
                </span>
              </div>
              <div className="tabular mt-1 text-[12px] text-[var(--text-secondary)]">
                {result.hook.first_cut_ms !== null
                  ? `首切落点 ${(result.hook.first_cut_ms / 1000).toFixed(2)}s`
                  : "前 3 秒长镜无硬切"}
              </div>
            </div>

            <div className="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-4">
              <div className="flex items-center justify-between text-[12px] text-[var(--text-muted)]">
                <span>声学响度与账本</span>
                <Volume2 className="h-3.5 w-3.5 text-[var(--accent)]" />
              </div>
              <div className="tabular mt-1.5 text-[20px] font-semibold text-[var(--text-primary)]">
                {result.audio_cadence.integrated_lufs !== null
                  ? `${result.audio_cadence.integrated_lufs} LUFS`
                  : result.audio_cadence.has_audio
                    ? "含音轨"
                    : "纯无声"}
              </div>
              <div className="tabular mt-1 text-[12px] text-[var(--text-secondary)]">
                活跃 {result.audio_cadence.speech_ratio_pct}% · 本次记账 {formatCny(result.cost_cny)}
              </div>
            </div>
          </div>

          {/* 3 秒钩子策略 + 比例时间轴色带 */}
          <section className="rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-5 space-y-4">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="flex items-center gap-2">
                <Activity className="h-4 w-4 text-[var(--accent)]" />
                <h3 className="text-[14.5px] font-semibold text-[var(--text-primary)]">
                  爆款节奏比例时间轴 · {result.dna.pacing_style}
                </h3>
              </div>
              <div className="flex flex-wrap items-center gap-2 text-[11.5px] text-[var(--text-muted)]">
                <span>
                  驱动：{result.provider}/{result.model_name}
                </span>
                <span>·</span>
                <span className="tabular">
                  &lt;1.5s: {result.shot_duration_histogram.ultra_fast_under_1500ms} · 1.5–3s:{" "}
                  {result.shot_duration_histogram.fast_1500_3000ms} · 3–5s:{" "}
                  {result.shot_duration_histogram.standard_3000_5000ms} · &gt;5s:{" "}
                  {result.shot_duration_histogram.slow_over_5000ms}
                </span>
              </div>
            </div>

            {/* 可点击镜头比例条 */}
            <div className="flex h-11 w-full overflow-hidden rounded-xl border border-[var(--border-strong)] bg-[#090a0d] p-1 gap-1">
              {result.beats.map((b) => {
                const widthPct = Math.max(4, (b.duration_ms / Math.max(1, result.video_meta.duration_ms)) * 100);
                const selected = activeBeat?.beat_index === b.beat_index;
                return (
                  <button
                    key={b.beat_index}
                    type="button"
                    onClick={() => setSelectedBeatIdx(b.beat_index)}
                    title={`#${b.beat_index} ${(b.start_ms / 1000).toFixed(2)}s-${(b.end_ms / 1000).toFixed(2)}s · ${b.emotion_beat}`}
                    style={{ width: `${widthPct}%` }}
                    className={`relative flex h-full flex-col items-center justify-center rounded-lg text-[11px] font-medium transition-all ${
                      selected
                        ? "pill-mercury z-10"
                        : b.in_hook_window
                          ? "border border-[var(--accent-border)] bg-[var(--accent-surface)] text-[var(--accent-bright)] hover:brightness-110"
                          : b.cut_type === "hard_cut"
                            ? "bg-white/[0.08] text-[var(--text-secondary)] hover:bg-white/[0.14]"
                            : "bg-white/[0.04] text-[var(--text-muted)] hover:bg-white/[0.09]"
                    }`}
                  >
                    <span className="tabular truncate px-1">#{b.beat_index}</span>
                  </button>
                );
              })}
            </div>

            <div className="grid grid-cols-1 gap-3 @xl:grid-cols-2">
              <div className="rounded-xl border border-[var(--accent-border)] bg-[#0c0d11] p-3.5">
                <div className="text-[11.5px] font-semibold text-[var(--accent)]">前 3 秒黄金钩子拆解结论</div>
                <p className="mt-1 text-[13px] leading-relaxed text-[var(--text-primary)]">{result.hook.hook_summary}</p>
                <p className="mt-1.5 text-[12px] text-[var(--text-muted)]">{result.hook.recommended_hook_formula}</p>
              </div>
              <div className="rounded-xl border border-[var(--border-subtle)] bg-[#0c0d11] p-3.5">
                <div className="text-[11.5px] font-semibold text-[var(--text-secondary)]">声学节奏与视觉关键词</div>
                <p className="mt-1 text-[13px] leading-relaxed text-[var(--text-primary)]">
                  {result.dna.audio_notes || result.audio_cadence.audio_rhythm_label}
                </p>
                <div className="mt-2 flex flex-wrap gap-1.5">
                  {result.dna.visual_keywords.map((kw) => (
                    <span
                      key={kw}
                      className="rounded-full border border-[var(--border-strong)] bg-white/[0.03] px-2.5 py-0.5 text-[11.5px] text-[var(--text-secondary)]"
                    >
                      {kw}
                    </span>
                  ))}
                </div>
              </div>
            </div>
          </section>

          {/* 分镜真实帧网格 */}
          <section className="space-y-3">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <h3 className="text-[14.5px] font-semibold text-[var(--text-primary)]">
                逐镜物理拆解卡（{result.beats.length} 镜 · 中点实抽帧）
              </h3>
              <div className="flex flex-wrap items-center gap-2">
                <button
                  type="button"
                  onClick={() => void handleCopyJson()}
                  className="inline-flex items-center gap-1.5 rounded-lg border border-[var(--border-strong)] bg-[var(--bg-surface)] px-3 py-1.5 text-[12px] text-[var(--text-secondary)] hover:text-[var(--text-primary)]"
                >
                  {copiedJson ? <Check className="h-3.5 w-3.5 text-[var(--ok)]" /> : <Copy className="h-3.5 w-3.5" />}
                  {copiedJson ? "已复制骨架 JSON" : "复制 JSON"}
                </button>
                <button
                  type="button"
                  onClick={() => setShowJson((s) => !s)}
                  className="inline-flex items-center gap-1.5 rounded-lg border border-[var(--border-strong)] bg-[var(--bg-surface)] px-3 py-1.5 text-[12px] text-[var(--text-secondary)] hover:text-[var(--text-primary)]"
                >
                  <Code2 className="h-3.5 w-3.5" />
                  {showJson ? "收起骨架 JSON" : "查看骨架 JSON"}
                </button>
                <button
                  type="button"
                  disabled={applyingBrief}
                  onClick={() => void handleApplyBrief()}
                  className="btn-mercury inline-flex items-center gap-1.5 rounded-lg px-3.5 py-1.5 text-[12.5px] font-semibold disabled:opacity-50"
                >
                  {applyingBrief ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Wand2 className="h-3.5 w-3.5" />}
                  一键注入项目需求简报
                </button>
              </div>
            </div>

            <div className="grid grid-cols-1 gap-3.5 @lg:grid-cols-2 @3xl:grid-cols-3">
              {result.beats.map((b) => {
                const selected = activeBeat?.beat_index === b.beat_index;
                return (
                  <div
                    key={b.beat_index}
                    onClick={() => setSelectedBeatIdx(b.beat_index)}
                    className={`cursor-pointer overflow-hidden rounded-xl border transition-all ${
                      selected
                        ? "border-[var(--accent-border)] bg-[#14161d] shadow-[0_0_24px_rgba(242,201,76,0.08)]"
                        : "border-[var(--border-subtle)] bg-[var(--bg-surface)] hover:border-[var(--border-strong)]"
                    }`}
                  >
                    <div className="relative aspect-video w-full overflow-hidden bg-[#08090c]">
                      {b.frame_url ? (
                        // eslint-disable-next-line @next/next/no-img-element
                        <img
                          src={mediaAbsoluteUrl(b.frame_url) ?? undefined}
                          alt={`镜头 #${b.beat_index}`}
                          className="h-full w-full object-cover"
                        />
                      ) : (
                        <div className="flex h-full items-center justify-center text-[12px] text-[var(--text-muted)]">
                          无预览帧
                        </div>
                      )}
                      <div className="absolute left-2 top-2 flex items-center gap-1.5">
                        <span className="tabular rounded bg-black/75 px-1.5 py-0.5 text-[11px] font-semibold text-white">
                          #{b.beat_index}
                        </span>
                        <span className="rounded bg-black/75 px-1.5 py-0.5 text-[10.5px] text-[var(--accent-bright)]">
                          {b.cut_type === "hard_cut" ? "物理硬切" : "节奏分段"}
                        </span>
                      </div>
                      <span className="tabular absolute bottom-2 right-2 rounded bg-black/80 px-1.5 py-0.5 text-[11px] text-white/90">
                        {(b.start_ms / 1000).toFixed(2)}s – {(b.end_ms / 1000).toFixed(2)}s ({(b.duration_ms / 1000).toFixed(2)}s)
                      </span>
                    </div>

                    <div className="p-3 space-y-1.5">
                      <div className="flex items-center justify-between gap-2 text-[12px]">
                        <span className="font-semibold text-[var(--text-primary)]">{b.emotion_beat}</span>
                        <span className="text-[11.5px] text-[var(--text-muted)]">
                          {b.shot_scale} · {b.camera_motion}
                        </span>
                      </div>
                      <p className="line-clamp-2 text-[12px] leading-relaxed text-[var(--text-secondary)]">
                        {b.visual_focus}
                      </p>
                    </div>
                  </div>
                );
              })}
            </div>

            {showJson && (
              <pre className="max-h-[360px] overflow-auto rounded-xl border border-[var(--border-subtle)] bg-[#08090c] p-4 font-mono text-[11.5px] leading-relaxed text-[var(--text-secondary)]">
                {JSON.stringify(result.dna, null, 2)}
              </pre>
            )}
          </section>
        </div>
      ) : (
        <div className="rounded-2xl border border-dashed border-[var(--border-strong)] bg-[#0c0d11] px-6 py-12 text-center">
          <Scissors className="mx-auto h-8 w-8 text-[var(--accent)] opacity-80" />
          <div className="mt-3 text-[14.5px] font-medium text-[var(--text-primary)]">
            尚未对本项目执行参考片拆解
          </div>
          <p className="mx-auto mt-1.5 max-w-md text-[12.5px] text-[var(--text-muted)]">
            在上方选择任意已挂载的本地商业广告/对标爆款视频，点击「启动多模态参考片拆解」，系统将自动提取真实硬切点、音频响度、3 秒钩子公式与逐镜帧缩略图。
          </p>
        </div>
      )}
    </div>
  );
}
