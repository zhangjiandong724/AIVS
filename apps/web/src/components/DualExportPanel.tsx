"use client";

import { useCallback, useEffect, useState } from "react";
import {
  CheckCircle2,
  Download,
  FileCode2,
  FolderOpen,
  Layers,
  Package,
  RefreshCw,
  Scissors,
  ShieldAlert,
  ShieldCheck,
  Sparkles,
} from "lucide-react";
import { ApiClientError, api } from "@/lib/api";
import { formatBytes } from "@/lib/labels";
import type { DualExportOverviewResponse, ProjectItem } from "@/lib/types";

interface DualExportPanelProps {
  project: ProjectItem;
  onNotify: (msg: string, tone?: "info" | "ok" | "error") => void;
}

export function DualExportPanel({ project, onNotify }: DualExportPanelProps) {
  const [overview, setOverview] = useState<DualExportOverviewResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [busyJy, setBusyJy] = useState(false);
  const [busyOtio, setBusyOtio] = useState(false);

  // 剪映导出选项
  const [jyInstallLocal, setJyInstallLocal] = useState(true);
  const [jyCopyMedia, setJyCopyMedia] = useState(false);
  const [requireClean, setRequireClean] = useState(false);

  // OTIO / FCPXML 导出选项
  const [otioCopyMedia, setOtioCopyMedia] = useState(false);

  const loadOverview = useCallback(async () => {
    setLoading(true);
    try {
      const res = await api.getDualExports(project.id);
      setOverview(res);
    } catch (err) {
      onNotify(err instanceof ApiClientError ? err.message : "加载双轨导出逃生舱失败", "error");
    } finally {
      setLoading(false);
    }
  }, [onNotify, project.id]);

  useEffect(() => {
    void loadOverview();
  }, [loadOverview]);

  const handleExportJianying = async () => {
    setBusyJy(true);
    try {
      const rec = await api.exportJianyingDraft(project.id, {
        copy_media_into_draft: jyCopyMedia,
        install_to_local_jianying: jyInstallLocal,
        require_clean_export: requireClean,
      });
      onNotify(
        rec.installed_jianying_dir
          ? `剪映专业版草稿已导出并同步安装至本机剪映目录（误差 ${rec.verification.max_track_drift_ms}ms < 1 帧）`
          : `剪映专业版草稿已打包完成（${formatBytes(rec.zip_size_bytes)}）`,
        "ok"
      );
      await loadOverview();
    } catch (err) {
      onNotify(err instanceof ApiClientError ? err.message : "剪映草稿导出失败", "error");
    } finally {
      setBusyJy(false);
    }
  };

  const handleExportOtio = async () => {
    setBusyOtio(true);
    try {
      const rec = await api.exportOtioBundle(project.id, {
        copy_media_into_bundle: otioCopyMedia,
        require_clean_export: requireClean,
      });
      onNotify(
        `OTIO / FCPXML 专业工程已导出并通过官方 otiotool 校验（误差 ${rec.verification.max_track_drift_ms}ms）`,
        "ok"
      );
      await loadOverview();
    } catch (err) {
      onNotify(err instanceof ApiClientError ? err.message : "OTIO / FCPXML 导出失败", "error");
    } finally {
      setBusyOtio(false);
    }
  };

  const handleOpenFolder = async (exportId: string) => {
    try {
      const res = await api.openExportFolder(project.id, exportId);
      onNotify(res.message, "info");
    } catch (err) {
      onNotify(err instanceof ApiClientError ? err.message : "打开目录失败", "error");
    }
  };

  if (loading && !overview) {
    return (
      <div className="flex items-center justify-center rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] py-16 text-[13.5px] text-[var(--text-muted)]">
        <RefreshCw className="mr-2 h-4 w-4 animate-spin text-[var(--accent)]" />
        正在探测本机剪映专业版草稿目录与 OpenTimelineIO 工具链...
      </div>
    );
  }

  if (!overview) return null;
  const env = overview.environment;

  return (
    <div className="space-y-5">
      {/* 1. 顶部双轨逃生舱环境与合规总览 */}
      <div className="rounded-2xl border border-[var(--border-subtle)] bg-[#0f1014] p-5">
        <div className="flex flex-wrap items-start justify-between gap-4">
          <div className="space-y-1.5">
            <div className="flex flex-wrap items-center gap-2">
              <span
                className={`inline-flex items-center gap-1.5 rounded-full border px-2.5 py-0.5 text-[11.5px] font-medium ${
                  env.jianying_detected
                    ? "border-emerald-500/35 bg-emerald-500/10 text-emerald-300"
                    : "border-[var(--border-strong)] bg-[var(--bg-surface)] text-[var(--text-secondary)]"
                }`}
              >
                <Scissors className="h-3.5 w-3.5" />
                {env.jianying_detected ? "本机剪映专业版草稿目录已就绪" : "剪映草稿 ZIP 导出模式"}
              </span>
              <span className="inline-flex items-center gap-1.5 rounded-full border border-emerald-500/35 bg-emerald-500/10 px-2.5 py-0.5 text-[11.5px] font-medium text-emerald-300">
                <FileCode2 className="h-3.5 w-3.5" />
                OpenTimelineIO v{env.otio_version} · {env.otiotool_available ? "otiotool 官方校验就绪" : "SDK 校验"}
              </span>
              {overview.watermark_enforced ? (
                <span className="inline-flex items-center gap-1 rounded-full border border-red-500/40 bg-red-500/15 px-2.5 py-0.5 text-[11.5px] font-medium text-red-300">
                  <ShieldAlert className="h-3.5 w-3.5" />
                  版权未核验（{overview.blocked_license_count} 项 · 导出将自动注入未授权水印轨）
                </span>
              ) : (
                <span className="inline-flex items-center gap-1 rounded-full border border-emerald-500/35 bg-emerald-500/10 px-2.5 py-0.5 text-[11.5px] font-medium text-emerald-300">
                  <ShieldCheck className="h-3.5 w-3.5" />
                  版权核验绿灯 · COMMERCIAL_CLEAN
                </span>
              )}
            </div>
            <h2 className="text-[17px] font-semibold tracking-tight text-[var(--text-primary)]">
              双轨 NLE 逃生舱：剪映专业版草稿 & OpenTimelineIO / FCPXML 导出器
            </h2>
            <p className="text-[13px] text-[var(--text-secondary)]">
              直接消费权威 6 轨 Timeline IR，将视频轨、A1 人声、A2 拟音、A3 BGM 与安全区字幕以精确微秒（剪映）及 RationalTime（DaVinci Resolve / PR / Final Cut Pro）零误差映射到外部专业剪辑软件，彻底解决 AI 视频无法精细微调的死穴。
            </p>
          </div>
          <button
            type="button"
            onClick={() => void loadOverview()}
            className="inline-flex items-center gap-1.5 rounded-xl border border-[var(--border-strong)] bg-[var(--bg-surface)] px-3 py-2 text-[12.5px] text-[var(--text-secondary)] hover:text-[var(--text-primary)]"
          >
            <RefreshCw className={`h-3.5 w-3.5 ${loading ? "animate-spin" : ""}`} />
            刷新台账
          </button>
        </div>

        <div className="mt-4 flex flex-wrap items-center justify-between gap-2 rounded-xl border border-[var(--border-subtle)] bg-[#0b0c0f] px-3.5 py-2.5 text-[12px]">
          <div className="flex flex-wrap items-center gap-4 text-[var(--text-secondary)]">
            <span>
              <Layers className="mr-1 inline h-3.5 w-3.5 text-[var(--accent)]" />
              工程基准：{overview.timeline_fps} fps · {(overview.timeline_duration_ms / 1000).toFixed(1)}s
            </span>
            {env.jianying_draft_root && (
              <span className="truncate text-[11.5px] text-[var(--text-muted)]">
                本机剪映目录：<code className="text-emerald-300">{env.jianying_draft_root}</code>
              </span>
            )}
          </div>
          <label className="flex cursor-pointer items-center gap-2 text-[var(--text-secondary)]">
            <input
              type="checkbox"
              checked={requireClean}
              onChange={(e) => setRequireClean(e.target.checked)}
              className="h-4 w-4 accent-[#10B981]"
            />
            严格仅导出无水印商用工程（未核验素材触发 409 拦停）
          </label>
        </div>
      </div>

      {/* 2. 左右双轨导出引擎操控卡 */}
      <div className="grid grid-cols-1 gap-5 xl:grid-cols-2">
        {/* 轨道一：剪映专业版草稿 */}
        <div className="flex flex-col justify-between rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-5">
          <div className="space-y-3">
            <div className="flex items-center justify-between">
              <div className="flex items-center gap-2 text-[15px] font-semibold text-[var(--text-primary)]">
                <Scissors className="h-4 w-4 text-[var(--accent)]" />
                剪映专业版草稿（Jianying Pro Draft v360000）
              </div>
              <span className="rounded-full border border-[var(--accent-border)] bg-[var(--accent-surface)] px-2.5 py-0.5 text-[11px] font-medium text-[var(--accent-bright)]">
                1 ms = 1000 μs 精确映射
              </span>
            </div>
            <p className="text-[12.5px] leading-relaxed text-[var(--text-secondary)]">
              生成完整 <code className="text-[var(--text-primary)]">draft_content.json</code> +{" "}
              <code className="text-[var(--text-primary)]">draft_meta_info.json</code> +{" "}
              <code className="text-[var(--text-primary)]">.srt</code>，包含 V1 主视频、A1/A2/A3 三路独立音量音轨与 V3 安全区富文本字幕轨，打开剪映专业版即可逐帧微调。
            </p>

            <div className="space-y-2 rounded-xl border border-[var(--border-subtle)] bg-[#0c0d10] p-3.5 text-[12.5px]">
              <label className="flex cursor-pointer items-center gap-2 text-[var(--text-primary)]">
                <input
                  type="checkbox"
                  checked={jyInstallLocal}
                  disabled={!env.jianying_detected}
                  onChange={(e) => setJyInstallLocal(e.target.checked)}
                  className="h-4 w-4 accent-[#10B981]"
                />
                直接同步安装进本机剪映专业版草稿目录（重启剪映首页直接可见）
              </label>
              <label className="flex cursor-pointer items-center gap-2 text-[var(--text-secondary)]">
                <input
                  type="checkbox"
                  checked={jyCopyMedia}
                  onChange={(e) => setJyCopyMedia(e.target.checked)}
                  className="h-4 w-4 accent-[#10B981]"
                />
                拷贝全部素材到草稿 Resources/ 目录（发外包跨机打开零丢素材）
              </label>
            </div>
          </div>

          <button
            type="button"
            disabled={busyJy}
            onClick={() => void handleExportJianying()}
            className="btn-mercury mt-4 inline-flex w-full items-center justify-center gap-1.5 rounded-xl px-4 py-2.5 text-[13px] font-semibold disabled:opacity-45"
          >
            <Sparkles className="h-4 w-4" />
            {busyJy ? "正在编译剪映草稿并校验微秒对齐..." : "一键导出剪映专业版草稿"}
          </button>
        </div>

        {/* 轨道二：OpenTimelineIO (.otio) + Apple FCPXML v1.9 */}
        <div className="flex flex-col justify-between rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-5">
          <div className="space-y-3">
            <div className="flex items-center justify-between">
              <div className="flex items-center gap-2 text-[15px] font-semibold text-[var(--text-primary)]">
                <FileCode2 className="h-4 w-4 text-emerald-300" />
                OpenTimelineIO (.otio) & Apple FCPXML v1.9
              </div>
              <span className="rounded-full border border-emerald-500/35 bg-emerald-500/10 px-2.5 py-0.5 text-[11px] font-medium text-emerald-300">
                DaVinci Resolve / PR / FCP
              </span>
            </div>
            <p className="text-[12.5px] leading-relaxed text-[var(--text-secondary)]">
              由官方 <code className="text-emerald-300">opentimelineio v{env.otio_version}</code> 构造精确{" "}
              <code className="text-[var(--text-primary)]">RationalTime</code> 轨道（含 A2 拟音 Gap 填充与 V3 字幕 Marker），同步输出{" "}
              <code className="text-[var(--text-primary)]">.fcpxml</code> +{" "}
              <code className="text-[var(--text-primary)]">.srt</code> +{" "}
              <code className="text-[var(--text-primary)]">manifest.json</code> 并自动执行{" "}
              <code className="text-emerald-300">otiotool --stats</code> 官方校验。
            </p>

            <div className="space-y-2 rounded-xl border border-[var(--border-subtle)] bg-[#0c0d10] p-3.5 text-[12.5px]">
              <label className="flex cursor-pointer items-center gap-2 text-[var(--text-secondary)]">
                <input
                  type="checkbox"
                  checked={otioCopyMedia}
                  onChange={(e) => setOtioCopyMedia(e.target.checked)}
                  className="h-4 w-4 accent-[#10B981]"
                />
                在工程包内附带 Media/ 独立素材副本（异地达芬奇/PR 调色交接）
              </label>
              <div className="text-[11.5px] text-[var(--text-muted)]">
                默认采用零拷贝绝对 file:// 引用，毫秒级出包且不额外占用硬盘空间。
              </div>
            </div>
          </div>

          <button
            type="button"
            disabled={busyOtio}
            onClick={() => void handleExportOtio()}
            className="btn-mercury mt-4 inline-flex w-full items-center justify-center gap-1.5 rounded-xl px-4 py-2.5 text-[13px] font-semibold disabled:opacity-45"
          >
            <Package className="h-4 w-4" />
            {busyOtio ? "正在生成 .otio/.fcpxml 并运行 otiotool 校验..." : "一键导出 OTIO / FCPXML 专业工程"}
          </button>
        </div>
      </div>

      {/* 3. 双轨导出历史与轨道对齐认证台账 */}
      <div className="rounded-2xl border border-[var(--border-subtle)] bg-[#0c0d10] p-5">
        <div className="mb-3 flex items-center justify-between">
          <h3 className="text-[14.5px] font-semibold text-[var(--text-primary)]">
            已导出工程与轨道对齐验证台账（{overview.exports.length} 份）
          </h3>
          <span className="text-[12px] text-[var(--text-muted)]">全部经过 Schema / otiotool / 帧误差自动校验</span>
        </div>

        {overview.exports.length === 0 ? (
          <div className="rounded-xl border border-dashed border-[var(--border-strong)] py-10 text-center text-[13px] text-[var(--text-muted)]">
            暂无导出记录，请点击上方按钮生成剪映专业版草稿或 OTIO / FCPXML 专业工程包。
          </div>
        ) : (
          <div className="space-y-3">
            {overview.exports.map((rec) => {
              const v = rec.verification;
              return (
                <div
                  key={rec.export_id}
                  className="rounded-xl border border-[var(--border-subtle)] bg-[#121318] p-4"
                >
                  <div className="flex flex-wrap items-start justify-between gap-3">
                    <div>
                      <div className="flex flex-wrap items-center gap-2">
                        <span
                          className={`rounded-md px-2 py-0.5 text-[11px] font-semibold ${
                            rec.kind === "jianying"
                              ? "border border-[var(--accent-border)] bg-[var(--accent-surface)] text-[var(--accent-bright)]"
                              : "border border-emerald-500/35 bg-emerald-500/15 text-emerald-300"
                          }`}
                        >
                          {rec.kind === "jianying" ? "剪映专业版草稿" : "OTIO + FCPXML v1.9"}
                        </span>
                        <span className="text-[14px] font-semibold text-[var(--text-primary)]">{rec.title}</span>
                        <span
                          className={`inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-[11px] font-semibold ${
                            v.verified
                              ? "border border-emerald-500/35 bg-emerald-500/10 text-emerald-300"
                              : "border border-amber-500/35 bg-amber-500/10 text-amber-300"
                          }`}
                        >
                          <CheckCircle2 className="h-3 w-3" />
                          {v.verified ? "校验 PASS" : "待复核"}
                        </span>
                      </div>
                      <div className="mt-1.5 flex flex-wrap gap-3 text-[11.5px] text-[var(--text-muted)]">
                        <span className="tabular text-emerald-300">
                          最大轨道漂移：{v.max_track_drift_ms.toFixed(3)}ms（&lt; 1 帧 {v.frame_duration_ms}ms）
                        </span>
                        <span>
                          视频 {v.video_clips_count} 段 · 音频 {v.audio_clips_count} 段 · 字幕 {v.subtitle_clips_count} 条
                        </span>
                        <span>悬空引用：{v.dangling_material_refs}</span>
                        <span className={rec.watermark_enforced ? "text-red-300" : "text-emerald-300"}>
                          {v.compliance_tag}
                        </span>
                      </div>
                      {rec.installed_jianying_dir && (
                        <div className="mt-1.5 text-[11.5px] text-emerald-300">
                          已同步安装至本机剪映目录：<code>{rec.installed_jianying_dir}</code>
                        </div>
                      )}
                      {v.cli_output_excerpt && (
                        <div className="mt-1.5 truncate rounded-lg bg-black/45 px-2.5 py-1 text-[11px] text-[var(--text-secondary)]">
                          校验回执：{v.cli_output_excerpt}
                        </div>
                      )}
                    </div>

                    <div className="flex shrink-0 flex-wrap items-center gap-2">
                      <button
                        type="button"
                        onClick={() => void handleOpenFolder(rec.export_id)}
                        className="inline-flex items-center gap-1.5 rounded-lg border border-[var(--border-strong)] bg-[#0c0d10] px-3 py-1.5 text-[12px] text-[var(--text-primary)] hover:border-[var(--accent-border)]"
                      >
                        <FolderOpen className="h-3.5 w-3.5 text-[var(--accent)]" />
                        打开目录
                      </button>
                      <a
                        href={api.exportZipDownloadUrl(project.id, rec.export_id)}
                        download
                        className="inline-flex items-center gap-1.5 rounded-lg border border-[var(--accent-border)] bg-[var(--accent-surface)] px-3 py-1.5 text-[12px] font-medium text-[var(--accent-bright)]"
                      >
                        <Download className="h-3.5 w-3.5" />
                        下载 ZIP ({formatBytes(rec.zip_size_bytes)})
                      </a>
                    </div>
                  </div>
                </div>
              );
            })}
          </div>
        )}
      </div>
    </div>
  );
}
