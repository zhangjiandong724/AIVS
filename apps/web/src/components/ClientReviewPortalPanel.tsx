"use client";

import { useCallback, useEffect, useState } from "react";
import {
  AlertTriangle,
  CheckCircle2,
  Columns2,
  Copy,
  Crosshair,
  ExternalLink,
  Link2,
  Loader2,
  Lock,
  RefreshCw,
  ShieldAlert,
  ShieldCheck,
  Sparkles,
  XCircle,
} from "lucide-react";
import { ApiClientError, api, mediaAbsoluteUrl } from "@/lib/api";
import type {
  ProjectItem,
  ProjectReviewOverviewResponse,
  ReviewCommentItem,
  ReviewMilestone,
} from "@/lib/types";

/** 电影级 Before / After 交互式滑杆对比器 + 重抽后完整视频预览 */
function BeforeAfterCompareDrawer({
  comment,
  applying,
  onApply,
}: {
  comment: ReviewCommentItem;
  applying: boolean;
  onApply: () => void;
}) {
  const [splitPct, setSplitPct] = useState(50);
  const [viewMode, setViewMode] = useState<"slider" | "side_by_side" | "video">("slider");

  if (!comment.before_preview_url || !comment.after_preview_url) return null;

  const beforeSrc = mediaAbsoluteUrl(comment.before_preview_url) || "";
  const afterSrc = mediaAbsoluteUrl(comment.after_preview_url) || "";
  const afterVideoSrc = comment.after_video_url ? mediaAbsoluteUrl(comment.after_video_url) : null;

  return (
    <div className="mt-3 rounded-xl border border-emerald-500/30 bg-[#090a0e] p-3.5 space-y-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex flex-wrap items-center gap-2 text-[12px]">
          <Columns2 className="h-4 w-4 text-emerald-400" />
          <span className="font-semibold text-emerald-300">修改前后实时对比（Before / After）</span>
          {comment.applied_adjustments && (
            <span className="rounded border border-white/10 bg-white/[0.04] px-2 py-0.5 text-[11px] text-[var(--text-secondary)]">
              {comment.applied_adjustments}
            </span>
          )}
        </div>
        <div className="flex items-center gap-1.5 text-[11px]">
          {(
            [
              ["slider", "滑杆对比"],
              ["side_by_side", "左右并排"],
              ...(afterVideoSrc ? [["video", "新重抽视频"]] : []),
            ] as Array<[typeof viewMode, string]>
          ).map(([id, label]) => (
            <button
              key={id}
              type="button"
              onClick={() => setViewMode(id)}
              className={`rounded-md border px-2 py-0.5 ${
                viewMode === id
                  ? "border-emerald-500/50 bg-emerald-500/15 font-semibold text-emerald-300"
                  : "border-[var(--border-strong)] text-[var(--text-muted)] hover:text-white"
              }`}
            >
              {label}
            </button>
          ))}
        </div>
      </div>

      {viewMode === "slider" && (
        <div className="space-y-2">
          <div className="relative mx-auto aspect-square max-w-[380px] overflow-hidden rounded-xl border border-white/10 bg-black select-none">
            {/* 底层：修改后 After */}
            <img
              src={afterSrc}
              alt="修改后 After"
              className="h-full w-full object-contain"
            />
            {/* 顶层裁切：修改前 Before */}
            <div
              className="absolute inset-0 overflow-hidden"
              style={{ clipPath: `inset(0 ${100 - splitPct}% 0 0)` }}
            >
              <img
                src={beforeSrc}
                alt="修改前 Before"
                className="h-full w-full object-contain"
              />
            </div>
            {/* 翡翠绿分界滑线 */}
            <div
              className="pointer-events-none absolute inset-y-0 w-0.5 bg-emerald-400 shadow-[0_0_12px_rgba(52,211,153,0.9)]"
              style={{ left: `${splitPct}%` }}
            />
            {/* 客户打点位置参考圈 */}
            {comment.coord_x_norm !== null && comment.coord_y_norm !== null && (
              <div
                className="pointer-events-none absolute h-6 w-6 -translate-x-1/2 -translate-y-1/2 rounded-full border-2 border-rose-400/90 bg-rose-500/20"
                style={{
                  left: `${comment.coord_x_norm * 100}%`,
                  top: `${comment.coord_y_norm * 100}%`,
                }}
              />
            )}
            <span className="pointer-events-none absolute left-2.5 top-2.5 rounded bg-black/70 px-2 py-0.5 text-[10.5px] font-semibold text-white">
              BEFORE · 原画面
            </span>
            <span className="pointer-events-none absolute right-2.5 top-2.5 rounded bg-emerald-500/85 px-2 py-0.5 text-[10.5px] font-semibold text-black">
              AFTER · 精修后
            </span>
          </div>

          <div className="mx-auto flex max-w-[380px] items-center gap-2 text-[11px] text-[var(--text-muted)]">
            <span>原画面</span>
            <input
              type="range"
              min={5}
              max={95}
              value={splitPct}
              onChange={(e) => setSplitPct(Number(e.target.value))}
              className="w-full accent-emerald-400"
            />
            <span className="text-emerald-300">精修后</span>
          </div>
        </div>
      )}

      {viewMode === "side_by_side" && (
        <div className="grid grid-cols-2 gap-3">
          <div className="space-y-1">
            <div className="text-[11px] font-medium text-[var(--text-muted)]">BEFORE · 修改前原画面</div>
            <img
              src={beforeSrc}
              alt="Before"
              className="aspect-square w-full rounded-lg border border-white/10 bg-black object-contain"
            />
          </div>
          <div className="space-y-1">
            <div className="text-[11px] font-medium text-emerald-300">AFTER · 定向精修后（主体完整保留）</div>
            <img
              src={afterSrc}
              alt="After"
              className="aspect-square w-full rounded-lg border border-emerald-500/40 bg-black object-contain"
            />
          </div>
        </div>
      )}

      {viewMode === "video" && afterVideoSrc && (
        <div className="space-y-1.5">
          <div className="text-[11px] text-emerald-300">
            最新重抽 9:16 完整主体视频（已修复方图裁切，杯子与机身 100% 完整保留）
          </div>
          <video
            src={afterVideoSrc}
            controls
            playsInline
            className="mx-auto max-h-[360px] rounded-lg border border-emerald-500/35 bg-black"
          />
        </div>
      )}

      <div className="flex flex-wrap items-center justify-between gap-2 border-t border-white/[0.06] pt-2.5">
        <span className="text-[11.5px] text-[var(--text-muted)]">
          确认杯子等核心主体完整且反光/影调满意后，一键采纳即定稿并同步客户审片页转绿。
        </span>
        {comment.rework_applied ? (
          <span className="inline-flex items-center gap-1 rounded-full border border-emerald-500/40 bg-emerald-500/15 px-3 py-1 text-[11.5px] font-semibold text-emerald-300">
            <CheckCircle2 className="h-3.5 w-3.5" />
            已采纳定稿并同步客户
          </span>
        ) : (
          <button
            type="button"
            disabled={applying}
            onClick={onApply}
            className="btn-mercury inline-flex items-center gap-1.5 rounded-lg px-3.5 py-1.5 text-[12px] font-semibold disabled:opacity-60"
          >
            {applying ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <CheckCircle2 className="h-3.5 w-3.5" />}
            采纳此精修定稿并标记已解决
          </button>
        )}
      </div>
    </div>
  );
}

interface ClientReviewPortalPanelProps {
  project: ProjectItem;
  onJumpToVideoFactory?: () => void;
  onNotify: (msg: string, tone?: "ok" | "info" | "error") => void;
}

const MILESTONE_NAMES: Record<ReviewMilestone, string> = {
  animatic: "动态故事板预演",
  rough_cut: "商业精剪初版",
  final_cut: "最终交付母版",
};

export function ClientReviewPortalPanel({
  project,
  onJumpToVideoFactory,
  onNotify,
}: ClientReviewPortalPanelProps) {
  const [overview, setOverview] = useState<ProjectReviewOverviewResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [creating, setCreating] = useState(false);
  const [reworkingCommentId, setReworkingCommentId] = useState<string | null>(null);
  const [applyingCommentId, setApplyingCommentId] = useState<string | null>(null);

  const [clientName, setClientName] = useState("极光咖啡品牌部 · 王总监");
  const [milestone, setMilestone] = useState<ReviewMilestone>("rough_cut");
  const [burnPhysicalWm, setBurnPhysicalWm] = useState(false);

  const loadOverview = useCallback(async () => {
    try {
      const data = await api.getProjectReviews(project.id);
      setOverview(data);
    } catch (e) {
      onNotify(e instanceof ApiClientError ? e.message : "加载外部客户审片台账失败", "error");
    } finally {
      setLoading(false);
    }
  }, [project.id, onNotify]);

  useEffect(() => {
    void loadOverview();
    const timer = setInterval(() => {
      void loadOverview();
    }, 8000);
    return () => clearInterval(timer);
  }, [loadOverview]);

  async function handleCreateSession(e: React.FormEvent) {
    e.preventDefault();
    if (!clientName.trim()) return;
    setCreating(true);
    try {
      const sess = await api.createReviewSession(project.id, {
        client_name: clientName.trim(),
        milestone,
        expires_hours: 72,
        burn_physical_watermark: burnPhysicalWm,
      });
      onNotify(`已签发加密审片链接：${sess.portal_path}（动态水印：${sess.watermark_text}）`, "ok");
      await loadOverview();
    } catch (err) {
      onNotify(err instanceof ApiClientError ? err.message : "生成加密审片链接失败", "error");
    } finally {
      setCreating(false);
    }
  }

  async function handleCopyLink(portalPath: string) {
    const full = `${window.location.origin}${portalPath}`;
    try {
      await navigator.clipboard.writeText(full);
      onNotify(`已复制外部审片加密链接：${full}`, "ok");
    } catch {
      onNotify(`链接地址：${full}`, "info");
    }
  }

  async function handleRevoke(token: string) {
    try {
      await api.revokeReviewSession(project.id, token);
      onNotify("已立即吊销该外部审片链接", "ok");
      await loadOverview();
    } catch (err) {
      onNotify(err instanceof ApiClientError ? err.message : "吊销失败", "error");
    }
  }

  async function handleToggleComment(commentId: string, resolved: boolean) {
    try {
      await api.toggleReviewCommentResolved(project.id, commentId, resolved);
      onNotify(
        resolved ? "已标记为已解决，外部客户审片页已同步变绿「已处理」！" : "已重新打开该批注为待处理。",
        "ok"
      );
      await loadOverview();
    } catch (err) {
      onNotify(err instanceof ApiClientError ? err.message : "更新批注状态失败", "error");
    }
  }

  async function handleReworkShotFromComment(commentId: string) {
    setReworkingCommentId(commentId);
    try {
      const res = await api.dispatchCommentShotRework(project.id, commentId, 2);
      onNotify(res.message, "ok");
      await loadOverview();
    } catch (err) {
      onNotify(err instanceof ApiClientError ? err.message : "派发单镜局部重抽失败", "error");
    } finally {
      setReworkingCommentId(null);
    }
  }

  async function handleApplyRework(commentId: string) {
    setApplyingCommentId(commentId);
    try {
      await api.applyCommentRework(project.id, commentId);
      onNotify("已采纳此精修效果定稿，并同步将外部客户审片页更新为「已处理」！", "ok");
      await loadOverview();
    } catch (err) {
      onNotify(err instanceof ApiClientError ? err.message : "采纳精修失败", "error");
    } finally {
      setApplyingCommentId(null);
    }
  }

  async function handleChangeOrderStatus(
    coId: string,
    status: "pending_client_approval" | "approved" | "waived" | "paid"
  ) {
    try {
      await api.updateChangeOrderStatus(project.id, coId, status);
      onNotify(`变更增补单 ${coId} 已更新为 ${status}`, "ok");
      await loadOverview();
    } catch (err) {
      onNotify(err instanceof ApiClientError ? err.message : "更新增补单失败", "error");
    }
  }

  if (loading) {
    return (
      <div className="flex items-center gap-2 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-6 text-[13.5px] text-[var(--text-secondary)]">
        <Loader2 className="h-4 w-4 animate-spin text-[var(--accent)]" />
        正在加载轻量 Frame.io 客户帧级审片门户…
      </div>
    );
  }

  return (
    <div className="max-w-5xl space-y-5">
      {/* 顶栏总览与签发外链 */}
      <div className="rounded-2xl border border-[var(--border-subtle)] bg-[#101216] p-5">
        <div className="flex flex-wrap items-start justify-between gap-4">
          <div className="space-y-1.5">
            <div className="flex flex-wrap items-center gap-2">
              <span className="inline-flex items-center gap-1.5 rounded-full border border-emerald-500/35 bg-emerald-500/10 px-2.5 py-0.5 text-[11.5px] font-medium text-emerald-300">
                <ShieldCheck className="h-3.5 w-3.5" />
                Lightweight Frame.io · 加密审片门户
              </span>
              {overview && (
                <span
                  className={`inline-flex items-center gap-1 rounded-full border px-2.5 py-0.5 text-[11.5px] font-semibold ${
                    overview.over_revision_limit
                      ? "border-amber-500/45 bg-amber-500/12 text-amber-300"
                      : "border-[var(--border-strong)] bg-white/[0.03] text-[var(--text-secondary)]"
                  }`}
                >
                  修改轮次：{overview.revision_count} / {overview.max_free_revisions} 轮免费
                  {overview.over_revision_limit ? " · 已触发超次增补" : ""}
                </span>
              )}
            </div>
            <h3 className="text-[17px] font-semibold text-[var(--text-primary)]">
              外部客户动态水印审片门户与帧级打点回流台
            </h3>
            <p className="max-w-2xl text-[13px] leading-relaxed text-[var(--text-secondary)]">
              一键生成带「客户名 + 日期 + 审片专用」动态水印的加密免登录审片链接；客户在手机或浏览器点击任意帧打点批注后，毫秒级回流并精准映射本地
              Shot；超出合同免费修改轮次自动生成商业变更增补单。
            </p>
          </div>
          <button
            type="button"
            onClick={() => void loadOverview()}
            className="inline-flex items-center gap-1.5 rounded-lg border border-[var(--border-strong)] bg-[#14161c] px-3 py-1.5 text-[12px] text-[var(--text-secondary)] hover:text-white"
          >
            <RefreshCw className="h-3.5 w-3.5" />
            立即同步外部批注
          </button>
        </div>

        {/* 签发加密审片外链表单 */}
        <form
          onSubmit={handleCreateSession}
          className="mt-4 grid grid-cols-1 gap-3 rounded-xl border border-[var(--border-subtle)] bg-[#0c0d11] p-4 md:grid-cols-12"
        >
          <div className="md:col-span-4">
            <label className="mb-1 block text-[11.5px] text-[var(--text-muted)]">受邀客户名称（写入动态水印）</label>
            <input
              type="text"
              value={clientName}
              onChange={(e) => setClientName(e.target.value)}
              className="w-full rounded-lg border border-[var(--border-strong)] bg-[#12141a] px-3 py-2 text-[13px]"
            />
          </div>
          <div className="md:col-span-3">
            <label className="mb-1 block text-[11.5px] text-[var(--text-muted)]">审片里程碑阶段</label>
            <select
              value={milestone}
              onChange={(e) => setMilestone(e.target.value as ReviewMilestone)}
              className="w-full rounded-lg border border-[var(--border-strong)] bg-[#12141a] px-3 py-2 text-[13px]"
            >
              <option value="animatic">动态故事板预演 (Animatic)</option>
              <option value="rough_cut">商业精剪初版 (Rough Cut)</option>
              <option value="final_cut">最终交付母版 (Final Cut)</option>
            </select>
          </div>
          <div className="flex items-end md:col-span-2">
            <label className="flex cursor-pointer items-center gap-2 pb-2 text-[12px] text-[var(--text-secondary)]">
              <input
                type="checkbox"
                checked={burnPhysicalWm}
                onChange={(e) => setBurnPhysicalWm(e.target.checked)}
              />
              物理烧录防盗水印
            </label>
          </div>
          <div className="flex items-end md:col-span-3">
            <button
              type="submit"
              disabled={creating}
              className="btn-mercury inline-flex w-full items-center justify-center gap-1.5 rounded-xl px-4 py-2 text-[12.5px] font-semibold disabled:opacity-60"
            >
              {creating ? <Loader2 className="h-4 w-4 animate-spin" /> : <Link2 className="h-4 w-4" />}
              一键生成加密审片链接
            </button>
          </div>
        </form>

        {/* 已签发的外链列表 */}
        {overview && overview.sessions.length > 0 && (
          <div className="mt-4 space-y-2">
            {overview.sessions.slice(0, 5).map((s) => (
              <div
                key={s.token}
                className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-[var(--border-subtle)] bg-[#0c0d11] px-3.5 py-2.5 text-[12px]"
              >
                <div className="space-y-0.5">
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="font-semibold text-[var(--text-primary)]">{s.client_name}</span>
                    <span className="rounded bg-white/[0.06] px-1.5 py-0.5 text-[11px] text-[var(--accent)]">
                      {MILESTONE_NAMES[s.milestone]}
                    </span>
                    <span className="font-mono text-[11px] text-emerald-300">{s.portal_path}</span>
                    {s.revoked && (
                      <span className="rounded bg-rose-500/20 px-1.5 py-0.5 text-[10.5px] text-rose-300">
                        已吊销
                      </span>
                    )}
                  </div>
                  <div className="text-[11px] text-[var(--text-muted)]">
                    动态水印：{s.watermark_text} · 有效期至 {s.expires_at.slice(0, 16).replace("T", " ")} UTC
                  </div>
                </div>

                <div className="flex items-center gap-2">
                  <button
                    type="button"
                    onClick={() => void handleCopyLink(s.portal_path)}
                    className="inline-flex items-center gap-1 rounded-lg border border-[var(--border-strong)] px-2.5 py-1 text-[11.5px] text-[var(--text-secondary)] hover:text-white"
                  >
                    <Copy className="h-3 w-3" />
                    复制链接
                  </button>
                  {!s.revoked && (
                    <>
                      <a
                        href={s.portal_path}
                        target="_blank"
                        rel="noreferrer"
                        className="inline-flex items-center gap-1 rounded-lg border border-emerald-500/40 bg-emerald-500/12 px-2.5 py-1 text-[11.5px] font-medium text-emerald-300 hover:bg-emerald-500/20"
                      >
                        <ExternalLink className="h-3 w-3" />
                        打开审片门户
                      </a>
                      <button
                        type="button"
                        onClick={() => void handleRevoke(s.token)}
                        className="inline-flex items-center gap-1 rounded-lg border border-rose-500/35 px-2 py-1 text-[11.5px] text-rose-300 hover:bg-rose-500/10"
                      >
                        <XCircle className="h-3 w-3" />
                        吊销
                      </button>
                    </>
                  )}
                </div>
              </div>
            ))}
          </div>
        )}
      </div>

      {/* 超次修改变更增补单警报台账 */}
      {overview && overview.change_orders.length > 0 && (
        <div className="rounded-2xl border border-amber-500/40 bg-amber-500/[0.06] p-5 space-y-3">
          <div className="flex items-center gap-2 text-[14.5px] font-semibold text-amber-200">
            <AlertTriangle className="h-4 w-4 text-amber-400" />
            超次改稿商业变更增补单（{overview.change_orders.length} 份）
          </div>
          <div className="space-y-2">
            {overview.change_orders.map((co) => (
              <div
                key={co.change_order_id}
                className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-amber-500/30 bg-[#0d0e12] px-4 py-3 text-[12.5px]"
              >
                <div className="space-y-0.5">
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="font-mono text-[11.5px] font-semibold text-amber-300">
                      {co.change_order_id}
                    </span>
                    <span className="font-semibold text-white">
                      第 {co.round_no} 轮改稿（超免费 {co.max_free_revisions} 轮额度 · 第 {co.extra_round_index} 次增补）
                    </span>
                    <span className="rounded bg-amber-500/20 px-2 py-0.5 font-mono text-[11.5px] font-semibold text-amber-200">
                      建议增补费 ¥{co.suggested_fee_cny.toLocaleString()}
                    </span>
                  </div>
                  <div className="text-[11.5px] text-[var(--text-secondary)]">
                    客户：{co.client_name} · 事由：{co.reason} · 关联未解决批注 {co.related_comment_ids.length} 条
                  </div>
                </div>
                <div className="flex items-center gap-1.5">
                  {(["approved", "paid", "waived"] as const).map((st) => (
                    <button
                      key={st}
                      type="button"
                      onClick={() => void handleChangeOrderStatus(co.change_order_id, st)}
                      className={`rounded-lg border px-2.5 py-1 text-[11px] ${
                        co.status === st
                          ? "border-emerald-500/50 bg-emerald-500/15 font-semibold text-emerald-300"
                          : "border-[var(--border-strong)] text-[var(--text-secondary)] hover:text-white"
                      }`}
                    >
                      {st === "approved" ? "客户已确认" : st === "paid" ? "已收增补款" : "特批豁免"}
                    </button>
                  ))}
                </div>
              </div>
            ))}
          </div>
        </div>
      )}

      {/* 外部客户实时回流帧级打点批注墙 */}
      <div className="rounded-2xl border border-[var(--border-subtle)] bg-[#101216] p-5">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-2">
            <Crosshair className="h-4 w-4 text-[var(--accent)]" />
            <h4 className="text-[14.5px] font-semibold text-[var(--text-primary)]">
              客户帧级打点批注回流台（{overview?.comments.length ?? 0} 条 · 自动精准映射本地 Shot）
            </h4>
          </div>
          {onJumpToVideoFactory && (
            <button
              type="button"
              onClick={onJumpToVideoFactory}
              className="text-[12px] text-[var(--accent)] hover:underline"
            >
              前往 05 视频工厂执行单镜重抽 →
            </button>
          )}
        </div>

        {!overview || overview.comments.length === 0 ? (
          <div className="mt-3 rounded-xl border border-[var(--border-subtle)] bg-[#0c0d11] p-5 text-center text-[13px] text-[var(--text-muted)]">
            尚无外部客户打点批注。签发加密链接并在外部审片页点击画面提交批注后，此处将实时回流并标出对应 Shot 镜号。
          </div>
        ) : (
          <div className="mt-3 space-y-2.5">
            {overview.comments.map((c) => (
              <div
                key={c.id}
                className="rounded-xl border border-[var(--border-subtle)] bg-[#0c0d11] p-3.5"
              >
                <div className="flex flex-wrap items-start justify-between gap-3">
                  <div className="space-y-1">
                    <div className="flex flex-wrap items-center gap-2 text-[11.5px]">
                      <span className="rounded bg-[#F2C94C]/15 px-2 py-0.5 font-mono font-semibold text-[#F2C94C]">
                        {c.timecode_str}
                      </span>
                      {c.shot_index !== null && (
                        <span className="rounded border border-emerald-500/35 bg-emerald-500/12 px-2 py-0.5 font-mono font-semibold text-emerald-300">
                          精准定位 Shot #{c.shot_index}
                        </span>
                      )}
                      {c.shot_label && (
                        <span className="text-[var(--text-secondary)]">{c.shot_label}</span>
                      )}
                      {c.coord_x_norm !== null && c.coord_y_norm !== null && (
                        <span className="font-mono text-[11px] text-[var(--text-muted)]">
                          Pin ({(c.coord_x_norm * 100).toFixed(1)}%, {(c.coord_y_norm * 100).toFixed(1)}%)
                        </span>
                      )}
                      <span className="text-[var(--text-muted)]">· {c.author_name}</span>
                      {c.rework_job_id && (
                        <span className="rounded border border-emerald-500/35 bg-emerald-500/10 px-1.5 py-0.5 font-mono text-[10.5px] text-emerald-300">
                          已派发返工 Job {c.rework_job_id.slice(0, 8)}
                        </span>
                      )}
                    </div>
                    <p className="text-[13.5px] text-[var(--text-primary)]">{c.comment_text}</p>
                  </div>

                  <div className="flex flex-wrap items-center gap-2">
                    {c.shot_id && (
                      <button
                        type="button"
                        disabled={reworkingCommentId === c.id}
                        onClick={() => void handleReworkShotFromComment(c.id)}
                        className="btn-mercury inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-[11.5px] font-semibold disabled:opacity-60"
                      >
                        {reworkingCommentId === c.id ? (
                          <Loader2 className="h-3.5 w-3.5 animate-spin" />
                        ) : (
                          <Sparkles className="h-3.5 w-3.5" />
                        )}
                        {c.after_preview_url
                          ? `重新精修对比 Shot #${c.shot_index || ""}`
                          : `带此批注一键局部重抽 ${c.shot_index ? `Shot #${c.shot_index}` : "本镜"}`}
                      </button>
                    )}
                    <button
                      type="button"
                      onClick={() => void handleToggleComment(c.id, !c.resolved)}
                      className={`inline-flex items-center gap-1 rounded-lg border px-3 py-1.5 text-[11.5px] font-medium ${
                        c.resolved
                          ? "border-emerald-500/40 bg-emerald-500/12 text-emerald-300"
                          : "border-[var(--border-strong)] bg-white/[0.03] text-[var(--text-secondary)] hover:text-white"
                      }`}
                    >
                      {c.resolved ? (
                        <>
                          <CheckCircle2 className="h-3.5 w-3.5" />
                          已解决
                        </>
                      ) : (
                        <>
                          <ShieldAlert className="h-3.5 w-3.5 text-amber-300" />
                          标记已解决
                        </>
                      )}
                    </button>
                  </div>
                </div>

                {/* Before / After 修改前后交互式对比抽屉 */}
                <BeforeAfterCompareDrawer
                  comment={c}
                  applying={applyingCommentId === c.id}
                  onApply={() => void handleApplyRework(c.id)}
                />
              </div>
            ))}
          </div>
        )}
      </div>

      {/* 客户确认锁定 SHA-256 里程碑凭证墙 */}
      {overview && overview.certificates.length > 0 && (
        <div className="rounded-2xl border border-emerald-500/35 bg-emerald-500/[0.05] p-5 space-y-2.5">
          <div className="flex items-center gap-2 text-[14px] font-semibold text-emerald-300">
            <Lock className="h-4 w-4" />
            不可篡改里程碑锁定存证（{overview.certificates.length} 份）
          </div>
          {overview.certificates.map((cert) => (
            <div
              key={cert.certificate_id}
              className="rounded-xl border border-emerald-500/25 bg-[#0c0d11] p-3 text-[12px]"
            >
              <div className="flex flex-wrap items-center justify-between gap-2">
                <span className="font-semibold text-white">
                  {cert.approved_by} 已确认锁定「{MILESTONE_NAMES[cert.milestone]}」
                </span>
                <span className="font-mono text-[11px] text-emerald-300">{cert.certificate_id}</span>
              </div>
              <div className="mt-1 text-[var(--text-secondary)]">{cert.approval_note}</div>
              <div className="mt-1 font-mono text-[11px] text-[var(--text-muted)]">
                SHA-256: {cert.sha256_digest} · 锁定时间 {cert.locked_at}
              </div>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
