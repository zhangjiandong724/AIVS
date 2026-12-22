"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { useParams } from "next/navigation";
import {
  AlertTriangle,
  CheckCircle2,
  Crosshair,
  Loader2,
  Lock,
  MessageSquarePlus,
  Pause,
  Play,
  RotateCcw,
  Send,
  ShieldCheck,
  Volume2,
  VolumeX,
} from "lucide-react";
import { ApiClientError, api, mediaAbsoluteUrl } from "@/lib/api";
import type { PublicReviewPortalPayload, ReviewCommentItem } from "@/lib/types";

const MILESTONE_LABELS: Record<string, string> = {
  animatic: "动态故事板预演 (Animatic)",
  rough_cut: "商业精剪初版 (Rough Cut)",
  final_cut: "最终交付母版 (Final Cut)",
};

function fmtTimecode(sec: number): string {
  const safe = Math.max(0, sec);
  const mm = Math.floor(safe / 60);
  const ss = Math.floor(safe % 60);
  const ms = Math.floor((safe - Math.floor(safe)) * 1000);
  return `${String(mm).padStart(2, "0")}:${String(ss).padStart(2, "0")}.${String(ms).padStart(3, "0")}`;
}

export default function ExternalClientReviewPage() {
  const params = useParams<{ token: string }>();
  const token = typeof params?.token === "string" ? params.token : "";

  const [data, setData] = useState<PublicReviewPortalPayload | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);

  const videoRef = useRef<HTMLVideoElement | null>(null);
  const [playing, setPlaying] = useState(false);
  const [curSec, setCurSec] = useState(0);
  const [durSec, setDurSec] = useState(10);
  const [localAudioSync, setLocalAudioSync] = useState(true);
  const [muted, setMuted] = useState(false);

  // 打点状态
  const [pinCoord, setPinCoord] = useState<{ x: number; y: number } | null>(null);
  const [pinTimeMs, setPinTimeMs] = useState<number>(0);
  const [authorName, setAuthorName] = useState("");
  const [commentText, setCommentText] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [activeCommentId, setActiveCommentId] = useState<string | null>(null);
  const [toast, setToast] = useState<{ kind: "ok" | "err" | "warn"; text: string } | null>(null);
  const [wmPhase, setWmPhase] = useState(0);

  const loadPortal = useCallback(async () => {
    if (!token) return;
    try {
      const res = await api.getPublicReviewPortal(token);
      setData(res);
      setDurSec(Math.max(1, res.duration_ms / 1000));
      setAuthorName((prev) => prev || res.client_name);
      setErrorMsg(null);
    } catch (e) {
      setErrorMsg(e instanceof ApiClientError ? e.message : "审片链接加载失败或已失效");
    } finally {
      setLoading(false);
    }
  }, [token]);

  useEffect(() => {
    void loadPortal();
  }, [loadPortal]);

  // 缓慢飘移的防截屏动态水印动画
  useEffect(() => {
    const id = setInterval(() => {
      setWmPhase((p) => (p + 1) % 360);
    }, 180);
    return () => clearInterval(id);
  }, []);

  // 60fps 翡翠绿进度条刷新
  useEffect(() => {
    let raf = 0;
    const tick = () => {
      const el = videoRef.current;
      if (el) {
        setCurSec(el.currentTime);
        if (el.duration && Number.isFinite(el.duration)) setDurSec(el.duration);
      }
      if (playing) raf = requestAnimationFrame(tick);
    };
    if (playing) raf = requestAnimationFrame(tick);
    return () => {
      if (raf) cancelAnimationFrame(raf);
    };
  }, [playing]);

  async function togglePlay() {
    const el = videoRef.current;
    if (!el || !data) return;
    if (playing) {
      el.pause();
      setPlaying(false);
      if (localAudioSync) {
        void api.controlLocalAudioDeck(data.project_id, { action: "pause" }).catch(() => undefined);
      }
    } else {
      const posMs = Math.round(el.currentTime * 1000);
      await el.play().catch(() => undefined);
      setPlaying(true);
      if (localAudioSync && !muted && data.sync_audio_media_id) {
        void api
          .controlLocalAudioDeck(data.project_id, {
            action: "play",
            media_id: data.sync_audio_media_id,
            position_ms: posMs,
          })
          .catch(() => undefined);
      }
    }
  }

  function seekTo(sec: number) {
    const el = videoRef.current;
    if (!el || !data) return;
    const clamped = Math.max(0, Math.min(durSec, sec));
    el.currentTime = clamped;
    setCurSec(clamped);
    setPinTimeMs(Math.round(clamped * 1000));
    if (localAudioSync && !muted && data.sync_audio_media_id) {
      void api
        .controlLocalAudioDeck(data.project_id, {
          action: "seek",
          media_id: data.sync_audio_media_id,
          position_ms: Math.round(clamped * 1000),
          auto_play: playing,
        })
        .catch(() => undefined);
    }
  }

  function handleCanvasClick(e: React.MouseEvent<HTMLDivElement>) {
    const el = videoRef.current;
    if (el && playing) {
      el.pause();
      setPlaying(false);
      if (localAudioSync && data) {
        void api.controlLocalAudioDeck(data.project_id, { action: "pause" }).catch(() => undefined);
      }
    }
    const rect = e.currentTarget.getBoundingClientRect();
    const x = Math.max(0, Math.min(1, (e.clientX - rect.left) / Math.max(1, rect.width)));
    const y = Math.max(0, Math.min(1, (e.clientY - rect.top) / Math.max(1, rect.height)));
    const nowMs = Math.round((el?.currentTime ?? curSec) * 1000);
    setPinCoord({ x: Number(x.toFixed(4)), y: Number(y.toFixed(4)) });
    setPinTimeMs(nowMs);
    setToast({
      kind: "ok",
      text: `已在 ${fmtTimecode(nowMs / 1000)} 画面坐标 (${(x * 100).toFixed(0)}%, ${(y * 100).toFixed(0)}%) 打点，请在右侧输入修改意见。`,
    });
  }

  async function handleSubmitComment(e: React.FormEvent) {
    e.preventDefault();
    if (!commentText.trim() || !token) return;
    setSubmitting(true);
    try {
      const created = await api.submitPortalPinComment(token, {
        timestamp_ms: pinTimeMs || Math.round(curSec * 1000),
        coord_x_norm: pinCoord?.x ?? null,
        coord_y_norm: pinCoord?.y ?? null,
        author_name: authorName.trim() || undefined,
        comment_text: commentText.trim(),
      });
      setCommentText("");
      setPinCoord(null);
      setActiveCommentId(created.id);
      setToast({
        kind: "ok",
        text: `批注已实时回流制片工作台！自动锁定 ${created.shot_index ? `Shot #${created.shot_index}` : "时间轴"} (${created.timecode_str})`,
      });
      await loadPortal();
    } catch (err) {
      setToast({ kind: "err", text: err instanceof ApiClientError ? err.message : "提交批注失败" });
    } finally {
      setSubmitting(false);
    }
  }

  async function handleRequestRevision() {
    if (!token) return;
    setSubmitting(true);
    try {
      const res = await api.submitPortalRevisionRound(
        token,
        "客户完成本轮帧级批注，申请进入修改返工"
      );
      setToast({
        kind: res.over_limit_alert ? "warn" : "ok",
        text: res.alert_message,
      });
      await loadPortal();
    } catch (err) {
      setToast({ kind: "err", text: err instanceof ApiClientError ? err.message : "提交改稿请求失败" });
    } finally {
      setSubmitting(false);
    }
  }

  async function handleApproveLock() {
    if (!token) return;
    setSubmitting(true);
    try {
      const cert = await api.approvePortalMilestoneLock(token, {
        approved_by: authorName.trim() || undefined,
        approval_note: "客户在外部审片门户确认无误，正式锁定本阶段交付里程碑。",
      });
      setToast({
        kind: "ok",
        text: `里程碑锁定成功！不可篡改凭证 SHA-256: ${cert.sha256_digest.slice(0, 16)}…`,
      });
      await loadPortal();
    } catch (err) {
      setToast({ kind: "err", text: err instanceof ApiClientError ? err.message : "锁定失败" });
    } finally {
      setSubmitting(false);
    }
  }

  function jumpToComment(c: ReviewCommentItem) {
    setActiveCommentId(c.id);
    seekTo(c.timestamp_ms / 1000);
    if (c.coord_x_norm !== null && c.coord_y_norm !== null) {
      setPinCoord({ x: c.coord_x_norm, y: c.coord_y_norm });
    }
  }

  if (loading) {
    return (
      <div className="flex min-h-screen items-center justify-center bg-[#0B0C0E] text-[#E6E8EE]">
        <Loader2 className="mr-2 h-5 w-5 animate-spin text-[#F2C94C]" />
        正在安全验证加密审片链接…
      </div>
    );
  }

  if (errorMsg || !data) {
    return (
      <div className="flex min-h-screen items-center justify-center bg-[#0B0C0E] p-6 text-[#E6E8EE]">
        <div className="max-w-md rounded-2xl border border-rose-500/40 bg-[#121317] p-6 text-center space-y-3">
          <AlertTriangle className="mx-auto h-8 w-8 text-rose-400" />
          <h1 className="text-[18px] font-semibold">审片外链不可访问</h1>
          <p className="text-[13.5px] text-[#9AA1B2]">{errorMsg || "链接已过期或已被制片方吊销。"}</p>
        </div>
      </div>
    );
  }

  const pct = durSec > 0 ? Math.min(100, (curSec / durSec) * 100) : 0;
  const wmLeft = 10 + ((wmPhase * 0.45) % 42);
  const wmTop = 22 + Math.sin(wmPhase * 0.08) * 14;

  return (
    <div className="min-h-screen bg-[#0B0C0E] text-[#ECEFF5]">
      {/* 顶栏 */}
      <header className="sticky top-0 z-30 border-b border-[#1F222B] bg-[#0B0C0E]/92 backdrop-blur-md">
        <div className="mx-auto flex max-w-7xl flex-wrap items-center justify-between gap-3 px-4 py-3">
          <div className="flex items-center gap-3">
            <div className="flex h-8 w-8 items-center justify-center rounded-lg border border-[#F2C94C]/40 bg-[#F2C94C]/10 text-[12px] font-bold text-[#F2C94C]">
              AV
            </div>
            <div>
              <div className="flex flex-wrap items-center gap-2">
                <h1 className="text-[15px] font-semibold">{data.project_title}</h1>
                <span className="rounded-full border border-emerald-500/35 bg-emerald-500/10 px-2 py-0.5 text-[11px] text-emerald-300">
                  {MILESTONE_LABELS[data.milestone] || data.milestone}
                </span>
              </div>
              <div className="text-[11.5px] text-[#8E95A5]">
                受邀审片客户：{data.client_name} · 免费修改额度：已用 {data.revision_count} / {data.max_free_revisions} 轮
              </div>
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-2.5">
            <button
              type="button"
              disabled={submitting}
              onClick={() => void handleRequestRevision()}
              className="inline-flex items-center gap-1.5 rounded-xl border border-[#2C3140] bg-[#14161D] px-3.5 py-2 text-[12.5px] font-medium text-[#D6DCE8] hover:border-[#F2C94C]/50 hover:text-white disabled:opacity-50"
            >
              <MessageSquarePlus className="h-3.5 w-3.5 text-[#F2C94C]" />
              提交本轮修改（第 {data.revision_count + 1} 轮）
            </button>
            <button
              type="button"
              disabled={submitting || data.milestone_locked}
              onClick={() => void handleApproveLock()}
              className="btn-mercury inline-flex items-center gap-1.5 rounded-xl px-4 py-2 text-[12.5px] font-semibold disabled:opacity-60"
            >
              {data.milestone_locked ? (
                <>
                  <ShieldCheck className="h-4 w-4" />
                  已确认锁定里程碑
                </>
              ) : (
                <>
                  <Lock className="h-3.5 w-3.5" />
                  确认锁定本阶段
                </>
              )}
            </button>
          </div>
        </div>
      </header>

      <main className="mx-auto max-w-7xl space-y-4 px-4 py-5">
        {/* 超次变更警告横幅 */}
        {data.over_revision_limit && (
          <div className="rounded-xl border border-amber-500/45 bg-amber-500/10 px-4 py-3 text-[13px] text-amber-200">
            <div className="flex items-center gap-2 font-semibold">
              <AlertTriangle className="h-4 w-4 text-amber-400" />
              合同超次修改提醒（当前第 {data.revision_count} 轮，免费额度 {data.max_free_revisions} 轮）
            </div>
            <p className="mt-1 text-[12.5px] text-amber-100/90">
              系统已自动生成 {data.change_orders.length} 份商业变更增补单，最新增补单{" "}
              <span className="font-mono font-semibold">{data.change_orders[0]?.change_order_id}</span>{" "}
              建议增补费 <strong>¥{data.change_orders[0]?.suggested_fee_cny.toLocaleString()}</strong>。
            </p>
          </div>
        )}

        {/* 里程碑锁稿 SHA-256 不可篡改凭证 */}
        {data.lock_certificate && (
          <div className="rounded-xl border border-emerald-500/40 bg-emerald-500/10 px-4 py-3 text-[12.5px] text-emerald-200">
            <div className="flex items-center gap-2 font-semibold">
              <CheckCircle2 className="h-4 w-4 text-emerald-400" />
              里程碑已由「{data.lock_certificate.approved_by}」确认锁定 · 凭证号 {data.lock_certificate.certificate_id}
            </div>
            <div className="mt-1 font-mono text-[11px] text-emerald-300/90">
              SHA-256: {data.lock_certificate.sha256_digest}
            </div>
          </div>
        )}

        {toast && (
          <div
            className={`rounded-xl border px-4 py-2.5 text-[12.5px] ${
              toast.kind === "err"
                ? "border-rose-500/40 bg-rose-500/10 text-rose-200"
                : toast.kind === "warn"
                  ? "border-amber-500/45 bg-amber-500/10 text-amber-200"
                  : "border-emerald-500/35 bg-emerald-500/10 text-emerald-200"
            }`}
          >
            {toast.text}
          </div>
        )}

        <div className="grid grid-cols-1 gap-5 lg:grid-cols-12">
          {/* 左侧：带动态水印与画面打点画布的审片播放器 */}
          <div className="space-y-3 lg:col-span-7">
            <div className="rounded-2xl border border-[#1F222B] bg-[#121317] p-4">
              <div className="mb-2 flex items-center justify-between text-[12px] text-[#8E95A5]">
                <span className="inline-flex items-center gap-1.5">
                  <Crosshair className="h-3.5 w-3.5 text-[#F2C94C]" />
                  暂停或直接点击画面任意位置打点批注（自动定位至本地镜头）
                </span>
                <span className="font-mono text-emerald-300">{fmtTimecode(curSec)}</span>
              </div>

              <div
                onClick={handleCanvasClick}
                className="relative mx-auto flex max-h-[540px] cursor-crosshair justify-center overflow-hidden rounded-xl bg-black select-none"
              >
                <video
                  ref={videoRef}
                  src={mediaAbsoluteUrl(data.stream_url) || undefined}
                  muted={localAudioSync || muted}
                  playsInline
                  preload="metadata"
                  onEnded={() => setPlaying(false)}
                  className="max-h-[540px] w-auto object-contain"
                />

                {/* 动态游走半透明防泄密水印 */}
                <div
                  className="pointer-events-none absolute whitespace-nowrap rounded-lg bg-black/25 px-3 py-1.5 text-[13px] font-semibold tracking-wider text-white/40 backdrop-blur-[1px]"
                  style={{
                    left: `${wmLeft}%`,
                    top: `${wmTop}%`,
                    transform: "rotate(-16deg)",
                    transition: "left 0.18s linear, top 0.18s linear",
                  }}
                >
                  {data.watermark_text}
                </div>

                {/* 当前画面打点 Pin */}
                {pinCoord && (
                  <div
                    className="pointer-events-none absolute -translate-x-1/2 -translate-y-1/2"
                    style={{ left: `${pinCoord.x * 100}%`, top: `${pinCoord.y * 100}%` }}
                  >
                    <div className="flex h-7 w-7 items-center justify-center rounded-full border-2 border-white bg-rose-500/90 text-[11px] font-bold text-white shadow-[0_0_16px_rgba(244,63,94,0.85)]">
                      ●
                    </div>
                  </div>
                )}
              </div>

              {/* 60fps 翡翠绿进度条 + 批注时间钉 */}
              <div className="mt-4 space-y-2.5">
                <div
                  role="slider"
                  aria-valuenow={Math.round(pct)}
                  aria-valuemin={0}
                  aria-valuemax={100}
                  tabIndex={0}
                  onClick={(e) => {
                    const rect = e.currentTarget.getBoundingClientRect();
                    const r = Math.max(0, Math.min(1, (e.clientX - rect.left) / Math.max(1, rect.width)));
                    seekTo(r * durSec);
                  }}
                  className="relative h-2.5 w-full cursor-pointer rounded-full bg-white/[0.1]"
                >
                  <div
                    className="h-full rounded-full"
                    style={{
                      width: `${pct}%`,
                      background: "linear-gradient(90deg, #10B981, #34D399)",
                    }}
                  />
                  {data.comments.map((c) => {
                    const leftPct = durSec > 0 ? Math.min(99, Math.max(1, (c.timestamp_ms / 1000 / durSec) * 100)) : 0;
                    return (
                      <span
                        key={c.id}
                        title={`${c.timecode_str} · ${c.author_name}: ${c.comment_text}`}
                        className={`absolute top-1/2 h-3.5 w-2 -translate-x-1/2 -translate-y-1/2 rounded-full border border-black ${
                          c.resolved ? "bg-emerald-400" : "bg-[#F2C94C]"
                        }`}
                        style={{ left: `${leftPct}%` }}
                      />
                    );
                  })}
                </div>

                <div className="flex flex-wrap items-center justify-between gap-2 text-[12px]">
                  <div className="flex items-center gap-2">
                    <button
                      type="button"
                      onClick={() => void togglePlay()}
                      className="btn-mercury inline-flex items-center gap-1 rounded-lg px-3 py-1.5 text-[12px] font-semibold"
                    >
                      {playing ? <Pause className="h-3.5 w-3.5" /> : <Play className="h-3.5 w-3.5" />}
                      {playing ? "暂停" : "播放"}
                    </button>
                    <button
                      type="button"
                      onClick={() => {
                        if (videoRef.current) videoRef.current.pause();
                        setPlaying(false);
                        seekTo(0);
                      }}
                      className="rounded-lg border border-[#2C3140] p-1.5 text-[#9AA1B2] hover:text-white"
                    >
                      <RotateCcw className="h-3.5 w-3.5" />
                    </button>
                    <span className="font-mono text-[#E6E8EE]">
                      {fmtTimecode(curSec)} / {fmtTimecode(durSec)}
                    </span>
                  </div>

                  <button
                    type="button"
                    onClick={() => {
                      const next = !localAudioSync;
                      setLocalAudioSync(next);
                      setMuted(false);
                      if (!next) {
                        void api.controlLocalAudioDeck(data.project_id, { action: "stop" }).catch(() => undefined);
                      }
                    }}
                    className={`inline-flex items-center gap-1 rounded-md border px-2.5 py-1 text-[11.5px] ${
                      localAudioSync
                        ? "border-emerald-500/40 bg-emerald-500/12 text-emerald-300"
                        : "border-[#2C3140] text-[#8E95A5]"
                    }`}
                  >
                    {muted ? <VolumeX className="h-3.5 w-3.5" /> : <Volume2 className="h-3.5 w-3.5" />}
                    本机声卡同步: {localAudioSync ? "开" : "关"}
                  </button>
                </div>
              </div>
            </div>
          </div>

          {/* 右侧：帧级打点表单 + 批注列表 */}
          <div className="space-y-4 lg:col-span-5">
            <form
              onSubmit={handleSubmitComment}
              className="rounded-2xl border border-[#1F222B] bg-[#121317] p-4 space-y-3"
            >
              <div className="flex items-center justify-between">
                <h2 className="text-[14px] font-semibold">提交帧级打点批注</h2>
                <span className="rounded-md bg-white/[0.06] px-2 py-0.5 font-mono text-[11.5px] text-[#F2C94C]">
                  {fmtTimecode((pinTimeMs || Math.round(curSec * 1000)) / 1000)}
                  {pinCoord ? ` · (${(pinCoord.x * 100).toFixed(0)}%, ${(pinCoord.y * 100).toFixed(0)}%)` : ""}
                </span>
              </div>
              <input
                type="text"
                value={authorName}
                onChange={(e) => setAuthorName(e.target.value)}
                placeholder="您的姓名 / 职位（如：品牌总监王总）"
                className="w-full rounded-lg border border-[#262A36] bg-[#0B0C0E] px-3 py-2 text-[13px] text-white outline-none focus:border-[#F2C94C]"
              />
              <textarea
                rows={3}
                value={commentText}
                onChange={(e) => setCommentText(e.target.value)}
                placeholder="输入修改意见（例如：此处机身反光略强，建议压暗左上角高光并微调字幕）…"
                className="w-full rounded-lg border border-[#262A36] bg-[#0B0C0E] px-3 py-2 text-[13px] text-white outline-none focus:border-[#F2C94C]"
              />
              <button
                type="submit"
                disabled={submitting || !commentText.trim()}
                className="btn-mercury inline-flex w-full items-center justify-center gap-2 rounded-xl py-2.5 text-[13px] font-semibold disabled:opacity-50"
              >
                <Send className="h-3.5 w-3.5" />
                提交打点批注（实时回流制片台）
              </button>
            </form>

            <div className="rounded-2xl border border-[#1F222B] bg-[#121317] p-4">
              <h2 className="text-[14px] font-semibold">
                帧级打点批注列表（{data.comments.length} 条）
              </h2>
              <div className="mt-3 max-h-[420px] space-y-2 overflow-y-auto pr-1">
                {data.comments.length === 0 ? (
                  <p className="py-6 text-center text-[12.5px] text-[#7D8596]">
                    暂无批注，点击左侧视频画面任意位置即可帧级打点。
                  </p>
                ) : (
                  data.comments.map((c) => (
                    <button
                      key={c.id}
                      type="button"
                      onClick={() => jumpToComment(c)}
                      className={`w-full rounded-xl border p-3 text-left transition ${
                        activeCommentId === c.id
                          ? "border-emerald-500/50 bg-emerald-500/[0.08]"
                          : "border-[#222632] bg-[#0C0D11] hover:border-[#343A4C]"
                      }`}
                    >
                      <div className="flex flex-wrap items-center justify-between gap-2 text-[11.5px]">
                        <div className="flex items-center gap-1.5">
                          <span className="rounded bg-[#F2C94C]/15 px-1.5 py-0.5 font-mono font-semibold text-[#F2C94C]">
                            {c.timecode_str}
                          </span>
                          {c.shot_index !== null && (
                            <span className="rounded bg-white/[0.08] px-1.5 py-0.5 font-mono text-white">
                              Shot #{c.shot_index}
                            </span>
                          )}
                          <span className="text-[#9AA1B2]">{c.author_name}</span>
                        </div>
                        <span className={c.resolved ? "text-emerald-300" : "text-amber-300"}>
                          {c.resolved ? "已处理" : "待处理"}
                        </span>
                      </div>
                      <p className="mt-1.5 text-[13px] leading-relaxed text-[#E6E8EE]">{c.comment_text}</p>
                    </button>
                  ))
                )}
              </div>
            </div>
          </div>
        </div>
      </main>
    </div>
  );
}
