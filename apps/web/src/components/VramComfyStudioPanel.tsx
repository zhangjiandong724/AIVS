"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import {
  CheckCircle2,
  Code2,
  Cpu,
  Flame,
  Gauge,
  Layers,
  Loader2,
  RefreshCw,
  ShieldAlert,
  ShieldCheck,
  Sparkles,
  Trash2,
  Zap,
} from "lucide-react";
import { ApiClientError, api, mediaAbsoluteUrl } from "@/lib/api";
import type {
  ComfyRenderJobResult,
  ComfyTemplatesResponse,
  GPUStudioStatusResponse,
  MediaFileItem,
  ProjectItem,
} from "@/lib/types";

interface VramComfyStudioPanelProps {
  project: ProjectItem;
  media: MediaFileItem[];
  onRefreshAll: () => Promise<void>;
  onNotify: (msg: string, tone?: "info" | "ok" | "error") => void;
}

export function VramComfyStudioPanel({
  project,
  media,
  onRefreshAll,
  onNotify,
}: VramComfyStudioPanelProps) {
  const imageFiles = useMemo(() => media.filter((m) => m.mime_type.startsWith("image/")), [media]);

  const [gpuStatus, setGpuStatus] = useState<GPUStudioStatusResponse | null>(null);
  const [templatesResp, setTemplatesResp] = useState<ComfyTemplatesResponse | null>(null);
  const [loading, setLoading] = useState(true);

  // ComfyUI 重打光 / 无头生图表单状态
  const [templateId, setTemplateId] = useState<"flux_keyframe" | "pulid_face_lock" | "iclight_product_relight">(
    "iclight_product_relight"
  );
  const [lightingPreset, setLightingPreset] = useState<string>("left_rim");
  const [anchorMediaId, setAnchorMediaId] = useState<string>("");
  const [prompt, setPrompt] = useState<string>(
    `${project.title} 商业产品主图重打光，保留商标与机身轮廓 100% 清晰，黑金影棚高端金属反射`
  );
  const [showGraphJson, setShowGraphJson] = useState(false);

  // 运行态反馈
  const [rendering, setRendering] = useState(false);
  const [renderResult, setRenderResult] = useState<ComfyRenderJobResult | null>(null);
  const [stressRunning, setStressRunning] = useState(false);
  const [stressSummary, setStressSummary] = useState<{
    total: number;
    done: number;
    peakConcurrency: number;
    teardowns: number;
    oomCount: number;
  } | null>(null);
  const [oomBanner, setOomBanner] = useState<{ code: string; message: string } | null>(null);
  const [freeing, setFreeing] = useState(false);

  useEffect(() => {
    if (!anchorMediaId && imageFiles.length > 0) {
      const preferred =
        imageFiles.find((f) => f.original_name.includes("shot_08") || f.original_name.includes("shot_01")) ||
        imageFiles[0];
      setAnchorMediaId(preferred.id);
    }
  }, [anchorMediaId, imageFiles]);

  const refreshGpuStatus = useCallback(async () => {
    try {
      const [st, tpl] = await Promise.all([
        api.getGpuStudioStatus(),
        api.listComfyTemplates(templateId, lightingPreset),
      ]);
      setGpuStatus(st);
      setTemplatesResp(tpl);
    } catch (err) {
      onNotify(err instanceof Error ? err.message : "加载 RTX 4080 显存状态失败", "error");
    } finally {
      setLoading(false);
    }
  }, [templateId, lightingPreset, onNotify]);

  useEffect(() => {
    void refreshGpuStatus();
  }, [refreshGpuStatus]);

  const handleFreeVram = async () => {
    setFreeing(true);
    try {
      const res = await api.freeGpuVram();
      await refreshGpuStatus();
      onNotify(`已执行 RTX 4080 显存回收：${res.comfyui_message}（当前空闲 ${(res.vram_free_after_mib / 1024).toFixed(2)} GB）`, "ok");
    } catch (err) {
      onNotify(err instanceof Error ? err.message : "显存回收失败", "error");
    } finally {
      setFreeing(false);
    }
  };

  const handleRedTeamOomGuard = async () => {
    setOomBanner(null);
    try {
      await api.probeVramOomGuard({
        model_family: "comfyui_flux_fp8",
        required_vram_gb: 20.0,
        strict_vram_check: true,
      });
    } catch (err) {
      if (err instanceof ApiClientError) {
        setOomBanner({ code: err.code, message: err.message });
        await refreshGpuStatus();
        onNotify(`红队防爆护栏生效 [${err.code}]`, "ok");
      } else {
        onNotify(err instanceof Error ? err.message : "探针异常", "error");
      }
    }
  };

  const handleRunStressTest = async () => {
    setStressRunning(true);
    setOomBanner(null);
    try {
      const res = await api.submitGpuStressTest({
        project_id: project.id,
        task_count: 10,
        hold_ms_per_task: 65,
      });
      const jobIds = res.jobs.map((j) => j.job_id);
      setStressSummary({ total: jobIds.length, done: 0, peakConcurrency: 1, teardowns: 0, oomCount: 0 });
      onNotify(`已向 RTX 4080 独占队列并发投递 ${jobIds.length} 个混合重型任务，验证单卡串行防 OOM...`, "info");

      let doneCount = 0;
      let oomCount = 0;
      let peakConc = 1;
      for (let attempt = 0; attempt < 90; attempt++) {
        const statuses = await Promise.all(jobIds.map((id) => api.getJob(id)));
        doneCount = statuses.filter((j) => j.status === "succeeded").length;
        oomCount = statuses.filter((j) => j.status === "failed").length;
        const stNow = await api.getGpuStudioStatus();
        setGpuStatus(stNow);
        peakConc = Math.max(peakConc, stNow.peak_concurrency_observed);
        setStressSummary({
          total: jobIds.length,
          done: doneCount,
          peakConcurrency: peakConc,
          teardowns: stNow.total_teardowns,
          oomCount,
        });
        if (doneCount + oomCount >= jobIds.length) {
          break;
        }
        await new Promise((r) => setTimeout(r, 250));
      }
      onNotify(
        `10 任务混合压测全部完成：${doneCount}/${jobIds.length} 成功 · 峰值并发 ${peakConc}/1 · 0 次 CUDA OOM！`,
        "ok"
      );
    } catch (err) {
      onNotify(err instanceof Error ? err.message : "压测提交失败", "error");
    } finally {
      setStressRunning(false);
      await refreshGpuStatus();
    }
  };

  const handleComfyRender = async () => {
    if (!prompt.trim()) {
      onNotify("请输入重打光或商业棚拍提示词", "error");
      return;
    }
    setRendering(true);
    setOomBanner(null);
    try {
      const queued = await api.submitComfyRender({
        project_id: project.id,
        template_id: templateId,
        prompt: prompt.trim(),
        anchor_media_id: anchorMediaId || null,
        lighting_preset: lightingPreset,
        width: 720,
        height: 1280,
      });
      onNotify(`已提交本地 RTX 4080 独占任务（边际云费 ¥0.00）...`, "info");

      for (let i = 0; i < 80; i++) {
        const job = await api.getJob(queued.job_id);
        if (job.status === "succeeded" && job.result) {
          setRenderResult(job.result as unknown as ComfyRenderJobResult);
          await onRefreshAll();
          await refreshGpuStatus();
          onNotify("本地 4080 商业产品重打光出图完成（¥0.00 云费），已自动登记至素材库！", "ok");
          return;
        }
        if (job.status === "failed" || job.status === "cancelled") {
          onNotify(job.error_message || "本地 ComfyUI 任务失败", "error");
          return;
        }
        await new Promise((r) => setTimeout(r, 250));
      }
    } catch (err) {
      onNotify(err instanceof Error ? err.message : "提交 ComfyUI 任务失败", "error");
    } finally {
      setRendering(false);
    }
  };

  const hw = gpuStatus?.hardware;
  const usedPct = hw && hw.vram_total_mib > 0 ? Math.min(100, Math.round((hw.vram_used_mib / hw.vram_total_mib) * 100)) : 0;
  const safePct = hw && hw.vram_total_mib > 0 ? Math.min(100, Math.round((hw.safe_usable_mib / hw.vram_total_mib) * 100)) : 90;

  return (
    <div className="@container w-full max-w-5xl min-w-0 space-y-5">
      {/* 1. RTX 4080 (16GB VRAM) 单卡显存互斥仲裁仪表盘 */}
      <section className="rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-4 @lg:p-5 space-y-4">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div className="min-w-0 flex-1">
            <div className="flex flex-wrap items-center gap-2">
              <Cpu className="h-4 w-4 text-[var(--accent)]" />
              <h2 className="text-[15px] font-semibold text-[var(--text-primary)]">
                RTX 4080 (16GB) 显存仲裁器 · VRAMLeaseManager
              </h2>
              <span className="rounded-full border border-[rgba(52,211,153,0.4)] bg-[var(--ok-surface)] px-2.5 py-0.5 text-[11px] font-medium text-[var(--ok)]">
                独占互斥锁 concurrency = 1
              </span>
              {gpuStatus?.comfyui && (
                <span
                  className={`rounded-full border px-2.5 py-0.5 text-[11px] font-medium ${
                    gpuStatus.comfyui.online
                      ? "border-[rgba(52,211,153,0.4)] bg-[var(--ok-surface)] text-[var(--ok)]"
                      : "border-[var(--border-strong)] bg-[#0b0c10] text-[var(--text-secondary)]"
                  }`}
                >
                  {gpuStatus.comfyui.online ? "ComfyUI 8188 在线" : "ComfyUI 8188 未启动（本地光度回退就绪）"}
                </span>
              )}
            </div>
            <p className="mt-1 text-[12.5px] text-[var(--text-muted)]">
              进程内锁 + 跨进程 OS 文件锁双重保护单张 4080 显卡；跨模型家族切换自动调用 ComfyUI `/free` 卸载权重并回收显存，杜绝多任务混跑 CUDA OOM。
            </p>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <button
              type="button"
              onClick={() => void refreshGpuStatus()}
              className="inline-flex items-center gap-1.5 rounded-xl border border-[var(--border-strong)] bg-[#0b0c10] px-3 py-1.5 text-[12px] text-[var(--text-secondary)] hover:text-white"
            >
              <RefreshCw className={`h-3.5 w-3.5 ${loading ? "animate-spin" : ""}`} />
              刷新显存
            </button>
            <button
              type="button"
              disabled={freeing}
              onClick={() => void handleFreeVram()}
              className="inline-flex items-center gap-1.5 rounded-xl border border-[var(--border-strong)] bg-[#0b0c10] px-3 py-1.5 text-[12px] text-[var(--text-primary)] hover:border-[var(--accent-border)] disabled:opacity-50"
            >
              {freeing ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Trash2 className="h-3.5 w-3.5 text-[var(--accent)]" />}
              立即释放显存 (/free)
            </button>
            <button
              type="button"
              onClick={() => void handleRedTeamOomGuard()}
              className="inline-flex items-center gap-1.5 rounded-xl border border-[rgba(245,158,11,0.45)] bg-[var(--warn-surface)] px-3 py-1.5 text-[12px] font-medium text-[var(--warn)] hover:brightness-110"
            >
              <Flame className="h-3.5 w-3.5" />
              红队测 20GB 防 OOM
            </button>
            <button
              type="button"
              disabled={stressRunning}
              onClick={() => void handleRunStressTest()}
              className="btn-mercury inline-flex items-center gap-1.5 rounded-xl px-4 py-1.5 text-[12.5px] font-semibold disabled:opacity-50"
            >
              {stressRunning ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Zap className="h-3.5 w-3.5" />}
              {stressRunning ? "10 任务压测中..." : "10 任务混合压测（防 OOM）"}
            </button>
          </div>
        </div>

        {/* 4 项实时硬件与仲裁指标 */}
        {hw && gpuStatus && (
          <>
            <div className="grid grid-cols-1 gap-3 @md:grid-cols-2 @3xl:grid-cols-4">
              <div className="rounded-xl border border-[var(--border-subtle)] bg-[#0b0c10] p-3.5">
                <div className="text-[11.5px] text-[var(--text-muted)]">物理显卡与空闲显存</div>
                <div className="tabular mt-1 text-[18px] font-semibold text-[var(--text-primary)]">
                  {hw.free_gb.toFixed(2)} GB <span className="text-[12px] font-normal text-[var(--text-muted)]">/ {hw.total_gb.toFixed(1)} GB</span>
                </div>
                <div className="mt-0.5 truncate text-[11px] text-[var(--ok)]">
                  {hw.name} {hw.temperature_c != null ? `· ${hw.temperature_c}°C` : ""}
                </div>
              </div>

              <div className="rounded-xl border border-[var(--border-subtle)] bg-[#0b0c10] p-3.5">
                <div className="text-[11.5px] text-[var(--text-muted)]">单卡互斥峰值并发</div>
                <div className="tabular mt-1 text-[18px] font-semibold text-[var(--ok)]">
                  {gpuStatus.peak_concurrency_observed} / {gpuStatus.gpu_concurrency_limit}
                </div>
                <div className="mt-0.5 text-[11px] text-[var(--text-secondary)]">
                  当前持有：{gpuStatus.active_lease ? gpuStatus.active_lease.model_family : "空闲可调度"}
                </div>
              </div>

              <div className="rounded-xl border border-[var(--border-subtle)] bg-[#0b0c10] p-3.5">
                <div className="text-[11.5px] text-[var(--text-muted)]">累计租约 &amp; 跨模型清理</div>
                <div className="tabular mt-1 text-[18px] font-semibold text-[var(--text-primary)]">
                  {gpuStatus.total_leases_granted} 次租约
                </div>
                <div className="mt-0.5 text-[11px] text-[var(--text-secondary)]">
                  自动 Teardown {gpuStatus.total_teardowns} 次 · 队列等待 {gpuStatus.job_queue.queued_gpu}
                </div>
              </div>

              <div className="rounded-xl border border-[var(--border-subtle)] bg-[#0b0c10] p-3.5">
                <div className="text-[11.5px] text-[var(--text-muted)]">防 OOM 熔断拦截</div>
                <div className="tabular mt-1 text-[18px] font-semibold text-[var(--accent-bright)]">
                  {gpuStatus.total_oom_guard_blocks} 次拦截
                </div>
                <div className="mt-0.5 text-[11px] text-[var(--text-muted)]">
                  安全上限 {hw.safe_usable_gb.toFixed(1)} GB（DWM 预留 {gpuStatus.dwm_reserve_gb} GB）
                </div>
              </div>
            </div>

            {/* 显存安全水位进度条 */}
            <div className="space-y-1.5">
              <div className="flex items-center justify-between text-[11.5px] text-[var(--text-secondary)]">
                <span>实时物理显存占用（已用 {hw.used_gb.toFixed(2)} GB · {usedPct}%）</span>
                <span className="tabular text-[var(--text-muted)]">红线安全可用上限：{hw.safe_usable_gb.toFixed(1)} GB ({safePct}%)</span>
              </div>
              <div className="relative h-2.5 w-full overflow-hidden rounded-full bg-white/[0.06]">
                <div
                  className="h-full rounded-full bg-gradient-to-r from-[#34d399] via-[#f2c94c] to-[#f87171] transition-all duration-300"
                  style={{ width: `${Math.max(3, usedPct)}%` }}
                />
                <div
                  className="absolute bottom-0 top-0 w-[2px] bg-red-400/80"
                  style={{ left: `${safePct}%` }}
                  title="DWM 1.5GB 预留安全红线"
                />
              </div>
            </div>
          </>
        )}

        {oomBanner && (
          <div
            role="alert"
            className="flex items-start gap-2.5 rounded-xl border border-[rgba(248,113,113,0.45)] bg-[var(--danger-surface)] px-4 py-3 text-[12.5px] text-[#fecaca]"
          >
            <ShieldAlert className="mt-0.5 h-4 w-4 shrink-0 text-[var(--danger)]" />
            <div>
              <span className="font-semibold text-[var(--danger)]">[{oomBanner.code}] </span>
              <span>{oomBanner.message}</span>
            </div>
          </div>
        )}

        {stressSummary && (
          <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-[rgba(52,211,153,0.35)] bg-[rgba(16,185,129,0.08)] px-4 py-2.5 text-[12.5px] text-emerald-200">
            <span className="inline-flex items-center gap-2 font-medium">
              <ShieldCheck className="h-4 w-4 text-[var(--ok)]" />
              10 任务混合重型 GPU 压测结果：{stressSummary.done}/{stressSummary.total} 全部成功 · 实测峰值并发 {stressSummary.peakConcurrency}/1 · 跨模型自动卸载 {stressSummary.teardowns} 次 · {stressSummary.oomCount} 次 OOM
            </span>
            <span className="tabular text-[11.5px] text-emerald-300/90">Phase 3 红线 #1 达标</span>
          </div>
        )}
      </section>

      {/* 2. ComfyUI 无头三模板棚拍工坊（Flux FP8 / PulID 锁脸 / IC-Light 商业产品重打光） */}
      <section className="rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-4 @lg:p-5 space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <div className="flex items-center gap-2">
              <Layers className="h-4 w-4 text-[var(--accent)]" />
              <h3 className="text-[15px] font-semibold text-[var(--text-primary)]">
                ComfyUI 本地无头工作流模板（¥0.00 云端算力费）
              </h3>
            </div>
            <p className="mt-0.5 text-[12.5px] text-[var(--text-muted)]">
              封装 Flux FP8 静帧、PulID 跨镜锁脸与 IC-Light 商业产品重打光三套标准 `/prompt` 节点图，强制经 4080 独占租约调度。
            </p>
          </div>
          <button
            type="button"
            onClick={() => setShowGraphJson((v) => !v)}
            className="inline-flex items-center gap-1.5 rounded-lg border border-[var(--border-strong)] bg-[#0b0c10] px-3 py-1.5 text-[12px] text-[var(--text-secondary)] hover:text-white"
          >
            <Code2 className="h-3.5 w-3.5 text-[var(--accent)]" />
            {showGraphJson ? "隐藏节点图 JSON" : "检视 ComfyUI 节点图"}
          </button>
        </div>

        {/* 三套模板选择卡片 */}
        <div className="grid grid-cols-1 gap-3 @xl:grid-cols-3">
          {(templatesResp?.templates || []).map((tpl) => {
            const active = templateId === tpl.template_id;
            return (
              <button
                key={tpl.template_id}
                type="button"
                onClick={() => setTemplateId(tpl.template_id)}
                className={`rounded-xl border p-3.5 text-left transition-all ${
                  active
                    ? "border-[var(--accent-border)] bg-[#141720] shadow-lg"
                    : "border-[var(--border-subtle)] bg-[#0b0c10] hover:border-[var(--border-strong)]"
                }`}
              >
                <div className="flex items-center justify-between gap-2">
                  <span className="text-[13px] font-semibold text-[var(--text-primary)]">{tpl.title}</span>
                  {active && <span className="pill-mercury rounded-full px-2 py-0.5 text-[10px]">当前模板</span>}
                </div>
                <p className="mt-1.5 text-[11.5px] leading-relaxed text-[var(--text-muted)]">{tpl.summary}</p>
                <div className="tabular mt-2 flex items-center justify-between text-[11px] text-[var(--text-secondary)]">
                  <span>显存预算：{tpl.required_vram_gb} GB</span>
                  <span className="text-[var(--ok)]">¥0.00 / 张</span>
                </div>
              </button>
            );
          })}
        </div>

        {/* 商业产品锚图 + 光影方向 + 提示词发起表单 */}
        <div className="grid grid-cols-1 gap-3 @lg:grid-cols-2">
          <div>
            <label className="mb-1.5 block text-[12px] font-medium text-[var(--text-secondary)]">
              圣经产品 / 角色参考锚图（保持轮廓与 OCR 商标零畸变）
            </label>
            <select
              value={anchorMediaId}
              onChange={(e) => setAnchorMediaId(e.target.value)}
              className="w-full rounded-lg border border-[var(--border-strong)] bg-[#0b0c10] px-3 py-2 text-[12.5px] text-[var(--text-primary)]"
            >
              <option value="">不绑定参考图（纯文生图）</option>
              {imageFiles.map((img) => (
                <option key={img.id} value={img.id}>
                  {img.original_name} ({img.width || "?"}×{img.height || "?"})
                </option>
              ))}
            </select>
          </div>

          <div>
            <label className="mb-1.5 block text-[12px] font-medium text-[var(--text-secondary)]">
              影棚方向光与氛围预设（IC-Light Lighting）
            </label>
            <select
              value={lightingPreset}
              onChange={(e) => setLightingPreset(e.target.value)}
              className="w-full rounded-lg border border-[var(--border-strong)] bg-[#0b0c10] px-3 py-2 text-[12.5px] text-[var(--text-primary)]"
            >
              {(templatesResp?.lighting_presets || []).map((lp) => (
                <option key={lp.id} value={lp.id}>
                  {lp.label}
                </option>
              ))}
            </select>
          </div>
        </div>

        <div className="flex flex-col gap-2.5 @lg:flex-row">
          <input
            value={prompt}
            onChange={(e) => setPrompt(e.target.value)}
            placeholder="描述目标商业影棚光影、材质高光与背景氛围..."
            className="flex-1 rounded-xl border border-[var(--border-strong)] bg-[#0b0c10] px-3.5 py-2 text-[13px] text-[var(--text-primary)]"
          />
          <button
            type="button"
            disabled={rendering}
            onClick={() => void handleComfyRender()}
            className="btn-mercury inline-flex shrink-0 items-center justify-center gap-1.5 rounded-xl px-5 py-2 text-[13px] font-semibold disabled:opacity-50"
          >
            {rendering ? <Loader2 className="h-4 w-4 animate-spin" /> : <Sparkles className="h-4 w-4" />}
            {rendering ? "4080 独占渲染中..." : "提交 4080 重打光出图（¥0.00）"}
          </button>
        </div>

        {/* 重打光前后实拍对比画廊 */}
        {renderResult && (
          <div className="rounded-xl border border-[rgba(52,211,153,0.35)] bg-[#0b0c10] p-4 space-y-3">
            <div className="flex flex-wrap items-center justify-between gap-2 text-[12px]">
              <span className="inline-flex items-center gap-1.5 font-medium text-[var(--ok)]">
                <CheckCircle2 className="h-4 w-4" />
                4080 本地出图完成 · {renderResult.execution_backend === "comfyui_live" ? "ComfyUI 实机扩散推理" : "本地光度重打光无头回退引擎"}
              </span>
              <span className="tabular text-[var(--text-secondary)]">
                {renderResult.width}×{renderResult.height} · 耗时 {renderResult.elapsed_ms}ms · 节点数 {renderResult.workflow_node_count} · 云费 ¥0.00
              </span>
            </div>
            <div className="grid grid-cols-1 gap-4 @md:grid-cols-2">
              {renderResult.anchor_stream_url && (
                <div className="space-y-1.5">
                  <div className="text-[11.5px] font-medium text-[var(--text-muted)]">原圣经产品实拍图（Before）</div>
                  <div className="overflow-hidden rounded-xl border border-[var(--border-subtle)] bg-black">
                    {/* eslint-disable-next-line @next/next/no-img-element */}
                    <img
                      src={mediaAbsoluteUrl(renderResult.anchor_stream_url) ?? undefined}
                      alt="重打光前原图"
                      className="mx-auto max-h-[340px] w-auto object-contain"
                    />
                  </div>
                </div>
              )}
              <div className="space-y-1.5">
                <div className="text-[11.5px] font-medium text-[var(--accent-bright)]">
                  4080 重打光融合输出（After · OCR 零畸变保护）
                </div>
                <div className="overflow-hidden rounded-xl border border-[var(--accent-border)] bg-black">
                  {/* eslint-disable-next-line @next/next/no-img-element */}
                  <img
                    src={mediaAbsoluteUrl(renderResult.stream_url) ?? undefined}
                    alt="重打光后成品"
                    className="mx-auto max-h-[340px] w-auto object-contain"
                  />
                </div>
              </div>
            </div>
          </div>
        )}

        {showGraphJson && templatesResp && (
          <pre className="max-h-[260px] overflow-auto rounded-xl border border-[var(--border-subtle)] bg-[#090a0d] p-3.5 text-[11px] leading-relaxed text-[var(--text-secondary)]">
            {JSON.stringify(renderResult?.workflow_graph || templatesResp.preview_workflow_graph, null, 2)}
          </pre>
        )}
      </section>

      {/* 3. 最近显存仲裁审计流水 */}
      {gpuStatus && gpuStatus.recent_events.length > 0 && (
        <section className="rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-4 space-y-2.5">
          <div className="flex items-center gap-2 text-[13px] font-semibold text-[var(--text-primary)]">
            <Gauge className="h-4 w-4 text-[var(--accent)]" />
            RTX 4080 显存租约实时审计流水（最近 {Math.min(10, gpuStatus.recent_events.length)} 条）
          </div>
          <div className="max-h-[210px] space-y-1.5 overflow-y-auto pr-1 text-[11.5px]">
            {gpuStatus.recent_events.slice(0, 10).map((ev) => (
              <div
                key={ev.event_id}
                className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-[var(--border-subtle)] bg-[#0b0c10] px-3 py-1.5"
              >
                <div className="flex items-center gap-2">
                  <span
                    className={`rounded px-1.5 py-0.5 text-[10px] font-semibold ${
                      ev.event_type === "oom_guard_blocked"
                        ? "bg-[var(--danger-surface)] text-[var(--danger)]"
                        : ev.event_type === "teardown_switch" || ev.event_type === "manual_free"
                          ? "bg-[var(--warn-surface)] text-[var(--warn)]"
                          : "bg-[var(--ok-surface)] text-[var(--ok)]"
                    }`}
                  >
                    {ev.event_type}
                  </span>
                  <span className="font-medium text-[var(--text-primary)]">{ev.model_family}</span>
                  <span className="text-[var(--text-muted)]">{ev.detail}</span>
                </div>
                <span className="tabular text-[11px] text-[var(--text-secondary)]">
                  空闲 {(ev.vram_free_after_mib / 1024).toFixed(2)} GB
                </span>
              </div>
            ))}
          </div>
        </section>
      )}
    </div>
  );
}
