"use client";

import { useState } from "react";
import { Cpu, Play, RotateCcw, Square, Zap } from "lucide-react";
import { api } from "@/lib/api";
import { JOB_STATUS_LABELS } from "@/lib/labels";
import type { JobItem, JobQueueStatus } from "@/lib/types";

interface JobsMonitorViewProps {
  jobs: JobItem[];
  queueStatus: JobQueueStatus | null;
  sseConnected: boolean;
  onRefreshJobs: () => Promise<void>;
  onNotify: (msg: string, tone?: "info" | "ok" | "error") => void;
}

export function JobsMonitorView({
  jobs,
  queueStatus,
  sseConnected,
  onRefreshJobs,
  onNotify,
}: JobsMonitorViewProps) {
  const [dispatching, setDispatching] = useState(false);

  const run5ConcurrentBenchmark = async () => {
    setDispatching(true);
    try {
      await Promise.all(
        Array.from({ length: 5 }, (_, idx) =>
          api.submitJob({
            job_type: "synthetic_workload",
            requires_local_gpu: false,
            payload: { label: `CPU并发任务 #${idx + 1}`, steps: 6, step_delay_ms: 260 },
          })
        )
      );
      await onRefreshJobs();
      onNotify("已并发派发 5 个异步任务，下方进度条正通过 SSE 实时推送", "ok");
    } catch (err) {
      onNotify(err instanceof Error ? err.message : "派发失败", "error");
    } finally {
      setDispatching(false);
    }
  };

  const runGpuExclusiveBenchmark = async () => {
    setDispatching(true);
    try {
      await Promise.all(
        Array.from({ length: 3 }, (_, idx) =>
          api.submitJob({
            job_type: "synthetic_workload",
            requires_local_gpu: true,
            payload: { label: `RTX 4080 独占任务 #${idx + 1}`, steps: 5, step_delay_ms: 280 },
          })
        )
      );
      await onRefreshJobs();
      onNotify("已派发 3 个本地 GPU 独占任务，将严格串行排队防止 16GB 显存 OOM", "ok");
    } catch (err) {
      onNotify(err instanceof Error ? err.message : "派发失败", "error");
    } finally {
      setDispatching(false);
    }
  };

  const handleCancel = async (jobId: string) => {
    try {
      await api.cancelJob(jobId);
      await onRefreshJobs();
      onNotify("已发送取消指令", "info");
    } catch (err) {
      onNotify(err instanceof Error ? err.message : "取消失败", "error");
    }
  };

  const handleRetry = async (jobId: string) => {
    try {
      await api.retryJob(jobId);
      await onRefreshJobs();
      onNotify("已重新入队执行", "ok");
    } catch (err) {
      onNotify(err instanceof Error ? err.message : "重试失败", "error");
    }
  };

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-end justify-between gap-4 border-b border-[var(--border-subtle)] pb-5">
        <div>
          <h1 className="text-[26px] font-semibold tracking-[-0.02em] text-[var(--text-primary)]">
            异步任务与 RTX 4080 队列中心
          </h1>
          <p className="mt-1 text-[14px] text-[var(--text-secondary)]">
            SQLite WAL 持久化双池调度（CPU 4 并发 / 本地 4080 GPU 单并发独占锁），通过 SSE 实时推送进度并支持崩溃自动恢复。
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2.5">
          <button
            type="button"
            disabled={dispatching}
            onClick={() => void runGpuExclusiveBenchmark()}
            className="inline-flex items-center gap-1.5 rounded-lg border border-[var(--border-strong)] bg-[var(--bg-elevated)] px-3.5 py-2 text-[13px] font-medium text-[var(--text-primary)] transition-colors hover:bg-[var(--bg-hover)]"
          >
            <Cpu className="h-4 w-4 text-[var(--accent)]" />
            测试 3 路 4080 单卡互斥
          </button>
          <button
            type="button"
            disabled={dispatching}
            onClick={() => void run5ConcurrentBenchmark()}
            className="inline-flex items-center gap-1.5 rounded-lg bg-[var(--accent)] px-3.5 py-2 text-[13px] font-semibold text-[var(--accent-ink)] transition-colors hover:bg-[var(--accent-bright)]"
          >
            <Zap className="h-4 w-4" />
            测试 5 并发 SSE 进度
          </button>
        </div>
      </div>

      {/* 双池实时状态条 */}
      <div className="grid grid-cols-1 gap-px overflow-hidden rounded-xl border border-[var(--border-subtle)] bg-[var(--border-subtle)] sm:grid-cols-2 lg:grid-cols-4">
        <div className="bg-[var(--bg-surface)] p-4">
          <div className="text-[13px] text-[var(--text-muted)]">SSE 实时推送通道</div>
          <div className="mt-1.5 text-[16px] font-semibold text-[var(--text-primary)]">
            <span className={sseConnected ? "text-[var(--ok)]" : "text-[var(--warn)]"}>
              {sseConnected ? "已连接（实时增量流）" : "重连中..."}
            </span>
          </div>
        </div>

        <div className="bg-[var(--bg-surface)] p-4">
          <div className="text-[13px] text-[var(--text-muted)]">CPU / IO 并发池</div>
          <div className="tabular mt-1.5 text-[16px] font-semibold text-[var(--text-primary)]">
            上限 {queueStatus?.cpu_concurrency_limit ?? 4} 路 · 排队 {queueStatus?.queued_cpu ?? 0}
          </div>
        </div>

        <div className="bg-[var(--bg-surface)] p-4">
          <div className="text-[13px] text-[var(--text-muted)]">RTX 4080 独占显存池</div>
          <div className="tabular mt-1.5 text-[16px] font-semibold text-[var(--accent-bright)]">
            上限 {queueStatus?.gpu_concurrency_limit ?? 1} 路 · 观测峰值{" "}
            {queueStatus?.gpu_peak_concurrency_observed ?? 0}
          </div>
        </div>

        <div className="bg-[var(--bg-surface)] p-4">
          <div className="text-[13px] text-[var(--text-muted)]">崩溃重启自动恢复</div>
          <div className="tabular mt-1.5 text-[16px] font-semibold text-[var(--text-primary)]">
            本次启动恢复 {queueStatus?.recovered_on_startup ?? 0} 项 · 已完成{" "}
            {queueStatus?.counts_by_status.succeeded ?? 0}
          </div>
        </div>
      </div>

      {/* 实时任务列表 */}
      <div className="overflow-x-auto rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)]">
        <table className="w-full min-w-[760px] border-collapse text-left">
          <thead>
            <tr className="border-b border-[var(--border-subtle)] text-[13px] font-medium text-[var(--text-muted)]">
              <th className="px-5 py-3.5">任务类型与描述</th>
              <th className="px-4 py-3.5">调度池</th>
              <th className="px-4 py-3.5">实时进度</th>
              <th className="px-4 py-3.5">状态 / 重试</th>
              <th className="px-5 py-3.5 text-right">控制</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-[var(--border-subtle)] text-[14px]">
            {jobs.length === 0 ? (
              <tr>
                <td colSpan={5} className="px-5 py-12 text-center text-[13px] text-[var(--text-muted)]">
                  暂无异步任务记录。点击右上角「测试 5 并发 SSE 进度」即可实时观察双池调度效果。
                </td>
              </tr>
            ) : (
              jobs.map((job) => {
                const label = String(job.payload?.label || job.payload?.directory || job.job_type);
                const statusColor =
                  job.status === "succeeded"
                    ? "text-[var(--ok)]"
                    : job.status === "failed"
                      ? "text-[var(--danger)]"
                      : job.status === "running"
                        ? "text-[var(--accent-bright)]"
                        : "text-[var(--text-muted)]";
                return (
                  <tr key={job.id}>
                    <td className="px-5 py-3.5">
                      <div className="font-medium text-[var(--text-primary)]">{label}</div>
                      <div className="mt-0.5 text-[13px] text-[var(--text-muted)]">
                        {job.job_type}
                        {job.error_message ? ` · ${job.error_message}` : ""}
                      </div>
                    </td>
                    <td className="px-4 py-3.5 text-[13px]">
                      {job.requires_local_gpu ? (
                        <span className="font-medium text-[var(--accent-bright)]">4080 GPU 独占</span>
                      ) : (
                        <span className="text-[var(--text-secondary)]">CPU / IO 并发</span>
                      )}
                    </td>
                    <td className="w-[220px] px-4 py-3.5">
                      <div className="flex items-center gap-2.5">
                        <div className="h-2 flex-1 overflow-hidden rounded-full bg-[var(--bg-canvas)]">
                          <div
                            className={`h-full transition-[width] duration-200 ${
                              job.status === "failed"
                                ? "bg-[var(--danger)]"
                                : job.status === "succeeded"
                                  ? "bg-[var(--ok)]"
                                  : "bg-[var(--accent)]"
                            }`}
                            style={{ width: `${job.progress_pct}%` }}
                          />
                        </div>
                        <span className="tabular w-11 text-right text-[13px] text-[var(--text-secondary)]">
                          {job.progress_pct}%
                        </span>
                      </div>
                    </td>
                    <td className="tabular px-4 py-3.5 text-[13px]">
                      <span className={`font-medium ${statusColor}`}>{JOB_STATUS_LABELS[job.status]}</span>
                      {job.retry_count > 0 && (
                        <span className="ml-1.5 text-[var(--text-muted)]">(重试 {job.retry_count})</span>
                      )}
                    </td>
                    <td className="px-5 py-3.5 text-right">
                      {(job.status === "queued" || job.status === "running") && (
                        <button
                          type="button"
                          onClick={() => void handleCancel(job.id)}
                          className="inline-flex items-center gap-1 rounded border border-[var(--border-strong)] px-2.5 py-1 text-[13px] text-[var(--text-secondary)] hover:border-[var(--danger)] hover:text-[var(--danger)]"
                        >
                          <Square className="h-3 w-3" />
                          取消
                        </button>
                      )}
                      {(job.status === "failed" || job.status === "cancelled") && (
                        <button
                          type="button"
                          onClick={() => void handleRetry(job.id)}
                          className="inline-flex items-center gap-1 rounded border border-[var(--accent-border)] px-2.5 py-1 text-[13px] text-[var(--accent-bright)] hover:bg-[var(--accent-surface)]"
                        >
                          <RotateCcw className="h-3 w-3" />
                          重试
                        </button>
                      )}
                      {job.status === "succeeded" && (
                        <span className="inline-flex items-center gap-1 text-[13px] text-[var(--ok)]">
                          <Play className="h-3 w-3" />
                          已归档
                        </span>
                      )}
                    </td>
                  </tr>
                );
              })
            )}
          </tbody>
        </table>
      </div>
    </div>
  );
}
