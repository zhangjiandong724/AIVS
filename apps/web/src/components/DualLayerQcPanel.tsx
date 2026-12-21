"use client";

import { useCallback, useEffect, useState } from "react";
import {
  AlertTriangle,
  CheckCircle2,
  Eye,
  Film,
  Loader2,
  RefreshCw,
  ShieldAlert,
  ShieldCheck,
  Sparkles,
  Volume2,
  Wrench,
} from "lucide-react";
import { ApiClientError, api } from "@/lib/api";
import type {
  ProjectItem,
  QCIssueItem,
  QCOverviewResponse,
  QCReworkActionType,
  ShotQCScoreCardItem,
} from "@/lib/types";

interface DualLayerQcPanelProps {
  project: ProjectItem;
  onJumpToVideoFactory?: () => void;
  onNotify: (msg: string, tone?: "ok" | "info" | "error") => void;
}

const ACTION_LABELS: Record<QCReworkActionType, string> = {
  regenerate_shot_takes: "一键单镜局部重抽",
  fix_subtitle_safe_zone: "一键安全区归位",
  remix_three_track_audio: "一键三轨响度重混",
  rerender_master: "重新渲染母版",
  verify_media_license: "核验素材版权",
};

const LAYER_LABELS: Record<string, string> = {
  hard_probe: "硬检 · FFprobe 黑帧/冻帧",
  hard_safe_zone: "硬检 · 平台安全区碰撞",
  hard_audio: "硬检 · EBU R128 响度",
  hard_ocr_sharpness: "硬检 · 产品文字与锐度",
  hard_compliance: "硬检 · 版权合规门禁",
  soft_vlm_anchor: "软检 · VLM 圣经锚图裁判",
};

export function DualLayerQcPanel({
  project,
  onJumpToVideoFactory,
  onNotify,
}: DualLayerQcPanelProps) {
  const [overview, setOverview] = useState<QCOverviewResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [running, setRunning] = useState(false);
  const [reworkingKey, setReworkingKey] = useState<string | null>(null);

  const loadOverview = useCallback(async () => {
    try {
      const data = await api.getQcOverview(project.id);
      setOverview(data);
    } catch (e) {
      const msg = e instanceof ApiClientError ? e.message : "加载双层自动 QC 质检台账失败";
      onNotify(msg, "error");
    } finally {
      setLoading(false);
    }
  }, [project.id, onNotify]);

  useEffect(() => {
    void loadOverview();
  }, [loadOverview]);

  async function handleRunQc() {
    setRunning(true);
    try {
      const rep = await api.runDualLayerQc(project.id, { refresh_timeline_if_missing: true });
      await loadOverview();
      if (rep.overall_passed) {
        onNotify(
          `双层自动 QC 全绿通过（综合 ${rep.overall_score} 分 · ${rep.passed_shots}/${rep.total_shots} 镜达标 · 耗时 ${rep.elapsed_ms}ms）`,
          "ok"
        );
      } else {
        onNotify(
          `质检门禁拦截：发现 ${rep.critical_count} 项严重缺陷 / ${rep.failed_shots} 个问题镜头，请执行单镜一键局部返工！`,
          "error"
        );
      }
    } catch (e) {
      const msg = e instanceof ApiClientError ? e.message : "执行双层自动 QC 失败";
      onNotify(msg, "error");
    } finally {
      setRunning(false);
    }
  }

  async function handleIssueRework(issue: QCIssueItem) {
    if (!overview?.latest_report) return;
    setReworkingKey(issue.issue_id);
    try {
      const task = await api.executeQcRework(project.id, {
        report_id: overview.latest_report.report_id,
        issue_id: issue.issue_id,
        shot_id: issue.shot_id ?? undefined,
        action: issue.recommended_action,
        dispatch_live_job: true,
      });
      onNotify(task.summary, "ok");
      if (issue.recommended_action === "fix_subtitle_safe_zone") {
        // 字幕原地归位后自动复检刷新绿灯状态
        await api.runDualLayerQc(project.id, { refresh_timeline_if_missing: true });
      }
      await loadOverview();
    } catch (e) {
      const msg = e instanceof ApiClientError ? e.message : "触发局部返工补丁失败";
      onNotify(msg, "error");
    } finally {
      setReworkingKey(null);
    }
  }

  async function handleShotDirectRework(shot: ShotQCScoreCardItem) {
    if (!overview?.latest_report || !shot.shot_id) return;
    setReworkingKey(shot.shot_id);
    try {
      const task = await api.executeQcRework(project.id, {
        report_id: overview.latest_report.report_id,
        shot_id: shot.shot_id,
        action: "regenerate_shot_takes",
        dispatch_live_job: true,
      });
      onNotify(task.summary, "ok");
      await loadOverview();
    } catch (e) {
      const msg = e instanceof ApiClientError ? e.message : "派发单镜局部返工失败";
      onNotify(msg, "error");
    } finally {
      setReworkingKey(null);
    }
  }

  if (loading) {
    return (
      <div className="flex items-center gap-2 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-6 text-[13.5px] text-[var(--text-secondary)]">
        <Loader2 className="h-4 w-4 animate-spin text-[var(--accent)]" />
        正在加载双层自动质检门禁（Hard FFprobe + OCR + Safe Zone + VLM Judge）…
      </div>
    );
  }

  const report = overview?.latest_report ?? null;

  return (
    <div className="max-w-5xl space-y-5">
      {/* 顶栏总览卡 */}
      <div className="rounded-2xl border border-[var(--border-subtle)] bg-[#101216] p-5">
        <div className="flex flex-wrap items-start justify-between gap-4">
          <div className="space-y-1.5">
            <div className="flex flex-wrap items-center gap-2">
              <span className="inline-flex items-center gap-1.5 rounded-full border border-emerald-500/35 bg-emerald-500/10 px-2.5 py-0.5 text-[11.5px] font-medium text-emerald-300">
                <ShieldCheck className="h-3.5 w-3.5" />
                硬检 + VLM 软检双层门禁
              </span>
              <span className="inline-flex items-center gap-1 rounded-full border border-[var(--border-strong)] bg-white/[0.03] px-2.5 py-0.5 text-[11.5px] text-[var(--text-secondary)]">
                目标平台安全区：{overview?.platform_label || project.target_platform}
              </span>
              {report && (
                <span
                  className={`inline-flex items-center gap-1 rounded-full border px-2.5 py-0.5 text-[11.5px] font-semibold ${
                    report.overall_passed
                      ? "border-emerald-500/40 bg-emerald-500/12 text-emerald-300"
                      : "border-rose-500/45 bg-rose-500/12 text-rose-300"
                  }`}
                >
                  {report.overall_passed ? (
                    <>
                      <CheckCircle2 className="h-3.5 w-3.5" />
                      成片质检放行 · PASS
                    </>
                  ) : (
                    <>
                      <ShieldAlert className="h-3.5 w-3.5" />
                      门禁拦截 · {report.critical_count} 项严重缺陷
                    </>
                  )}
                </span>
              )}
            </div>
            <h3 className="text-[17px] font-semibold tracking-tight text-[var(--text-primary)]">
              双层自动质检门禁（Hard QC + VLM 裁判）与单镜精准返工
            </h3>
            <p className="max-w-2xl text-[13px] leading-relaxed text-[var(--text-secondary)]">
              自动逐镜扫描 FFmpeg 黑帧/静帧、广播响度（-14 ± 1.0 LUFS / ≤ -1.0 dBTP）、平台字幕遮挡禁区、产品文字锐度畸变，并比对锁定圣经锚图输出分镜打分与
              Shot-Level 一键局部返工补丁，彻底杜绝翻车成片流向客户。
            </p>
          </div>

          <div className="flex flex-wrap items-center gap-2.5">
            <button
              type="button"
              onClick={() => void loadOverview()}
              disabled={running}
              className="inline-flex items-center gap-1.5 rounded-lg border border-[var(--border-strong)] bg-[#14161c] px-3 py-2 text-[12.5px] text-[var(--text-secondary)] hover:text-[var(--text-primary)]"
            >
              <RefreshCw className="h-3.5 w-3.5" />
              刷新
            </button>
            <button
              type="button"
              disabled={running}
              onClick={() => void handleRunQc()}
              className="btn-mercury inline-flex items-center gap-2 rounded-xl px-4 py-2 text-[13px] font-semibold disabled:opacity-60"
            >
              {running ? (
                <Loader2 className="h-4 w-4 animate-spin" />
              ) : (
                <Sparkles className="h-4 w-4" />
              )}
              {running ? "正在逐镜物理质检…" : "运行双层自动质检 (Hard + VLM)"}
            </button>
          </div>
        </div>

        {/* 量化指标栏 + 翡翠绿进度条 */}
        {report && (
          <div className="mt-5 grid grid-cols-2 gap-3 border-t border-[var(--border-subtle)] pt-4 md:grid-cols-4">
            <div className="rounded-xl border border-[var(--border-subtle)] bg-[#0c0d11] p-3.5">
              <div className="text-[11.5px] text-[var(--text-muted)]">综合质检评分</div>
              <div className="mt-1 flex items-baseline gap-1.5">
                <span
                  className={`tabular text-[22px] font-bold ${
                    report.overall_passed ? "text-emerald-300" : "text-rose-300"
                  }`}
                >
                  {report.overall_score.toFixed(1)}
                </span>
                <span className="text-[12px] text-[var(--text-muted)]">/ 100</span>
              </div>
              <div className="mt-2 h-1.5 w-full overflow-hidden rounded-full bg-white/[0.08]">
                <div
                  className="h-full rounded-full transition-all"
                  style={{
                    width: `${Math.min(100, Math.max(4, report.overall_score))}%`,
                    background: report.overall_passed
                      ? "linear-gradient(90deg, #10B981, #34D399)"
                      : "linear-gradient(90deg, #F43F5E, #FB7185)",
                  }}
                />
              </div>
            </div>

            <div className="rounded-xl border border-[var(--border-subtle)] bg-[#0c0d11] p-3.5">
              <div className="text-[11.5px] text-[var(--text-muted)]">逐镜健康度</div>
              <div className="mt-1 flex items-baseline gap-1.5">
                <span className="tabular text-[22px] font-bold text-emerald-300">
                  {report.passed_shots}
                </span>
                <span className="tabular text-[13px] text-[var(--text-secondary)]">
                  / {report.total_shots} 镜通过
                </span>
              </div>
              <div className="mt-1.5 text-[11.5px] text-[var(--text-muted)]">
                告警 {report.warn_shots} 镜 · 拦截 {report.failed_shots} 镜
              </div>
            </div>

            <div className="rounded-xl border border-[var(--border-subtle)] bg-[#0c0d11] p-3.5">
              <div className="flex items-center gap-1 text-[11.5px] text-[var(--text-muted)]">
                <Volume2 className="h-3.5 w-3.5 text-emerald-400" />
                广播响度与削波
              </div>
              <div className="mt-1 tabular text-[16px] font-semibold text-[var(--text-primary)]">
                {report.audio_summary.integrated_lufs !== null
                  ? `${report.audio_summary.integrated_lufs.toFixed(2)} LUFS`
                  : "待测"}
              </div>
              <div className="mt-1 text-[11.5px] text-[var(--text-secondary)]">
                TP:{" "}
                <span
                  className={
                    report.audio_summary.true_peak_within_spec
                      ? "text-emerald-300"
                      : "text-rose-300"
                  }
                >
                  {report.audio_summary.true_peak_dbtp !== null
                    ? `${report.audio_summary.true_peak_dbtp.toFixed(2)} dBTP`
                    : "--"}
                </span>{" "}
                · {report.audio_summary.passed ? "达标" : "需校准"}
              </div>
            </div>

            <div className="rounded-xl border border-[var(--border-subtle)] bg-[#0c0d11] p-3.5">
              <div className="flex items-center gap-1 text-[11.5px] text-[var(--text-muted)]">
                <Eye className="h-3.5 w-3.5 text-[var(--accent)]" />
                VLM 圣经锚图一致度
              </div>
              <div className="mt-1 tabular text-[22px] font-bold text-[var(--text-primary)]">
                {report.soft_vlm_score.toFixed(1)}
                <span className="ml-1 text-[12px] font-normal text-[var(--text-muted)]">/ 100</span>
              </div>
              <div className="mt-1 text-[11.5px] text-[var(--text-muted)]">
                耗时 {report.elapsed_ms}ms · {report.report_id}
              </div>
            </div>
          </div>
        )}
      </div>

      {/* 异常缺陷警报与一键单镜局部返工区 */}
      {report && (
        <div className="rounded-2xl border border-[var(--border-subtle)] bg-[#101216] p-5">
          <div className="flex items-center justify-between gap-2">
            <div className="flex items-center gap-2">
              <Wrench className="h-4 w-4 text-[var(--accent)]" />
              <h4 className="text-[14.5px] font-semibold text-[var(--text-primary)]">
                质检缺陷精准定位与 Shot-Level 一键局部返工（{report.issues.length} 条）
              </h4>
            </div>
            <span className="text-[11.5px] text-[var(--text-muted)]">
              平台安全带：{report.platform_label} Y ∈ [{report.safe_zone_spec.subtitle_y_start.toFixed(2)}..
              {report.safe_zone_spec.subtitle_y_end.toFixed(2)}]（底禁区 ≥{" "}
              {report.safe_zone_spec.bottom_blocked_start.toFixed(2)}）
            </span>
          </div>

          {report.issues.length === 0 ? (
            <div className="mt-3 flex items-center gap-2.5 rounded-xl border border-emerald-500/30 bg-emerald-500/8 px-4 py-3 text-[13px] text-emerald-200">
              <CheckCircle2 className="h-4 w-4 shrink-0 text-emerald-400" />
              全片 0 严重缺陷、0 告警：全部 {report.total_shots} 个镜头通过黑帧/冻帧硬检、
              {report.platform_label}安全区边界检、广播响度 -14 LUFS 校验与圣经锚图视觉一致性审核，可安全放行交付！
            </div>
          ) : (
            <div className="mt-3 space-y-2.5">
              {report.issues.map((iss) => {
                const isCrit = iss.severity === "critical";
                const busy = reworkingKey === iss.issue_id;
                return (
                  <div
                    key={iss.issue_id}
                    className={`rounded-xl border p-3.5 ${
                      isCrit
                        ? "border-rose-500/40 bg-rose-500/[0.06]"
                        : "border-amber-500/35 bg-amber-500/[0.05]"
                    }`}
                  >
                    <div className="flex flex-wrap items-start justify-between gap-3">
                      <div className="space-y-1">
                        <div className="flex flex-wrap items-center gap-2">
                          <span
                            className={`inline-flex items-center gap-1 rounded px-1.5 py-0.5 text-[11px] font-semibold ${
                              isCrit
                                ? "bg-rose-500/20 text-rose-200"
                                : "bg-amber-500/20 text-amber-200"
                            }`}
                          >
                            <AlertTriangle className="h-3 w-3" />
                            {isCrit ? "严重拦截" : "质检告警"}
                          </span>
                          {iss.shot_index !== null && (
                            <span className="rounded border border-white/15 bg-white/[0.06] px-2 py-0.5 font-mono text-[11px] font-semibold text-white">
                              Shot #{iss.shot_index}
                            </span>
                          )}
                          <span className="text-[11.5px] text-[var(--text-muted)]">
                            {LAYER_LABELS[iss.layer] || iss.layer}
                          </span>
                          <span className="font-mono text-[11px] text-[var(--text-muted)]">
                            {iss.code}
                          </span>
                        </div>
                        <div className="text-[13.5px] font-semibold text-[var(--text-primary)]">
                          {iss.title}
                        </div>
                        <p className="text-[12.5px] leading-relaxed text-[var(--text-secondary)]">
                          {iss.detail}
                        </p>
                        <div className="flex flex-wrap gap-3 pt-0.5 text-[11.5px] text-[var(--text-muted)]">
                          <span>实测：{iss.measured_value}</span>
                          <span>标准：{iss.threshold}</span>
                        </div>
                      </div>

                      <div className="flex flex-col items-end gap-2">
                        {iss.auto_fixable && (
                          <button
                            type="button"
                            disabled={busy}
                            onClick={() => void handleIssueRework(iss)}
                            className="btn-mercury inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-[12px] font-semibold disabled:opacity-60"
                          >
                            {busy ? (
                              <Loader2 className="h-3.5 w-3.5 animate-spin" />
                            ) : (
                              <Wrench className="h-3.5 w-3.5" />
                            )}
                            {ACTION_LABELS[iss.recommended_action]}
                          </button>
                        )}
                        {iss.rework_task_id && (
                          <span className="inline-flex items-center gap-1 text-[11px] text-emerald-300">
                            <CheckCircle2 className="h-3 w-3" />
                            已生成补丁 {iss.rework_task_id}
                          </span>
                        )}
                      </div>
                    </div>
                  </div>
                );
              })}
            </div>
          )}
        </div>
      )}

      {/* 分镜头体检矩阵 */}
      {report && (
        <div className="rounded-2xl border border-[var(--border-subtle)] bg-[#101216] p-5">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex items-center gap-2">
              <Film className="h-4 w-4 text-emerald-400" />
              <h4 className="text-[14.5px] font-semibold text-[var(--text-primary)]">
                分镜头双层体检与 VLM 评分矩阵（{report.shots.length} 镜）
              </h4>
            </div>
            {onJumpToVideoFactory && (
              <button
                type="button"
                onClick={onJumpToVideoFactory}
                className="text-[12px] text-[var(--accent)] hover:underline"
              >
                前往 05 视频工厂查看候选 Take →
              </button>
            )}
          </div>

          <div className="mt-3 grid grid-cols-1 gap-2.5 md:grid-cols-2">
            {report.shots.map((sc) => {
              const badgeCls =
                sc.status === "pass"
                  ? "border-emerald-500/35 bg-emerald-500/12 text-emerald-300"
                  : sc.status === "warn"
                    ? "border-amber-500/35 bg-amber-500/12 text-amber-300"
                    : "border-rose-500/45 bg-rose-500/15 text-rose-300";
              return (
                <div
                  key={sc.clip_id}
                  className="rounded-xl border border-[var(--border-subtle)] bg-[#0c0d11] p-3.5"
                >
                  <div className="flex items-center justify-between gap-2">
                    <div className="flex items-center gap-2">
                      <span className="rounded bg-white/[0.06] px-2 py-0.5 font-mono text-[11.5px] font-semibold text-[var(--text-primary)]">
                        #{sc.shot_index}
                      </span>
                      <span className="truncate text-[13px] font-medium text-[var(--text-primary)]">
                        {sc.label}
                      </span>
                    </div>
                    <span className={`rounded-full border px-2 py-0.5 text-[11px] font-semibold ${badgeCls}`}>
                      {sc.status === "pass" ? "PASS" : sc.status === "warn" ? "WARN" : "FAIL"} ·{" "}
                      {sc.overall_score.toFixed(0)}分
                    </span>
                  </div>

                  {/* 翡翠绿/警示分值条 */}
                  <div className="mt-2 h-1.5 w-full overflow-hidden rounded-full bg-white/[0.07]">
                    <div
                      className="h-full rounded-full"
                      style={{
                        width: `${Math.min(100, Math.max(4, sc.overall_score))}%`,
                        background:
                          sc.status === "pass"
                            ? "linear-gradient(90deg, #10B981, #34D399)"
                            : sc.status === "warn"
                              ? "linear-gradient(90deg, #F59E0B, #FBBF24)"
                              : "linear-gradient(90deg, #F43F5E, #FB7185)",
                      }}
                    />
                  </div>

                  <div className="mt-2.5 grid grid-cols-4 gap-1.5 text-[11px] text-[var(--text-secondary)]">
                    <div>
                      黑帧:{" "}
                      <span className={sc.black_frame_count === 0 ? "text-emerald-300" : "text-rose-300 font-semibold"}>
                        {sc.black_frame_count}
                      </span>
                    </div>
                    <div>
                      亮度: <span className="tabular text-[var(--text-primary)]">{sc.mean_luma.toFixed(0)}</span>
                    </div>
                    <div>
                      锐度: <span className="tabular text-[var(--text-primary)]">{sc.sharpness_score.toFixed(0)}</span>
                    </div>
                    <div>
                      锚图:{" "}
                      <span className="tabular text-emerald-300">{sc.anchor_consistency_score.toFixed(0)}</span>
                    </div>
                  </div>

                  <div className="mt-2 flex flex-wrap items-center justify-between gap-2 border-t border-white/[0.05] pt-2 text-[11.5px]">
                    <span className="text-[var(--text-muted)]">
                      字幕安全区：
                      {sc.subtitle_y_norm !== null ? (
                        <span className={sc.subtitle_safe_zone_ok ? "text-emerald-300" : "text-rose-300 font-semibold"}>
                          y={sc.subtitle_y_norm.toFixed(2)} ({sc.subtitle_safe_zone_ok ? "安全" : "越界遮挡"})
                        </span>
                      ) : (
                        "无字幕"
                      )}
                    </span>
                    {sc.shot_id && (
                      <button
                        type="button"
                        disabled={reworkingKey === sc.shot_id}
                        onClick={() => void handleShotDirectRework(sc)}
                        className="rounded-md border border-[var(--border-strong)] bg-white/[0.03] px-2 py-0.5 text-[11px] text-[var(--text-secondary)] hover:text-[var(--text-primary)]"
                      >
                        {reworkingKey === sc.shot_id ? "派发中…" : "局部重抽本镜"}
                      </button>
                    )}
                  </div>
                  <p className="mt-1.5 text-[11.5px] leading-relaxed text-[var(--text-muted)]">
                    {sc.vlm_comment}
                  </p>
                </div>
              );
            })}
          </div>
        </div>
      )}

      {/* 局部返工工单台账 */}
      {overview && overview.rework_tasks.length > 0 && (
        <div className="rounded-2xl border border-[var(--border-subtle)] bg-[#101216] p-5">
          <h4 className="text-[14px] font-semibold text-[var(--text-primary)]">
            单镜局部返工补丁执行台账（{overview.rework_tasks.length} 条）
          </h4>
          <div className="mt-3 space-y-2">
            {overview.rework_tasks.slice(0, 8).map((t) => (
              <div
                key={t.task_id}
                className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-[var(--border-subtle)] bg-[#0c0d11] px-3.5 py-2.5 text-[12px]"
              >
                <div className="space-y-0.5">
                  <div className="flex items-center gap-2">
                    <span className="font-mono text-[11px] text-emerald-300">{t.task_id}</span>
                    {t.shot_index !== null && (
                      <span className="rounded bg-white/[0.06] px-1.5 py-0.5 font-mono text-[11px] text-white">
                        Shot #{t.shot_index}
                      </span>
                    )}
                    <span className="font-medium text-[var(--text-primary)]">{t.summary}</span>
                  </div>
                  {(t.before_value || t.after_value) && (
                    <div className="text-[11px] text-[var(--text-muted)]">
                      变更：{t.before_value || "--"} → {t.after_value || "--"}
                    </div>
                  )}
                </div>
                <span className="rounded-full border border-emerald-500/35 bg-emerald-500/10 px-2.5 py-0.5 text-[11px] font-medium text-emerald-300">
                  {t.status === "completed"
                    ? "已原地修复"
                    : t.status === "dispatched"
                      ? `已派发 Job ${t.job_id?.slice(0, 8) || ""}`
                      : "返工工单已登记"}
                </span>
              </div>
            ))}
          </div>
        </div>
      )}
    </div>
  );
}
