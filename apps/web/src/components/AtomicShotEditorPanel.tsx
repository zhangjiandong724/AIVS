"use client";

import { useCallback, useEffect, useState } from "react";
import {
  AlertTriangle,
  ArrowDown,
  ArrowUp,
  CheckCircle2,
  GripVertical,
  Loader2,
  Merge,
  Plus,
  RefreshCw,
  Save,
  Scissors,
  Trash2,
} from "lucide-react";
import { ApiClientError, api } from "@/lib/api";
import type { AudioAlignmentPayload, PlanVersionItem, ProjectItem, ShootabilityLintReport, ShotItem } from "@/lib/types";

interface AtomicShotEditorPanelProps {
  project: ProjectItem;
  onNotify: (msg: string, tone?: "info" | "ok" | "error") => void;
}

const SHOT_SIZES = ["微距特写", "特写", "近景", "中景", "全景"] as const;
const CAMERA_MOTIONS = ["微推镜头", "固定特写", "水平横移", "环绕运镜", "缓慢拉远", "低角度仰拍"] as const;

export function AtomicShotEditorPanel({ project, onNotify }: AtomicShotEditorPanelProps) {
  const [activePlan, setActivePlan] = useState<PlanVersionItem | null>(null);
  const [alignment, setAlignment] = useState<AudioAlignmentPayload | null>(null);
  const [shots, setShots] = useState<ShotItem[]>([]);
  const [report, setReport] = useState<ShootabilityLintReport | null>(null);
  const [syncDeltaMs, setSyncDeltaMs] = useState<number | null>(null);

  const [busy, setBusy] = useState(false);
  const [dragIndex, setDragIndex] = useState<number | null>(null);
  const [editingId, setEditingId] = useState<string | null>(null);
  const [editDraft, setEditDraft] = useState<{
    beat_label: string;
    duration_ms: number;
    shot_size: string;
    camera_motion: string;
    visual_desc: string;
    narration_text: string;
  } | null>(null);

  const loadAll = useCallback(async () => {
    try {
      const plans = await api.listPlans(project.id);
      const act = plans.find((p) => p.is_active) || plans[0] || null;
      setActivePlan(act);
      if (!act) {
        setShots([]);
        setReport(null);
        setAlignment(null);
        return;
      }
      const [shotRes, audioRes] = await Promise.all([
        api.listPlanShots(project.id, act.id),
        api.getAudioLock(project.id, act.id),
      ]);
      setShots(shotRes.shots);
      setReport(shotRes.lint_report);
      setAlignment(audioRes.alignment);
      setSyncDeltaMs(audioRes.alignment ? audioRes.alignment.sync_delta_ms : shotRes.lint_report.duration_delta_ms);
    } catch (err) {
      onNotify(err instanceof Error ? err.message : "加载原子分镜表失败", "error");
    }
  }, [project.id, onNotify]);

  useEffect(() => {
    setEditingId(null);
    setEditDraft(null);
    void loadAll();
  }, [project.id, loadAll]);

  const applyMutationResult = (res: { shots: ShotItem[]; lint_report: ShootabilityLintReport; sync_delta_ms: number | null }, okMsg: string) => {
    setShots(res.shots);
    setReport(res.lint_report);
    setSyncDeltaMs(res.sync_delta_ms ?? res.lint_report.duration_delta_ms);
    onNotify(okMsg, "ok");
  };

  const handleErr = (err: unknown, fallback: string) => {
    if (err instanceof ApiClientError) {
      onNotify(`[${err.code}] ${err.message}`, "error");
    } else {
      onNotify(err instanceof Error ? err.message : fallback, "error");
    }
  };

  const handleAddShot = async () => {
    if (!activePlan) return;
    setBusy(true);
    try {
      const res = await api.addShot(project.id, activePlan.id, {
        beat_label: `新增卖点镜 #${shots.length + 1}`,
        duration_ms: 2800,
        shot_size: "近景",
        camera_motion: "微推镜头",
        visual_desc: `${project.title} 产品局部光影微距切入，展现细腻材质质感`,
        narration_text: "细节工艺清晰可见。",
      });
      applyMutationResult(res, `已新增镜头 #${res.shots.length}，已自动重算时间码与四方言 Prompt`);
    } catch (err) {
      handleErr(err, "新增镜头失败");
    } finally {
      setBusy(false);
    }
  };

  const handleSplit = async (shot: ShotItem) => {
    if (!activePlan) return;
    setBusy(true);
    try {
      const res = await api.splitShot(project.id, activePlan.id, shot.id, 0.5);
      applyMutationResult(res, `已拆分镜头 #${shot.order_index + 1}，当前共 ${res.shots.length} 个原子镜头`);
    } catch (err) {
      handleErr(err, "拆镜失败");
    } finally {
      setBusy(false);
    }
  };

  const handleMergeWithNext = async (shot: ShotItem, nextShot: ShotItem) => {
    if (!activePlan) return;
    setBusy(true);
    try {
      const res = await api.mergeShots(project.id, activePlan.id, shot.id, nextShot.id);
      applyMutationResult(res, `已合并镜头 #${shot.order_index + 1} 与 #${nextShot.order_index + 1}`);
    } catch (err) {
      handleErr(err, "合并镜头失败");
    } finally {
      setBusy(false);
    }
  };

  const handleDelete = async (shot: ShotItem) => {
    if (!activePlan) return;
    setBusy(true);
    try {
      const res = await api.deleteShot(project.id, activePlan.id, shot.id);
      applyMutationResult(res, `已删除镜头 #${shot.order_index + 1}，剩余 ${res.shots.length} 镜`);
    } catch (err) {
      handleErr(err, "删除镜头失败");
    } finally {
      setBusy(false);
    }
  };

  const handleReorder = async (fromIdx: number, toIdx: number) => {
    if (!activePlan || fromIdx === toIdx || toIdx < 0 || toIdx >= shots.length) return;
    const nextOrder = [...shots];
    const [moved] = nextOrder.splice(fromIdx, 1);
    nextOrder.splice(toIdx, 0, moved);
    setBusy(true);
    try {
      const res = await api.reorderShots(
        project.id,
        activePlan.id,
        nextOrder.map((s) => s.id)
      );
      applyMutationResult(res, `已调整镜头顺序（#${fromIdx + 1} → #${toIdx + 1}）并重算连续时间码`);
    } catch (err) {
      handleErr(err, "镜头排序失败");
    } finally {
      setBusy(false);
      setDragIndex(null);
    }
  };

  const handleSyncToAudio = async () => {
    if (!activePlan) return;
    setBusy(true);
    try {
      const res = await api.syncShotsToAudio(project.id, activePlan.id);
      applyMutationResult(res, `已完成全片时长平滑回对齐，当前误差 ${res.sync_delta_ms ?? 0}ms`);
    } catch (err) {
      handleErr(err, "同步对齐失败");
    } finally {
      setBusy(false);
    }
  };

  const startEdit = (shot: ShotItem) => {
    setEditingId(shot.id);
    setEditDraft({
      beat_label: shot.beat_label,
      duration_ms: shot.duration_ms,
      shot_size: shot.shot_size,
      camera_motion: shot.camera_motion,
      visual_desc: shot.visual_desc,
      narration_text: shot.narration_text,
    });
  };

  const saveEdit = async (shotId: string) => {
    if (!activePlan || !editDraft) return;
    setBusy(true);
    try {
      const res = await api.updateShot(project.id, activePlan.id, shotId, editDraft);
      setEditingId(null);
      setEditDraft(null);
      applyMutationResult(res, "镜头修改已保存并实时重算 Linter 与四方言 Prompt");
    } catch (err) {
      handleErr(err, "保存镜头修改失败");
    } finally {
      setBusy(false);
    }
  };

  const totalShotMs = shots.reduce((acc, s) => acc + s.duration_ms, 0);
  const targetMs = alignment?.audio_duration_ms || project.target_duration_ms;
  const effectiveDelta = syncDeltaMs ?? totalShotMs - targetMs;
  const syncHealthy = Math.abs(effectiveDelta) <= 150;

  return (
    <div className="@container w-full max-w-5xl min-w-0 space-y-4">
      {/* 顶部实时音画同步状态栏与操作按钮 */}
      <section className="rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-4">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <div className="flex flex-wrap items-center gap-2">
              <h2 className="text-[15px] font-semibold text-[var(--text-primary)]">
                原子分镜自由编辑器（{shots.length} 镜）
              </h2>
              <span
                className={`inline-flex items-center gap-1 rounded-full border px-2.5 py-0.5 text-[11.5px] font-medium ${
                  syncHealthy
                    ? "border-[rgba(52,211,153,0.4)] bg-[var(--ok-surface)] text-[var(--ok)]"
                    : "border-[rgba(248,113,113,0.45)] bg-[var(--danger-surface)] text-[var(--danger)]"
                }`}
              >
                {syncHealthy ? <CheckCircle2 className="h-3 w-3" /> : <AlertTriangle className="h-3 w-3" />}
                总长 {(totalShotMs / 1000).toFixed(2)}s / {alignment ? "主音轨" : "目标"} {(targetMs / 1000).toFixed(2)}s
                （误差 {effectiveDelta >= 0 ? `+${effectiveDelta}` : effectiveDelta}ms）
              </span>
            </div>
            <p className="mt-1 text-[12px] text-[var(--text-muted)]">
              支持直接拖拽卡片句柄调序、上/下移、拆镜、相邻合镜、行内编辑时长/画面/旁白；每次改动实时重算连续时间码与 10 规则 Linter。
            </p>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            {Math.abs(effectiveDelta) > 0 && shots.length > 0 && (
              <button
                type="button"
                disabled={busy}
                onClick={() => void handleSyncToAudio()}
                className="inline-flex items-center gap-1.5 rounded-xl border border-[var(--accent-border)] bg-[var(--accent-surface)] px-3 py-1.5 text-[12px] font-medium text-[var(--accent-bright)]"
              >
                <RefreshCw className="h-3.5 w-3.5" />
                一键回对齐音轨
              </button>
            )}
            <button
              type="button"
              disabled={busy || !activePlan}
              onClick={() => void handleAddShot()}
              className="btn-mercury inline-flex items-center gap-1.5 rounded-xl px-3.5 py-1.5 text-[12.5px] font-semibold disabled:opacity-50"
            >
              {busy ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Plus className="h-3.5 w-3.5" />}
              新增原子镜头
            </button>
          </div>
        </div>

        {report && !report.passed && (
          <div className="mt-3 rounded-xl border border-[rgba(248,113,113,0.4)] bg-[var(--danger-surface)] px-3.5 py-2 text-[12px] text-[#fecaca]">
            当前分镜表触发 {report.error_count} 项 Linter ERROR / {report.warning_count} 项 WARN：
            {report.issues.slice(0, 2).map((i) => ` [${i.rule_id}] ${i.title}`).join("；")}
          </div>
        )}
      </section>

      {/* 可拖拽、可拆合、可编辑原子分镜列表 */}
      {shots.length === 0 ? (
        <div className="rounded-2xl border border-dashed border-[var(--border-strong)] bg-[#0c0d11] px-6 py-10 text-center text-[13px] text-[var(--text-muted)]">
          当前策划版本尚未生成原子镜头，请先前往「配音与毫秒对齐」锁定主音轨自动切镜，或点击右上角「新增原子镜头」。
        </div>
      ) : (
        <div className="space-y-2.5">
          {shots.map((shot, idx) => {
            const isEditing = editingId === shot.id && editDraft !== null;
            const hasErr = shot.lint_warnings.some((w) => w.severity === "ERROR");
            const nextShot = idx < shots.length - 1 ? shots[idx + 1] : null;
            return (
              <div
                key={shot.id}
                draggable={!isEditing}
                onDragStart={() => setDragIndex(idx)}
                onDragOver={(e) => e.preventDefault()}
                onDrop={() => {
                  if (dragIndex !== null && dragIndex !== idx) {
                    void handleReorder(dragIndex, idx);
                  }
                }}
                className={`rounded-xl border p-3.5 transition-colors ${
                  dragIndex === idx
                    ? "border-[var(--accent)] bg-[#171923] opacity-75"
                    : hasErr
                      ? "border-[rgba(248,113,113,0.45)] bg-[#161114]"
                      : "border-[var(--border-subtle)] bg-[var(--bg-surface)] hover:border-[var(--border-strong)]"
                }`}
              >
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="flex flex-wrap items-center gap-2">
                    <span
                      title="按住拖拽排序"
                      className="cursor-grab text-[var(--text-muted)] hover:text-[var(--text-primary)]"
                    >
                      <GripVertical className="h-4 w-4" />
                    </span>
                    <span className="tabular rounded bg-white/[0.08] px-1.5 py-0.5 font-mono text-[11px] font-semibold text-white">
                      #{idx + 1}
                    </span>
                    <span className="text-[13px] font-semibold text-[var(--text-primary)]">{shot.beat_label}</span>
                    <span className="rounded border border-[var(--border-subtle)] bg-[#0b0c0e] px-2 py-0.5 text-[11px] text-[var(--accent-bright)]">
                      {shot.shot_size} · {shot.camera_motion}
                    </span>
                    <span className="tabular text-[11.5px] text-[var(--text-muted)]">
                      {(shot.start_ms / 1000).toFixed(2)}s – {((shot.start_ms + shot.duration_ms) / 1000).toFixed(2)}s (
                      {shot.duration_ms}ms)
                    </span>
                  </div>

                  {/* 操作按钮条：上移 / 下移 / 拆分 / 合并下镜 / 编辑 / 删除 */}
                  <div className="flex flex-wrap items-center gap-1">
                    <button
                      type="button"
                      disabled={busy || idx === 0}
                      onClick={() => void handleReorder(idx, idx - 1)}
                      title="上移一镜"
                      className="rounded-md border border-[var(--border-subtle)] bg-[#0b0c0e] p-1 text-[var(--text-secondary)] hover:text-white disabled:opacity-30"
                    >
                      <ArrowUp className="h-3.5 w-3.5" />
                    </button>
                    <button
                      type="button"
                      disabled={busy || idx === shots.length - 1}
                      onClick={() => void handleReorder(idx, idx + 1)}
                      title="下移一镜"
                      className="rounded-md border border-[var(--border-subtle)] bg-[#0b0c0e] p-1 text-[var(--text-secondary)] hover:text-white disabled:opacity-30"
                    >
                      <ArrowDown className="h-3.5 w-3.5" />
                    </button>
                    <button
                      type="button"
                      disabled={busy || shot.duration_ms < 1000}
                      onClick={() => void handleSplit(shot)}
                      className="inline-flex items-center gap-1 rounded-md border border-[var(--border-subtle)] bg-[#0b0c0e] px-2 py-1 text-[11px] text-[var(--text-secondary)] hover:border-[var(--accent-border)] hover:text-white disabled:opacity-30"
                    >
                      <Scissors className="h-3 w-3" />
                      拆分
                    </button>
                    {nextShot && (
                      <button
                        type="button"
                        disabled={busy || shot.duration_ms + nextShot.duration_ms > 10000}
                        onClick={() => void handleMergeWithNext(shot, nextShot)}
                        className="inline-flex items-center gap-1 rounded-md border border-[var(--border-subtle)] bg-[#0b0c0e] px-2 py-1 text-[11px] text-[var(--text-secondary)] hover:border-[var(--accent-border)] hover:text-white disabled:opacity-30"
                      >
                        <Merge className="h-3 w-3" />
                        合并下镜
                      </button>
                    )}
                    <button
                      type="button"
                      onClick={() => (isEditing ? setEditingId(null) : startEdit(shot))}
                      className="rounded-md border border-[var(--border-strong)] bg-[#0b0c0e] px-2 py-1 text-[11px] text-[var(--text-primary)] hover:border-[var(--accent-border)]"
                    >
                      {isEditing ? "取消" : "编辑"}
                    </button>
                    <button
                      type="button"
                      disabled={busy || shots.length <= 1}
                      onClick={() => void handleDelete(shot)}
                      title="删除镜头"
                      className="rounded-md border border-[rgba(248,113,113,0.3)] bg-[#0b0c0e] p-1 text-[var(--danger)] hover:bg-[var(--danger-surface)] disabled:opacity-30"
                    >
                      <Trash2 className="h-3.5 w-3.5" />
                    </button>
                  </div>
                </div>

                {isEditing ? (
                  <div className="mt-3 space-y-2.5 rounded-xl border border-[var(--accent-border)] bg-[#0b0c10] p-3">
                    <div className="grid grid-cols-1 gap-2.5 @lg:grid-cols-4">
                      <input
                        value={editDraft.beat_label}
                        onChange={(e) => setEditDraft({ ...editDraft, beat_label: e.target.value })}
                        placeholder="节拍标签"
                        className="px-2.5 py-1.5 text-[12.5px]"
                      />
                      <input
                        type="number"
                        min={500}
                        max={10000}
                        step={100}
                        value={editDraft.duration_ms}
                        onChange={(e) => setEditDraft({ ...editDraft, duration_ms: Number(e.target.value) })}
                        className="tabular px-2.5 py-1.5 text-[12.5px]"
                      />
                      <select
                        value={editDraft.shot_size}
                        onChange={(e) => setEditDraft({ ...editDraft, shot_size: e.target.value })}
                        className="px-2.5 py-1.5 text-[12.5px]"
                      >
                        {SHOT_SIZES.map((sz) => (
                          <option key={sz} value={sz}>
                            {sz}
                          </option>
                        ))}
                      </select>
                      <select
                        value={editDraft.camera_motion}
                        onChange={(e) => setEditDraft({ ...editDraft, camera_motion: e.target.value })}
                        className="px-2.5 py-1.5 text-[12.5px]"
                      >
                        {CAMERA_MOTIONS.map((m) => (
                          <option key={m} value={m}>
                            {m}
                          </option>
                        ))}
                      </select>
                    </div>
                    <input
                      value={editDraft.visual_desc}
                      onChange={(e) => setEditDraft({ ...editDraft, visual_desc: e.target.value })}
                      placeholder="画面视觉描述"
                      className="w-full px-2.5 py-1.5 text-[12.5px]"
                    />
                    <div className="flex flex-col gap-2 @lg:flex-row">
                      <input
                        value={editDraft.narration_text}
                        onChange={(e) => setEditDraft({ ...editDraft, narration_text: e.target.value })}
                        placeholder="本镜同步旁白/字幕"
                        className="min-w-0 flex-1 px-2.5 py-1.5 text-[12.5px]"
                      />
                      <button
                        type="button"
                        disabled={busy}
                        onClick={() => void saveEdit(shot.id)}
                        className="btn-mercury inline-flex shrink-0 items-center justify-center gap-1.5 rounded-lg px-3.5 py-1.5 text-[12px] font-semibold"
                      >
                        <Save className="h-3.5 w-3.5" />
                        保存修改
                      </button>
                    </div>
                  </div>
                ) : (
                  <div className="mt-2 space-y-1 pl-6">
                    <p className="text-[12.5px] text-[var(--text-secondary)]">{shot.visual_desc}</p>
                    {shot.narration_text && (
                      <div className="text-[12px] text-[var(--text-muted)]">同步字幕：「{shot.narration_text}」</div>
                    )}
                    {shot.lint_warnings.length > 0 && (
                      <div className="flex flex-wrap gap-1.5 pt-1">
                        {shot.lint_warnings.map((w, wi) => (
                          <span
                            key={wi}
                            className={`rounded px-2 py-0.5 text-[11px] ${
                              w.severity === "ERROR"
                                ? "bg-[var(--danger-surface)] text-[#fecaca]"
                                : "bg-[var(--warn-surface)] text-[var(--warn)]"
                            }`}
                          >
                            [{w.rule_id}] {w.title}
                          </span>
                        ))}
                      </div>
                    )}
                  </div>
                )}
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
}
