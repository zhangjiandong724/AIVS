"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  ArrowRight,
  Check,
  CheckCircle2,
  Clapperboard,
  Cpu,
  Eye,
  Film,
  FolderOpen,
  Image as ImageIcon,
  KeyRound,
  Play,
  RefreshCw,
  Scissors,
  Sparkles,
  Video,
  Wand2,
} from "lucide-react";
import { api, mediaAbsoluteUrl } from "@/lib/api";
import { formatCny } from "@/lib/labels";
import type {
  HybridMixStyle,
  HybridShotItem,
  HybridStudioOverview,
  ProjectItem,
  ShotSourceMode,
} from "@/lib/types";

const MIX_STYLE_OPTIONS: Array<{
  id: HybridMixStyle;
  label: string;
  desc: string;
}> = [
  {
    id: "balanced_hybrid",
    label: "平衡四源混剪（推荐）",
    desc: "原片实剪 + 实拍图 I2V + 25% AI 创意奇观 + 4080 稳健虚摄",
  },
  {
    id: "real_footage_first",
    label: "实拍优先 · 极低成本",
    desc: "70%+ 走原片与 4080 虚摄（¥0），仅开场/高潮加 AI 点睛",
  },
  {
    id: "ai_cinema_heavy",
    label: "AI 4A 大片特效为主",
    desc: "强概念创意特效与图生视频拉满冲击力，实拍锚图保真",
  },
];

const PROMPT_INSPIRATIONS = [
  "黑金影棚高定质感：前 3 秒悬念慢动作抓人，中段穿插真实原片高光与微距 AI 光影粒子转场，人物/产品特写保真，尾版克制大气收尾。",
  "快节奏探店与燃感宣传片：开场用最抓眼的现场动态直切，搭配环绕与推近运镜制造空间纵深感，加入一段超现实视觉转场引爆记忆点。",
  "4A 品牌形象大片：强情绪光影反差，先用 AI 创意概念空镜建立高级基调，再无缝过渡到真实门店环境与核心产品工艺细节。",
];

const SOURCE_BADGE_STYLE: Record<ShotSourceMode, string> = {
  real_video_clip: "border-sky-500/40 bg-sky-500/15 text-sky-300",
  i2v_from_photo: "border-violet-500/40 bg-violet-500/15 text-violet-300",
  ai_creative_t2v: "border-emerald-500/40 bg-emerald-500/15 text-emerald-300",
  photo_cinema_motion: "border-[var(--accent-border)] bg-[var(--accent-surface)] text-[var(--accent-bright)]",
};

interface CreativeHybridStudioPanelProps {
  project: ProjectItem;
  onOpenFileDrawer: () => void;
  onOpenKeyVaultDrawer?: () => void;
  onJumpToAudioLock: () => void;
  onJumpToDelivery: () => void;
  onRefreshAll: () => Promise<void>;
  onNotify: (msg: string, tone?: "info" | "ok" | "error") => void;
}

export function CreativeHybridStudioPanel({
  project,
  onOpenFileDrawer,
  onOpenKeyVaultDrawer,
  onJumpToAudioLock,
  onJumpToDelivery,
  onRefreshAll,
  onNotify,
}: CreativeHybridStudioPanelProps) {
  const [overview, setOverview] = useState<HybridStudioOverview | null>(null);
  const [loading, setLoading] = useState(true);
  const [selectedMediaIds, setSelectedMediaIds] = useState<string[]>([]);
  const [creativePrompt, setCreativePrompt] = useState(
    project.brief_text?.trim()
      ? `${project.brief_text.trim()}\n希望结合实拍图、原片视频与 AI 创意特效转场，打造有故事张力的电影级广告宣传片。`
      : PROMPT_INSPIRATIONS[0]
  );
  const [mixStyle, setMixStyle] = useState<HybridMixStyle>("balanced_hybrid");
  const [targetSec, setTargetSec] = useState<number>(
    Math.max(15, Math.min(120, Math.round((project.target_duration_ms || 30000) / 1000)))
  );
  const [preferT2iMotion, setPreferT2iMotion] = useState(true);

  const [indexing, setIndexing] = useState(false);
  const [planning, setPlanning] = useState(false);
  const [patchingShotId, setPatchingShotId] = useState<string | null>(null);
  const [expandedPromptShotId, setExpandedPromptShotId] = useState<string | null>(null);

  // 异步四源混合生产状态
  const [producingJobId, setProducingJobId] = useState<string | null>(null);
  const [produceProgress, setProduceProgress] = useState<number>(0);
  const [produceMessage, setProduceMessage] = useState<string>("");
  const pollTimerRef = useRef<ReturnType<typeof setInterval> | null>(null);

  const loadOverview = useCallback(async () => {
    setLoading(true);
    try {
      const data = await api.getHybridOverview(project.id);
      setOverview(data);
      setSelectedMediaIds((prev) =>
        prev.length > 0 ? prev : data.media_pool.slice(0, 16).map((m) => m.media_id)
      );
    } catch (err) {
      onNotify(err instanceof Error ? err.message : "加载 3.0 创意混剪引擎失败", "error");
    } finally {
      setLoading(false);
    }
  }, [project.id, onNotify]);

  useEffect(() => {
    void loadOverview();
    return () => {
      if (pollTimerRef.current) clearInterval(pollTimerRef.current);
    };
  }, [loadOverview]);

  const imagePool = useMemo(
    () => (overview?.media_pool || []).filter((m) => m.media_kind === "image"),
    [overview]
  );
  const videoPool = useMemo(
    () => (overview?.media_pool || []).filter((m) => m.media_kind === "video"),
    [overview]
  );

  const toggleMediaSelect = (mid: string) => {
    setSelectedMediaIds((prev) =>
      prev.includes(mid) ? prev.filter((x) => x !== mid) : [...prev, mid]
    );
  };

  const handleIndexMedia = async (forceReindex = false) => {
    if (!overview || overview.media_pool.length === 0) {
      onNotify("素材库尚无图片或视频，请先点击「存/传新素材」导入", "error");
      return;
    }
    setIndexing(true);
    try {
      const ids = selectedMediaIds.length > 0 ? selectedMediaIds : overview.media_pool.map((m) => m.media_id);
      const res = await api.indexHybridMedia(project.id, {
        media_ids: ids,
        creative_context: creativePrompt,
        force_reindex: forceReindex,
      });
      setOverview(res.overview);
      onNotify(
        `已完成 ${res.indexed_count} 项素材理解（图 ${res.image_count} / 视频 ${res.video_count} · ${
          res.cloud_vision_used ? `聚合站云端视觉 ${res.vision_model}` : "本机零成本像素/时间码分析"
        } · 实耗 ${formatCny(res.total_cost_cny)}）`,
        "ok"
      );
      if (res.warnings.length > 0) {
        onNotify(res.warnings[0], "info");
      }
    } catch (err) {
      onNotify(err instanceof Error ? err.message : "AI 素材索引失败", "error");
    } finally {
      setIndexing(false);
    }
  };

  const handleGenerateHybridPlan = async () => {
    if (!creativePrompt.trim()) {
      onNotify("请先填写你的创意提示词或商业构想", "error");
      return;
    }
    setPlanning(true);
    try {
      const res = await api.generateHybridPlan(project.id, {
        creative_prompt: creativePrompt.trim(),
        media_ids: selectedMediaIds.length > 0 ? selectedMediaIds : undefined,
        mix_style: mixStyle,
        target_duration_sec: targetSec,
        auto_index_missing: true,
      });
      setOverview(res.overview);
      await onRefreshAll();
      onNotify(
        `已生成「${res.concept_title}」（v${res.version_no} · 共 ${res.overview.shots.length} 镜 · ${res.llm_provider}/${res.llm_model}）`,
        "ok"
      );
    } catch (err) {
      onNotify(err instanceof Error ? err.message : "创意混剪分镜生成失败", "error");
    } finally {
      setPlanning(false);
    }
  };

  const handlePatchShot = async (
    shot: HybridShotItem,
    patch: Parameters<typeof api.patchHybridShot>[2]
  ) => {
    setPatchingShotId(shot.shot_id);
    try {
      const updated = await api.patchHybridShot(project.id, shot.shot_id, patch);
      setOverview(updated);
      onNotify(`已更新镜 #${shot.order_index + 1} 生产配置`, "ok");
    } catch (err) {
      onNotify(err instanceof Error ? err.message : "修改镜头来源失败", "error");
    } finally {
      setPatchingShotId(null);
    }
  };

  const handleProduce = async (shotIds?: string[]) => {
    if (!overview || overview.shots.length === 0) {
      onNotify("请先生成 3.0 创意混剪分镜", "error");
      return;
    }
    try {
      const res = await api.submitHybridProduction(project.id, {
        shot_ids: shotIds,
        prefer_t2i_plus_motion: preferT2iMotion,
        auto_lock_animatic: true,
      });
      setProducingJobId(res.job_id);
      setProduceProgress(6);
      setProduceMessage("正在启动四源混合镜头生产流水线...");
      onNotify(
        shotIds ? "已派发单镜四源混合重产任务" : "已派发全片四源混合生产任务（实时进度见绿色进度条）",
        "ok"
      );

      if (pollTimerRef.current) clearInterval(pollTimerRef.current);
      pollTimerRef.current = setInterval(async () => {
        try {
          const job = await api.getJob(res.job_id);
          setProduceProgress(job.progress_pct || 10);
          if (job.status === "succeeded") {
            if (pollTimerRef.current) clearInterval(pollTimerRef.current);
            setProducingJobId(null);
            setProduceProgress(100);
            setProduceMessage("全部混合镜头生产完成并已自动定稿！");
            await loadOverview();
            await onRefreshAll();
            onNotify("AIVS 3.0 四源混合镜头生产完成！可直接预览或前往 Step 6 合成成片。", "ok");
          } else if (job.status === "failed" || job.status === "cancelled") {
            if (pollTimerRef.current) clearInterval(pollTimerRef.current);
            setProducingJobId(null);
            setProduceMessage(job.error_message || "任务失败");
            onNotify(`四源生产中断：${job.error_message || "请检查 API Key 或预算"}`, "error");
          } else {
            setProduceMessage(`正在执行四源混合生产（${job.progress_pct}%）...`);
          }
        } catch {
          // 忽略偶发轮询抖动
        }
      }, 1200);
    } catch (err) {
      onNotify(err instanceof Error ? err.message : "派发混合生产失败", "error");
    }
  };

  if (loading && !overview) {
    return (
      <div className="py-16 text-center text-[13.5px] text-[var(--text-muted)]">
        正在载入 AIVS 3.0 多模态创意理解与四源混剪导演台...
      </div>
    );
  }

  const ready = overview?.engine_readiness;
  const counts = overview?.cost_summary.counts_by_source;
  const producedCount = (overview?.shots || []).filter((s) => Boolean(s.selected_take_stream_url)).length;

  return (
    <div className="space-y-6">
      {/* 顶栏：AIVS 3.0 聚合站多模态引擎就绪度条 */}
      <div className="rounded-2xl border border-[var(--border-strong)] bg-[#111217] p-4">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <div className="flex flex-wrap items-center gap-2">
              <span className="inline-flex items-center gap-1.5 rounded-full border border-emerald-500/40 bg-emerald-500/15 px-2.5 py-0.5 text-[11px] font-semibold text-emerald-300">
                <Sparkles className="h-3 w-3" />
                AIVS 3.0 创意混剪引擎
              </span>
              <h2 className="text-[16px] font-semibold text-[var(--text-primary)]">
                实拍图 + 原片视频 + AI 创意生成 · 四源混合制片台
              </h2>
            </div>
            <p className="mt-1 text-[12.5px] text-[var(--text-muted)]">
              打破“静态图幻灯片”瓶颈：先让 AI 看懂你的实拍图与原片高光秒数，再结合你的创意提示词自动混排原片实剪、图生视频、AI 特效空镜与 4080 虚摄。
            </p>
          </div>
          {onOpenKeyVaultDrawer && (
            <button
              type="button"
              onClick={onOpenKeyVaultDrawer}
              className="inline-flex shrink-0 items-center gap-1.5 rounded-full border border-[var(--accent-border)] bg-[var(--accent-surface)] px-3.5 py-1.5 text-[12px] font-medium text-[var(--accent-bright)] transition-colors hover:bg-[var(--accent-surface)]/80"
            >
              <KeyRound className="h-3.5 w-3.5" />
              切换聚合站 API 密钥
            </button>
          )}
        </div>

        {ready && (
          <div className="mt-3.5 grid grid-cols-2 gap-2 sm:grid-cols-4">
            {[
              { title: "LLM 创意编剧", item: ready.llm },
              { title: "Vision 看图看视频", item: ready.vision },
              { title: "Image AI 创意生图", item: ready.image },
              { title: "Video 图生/文生视频", item: ready.video },
            ].map(({ title, item }) => (
              <div
                key={title}
                className={`rounded-lg border px-3 py-2 ${
                  item.live
                    ? "border-emerald-500/35 bg-emerald-500/[0.06]"
                    : "border-[var(--border-subtle)] bg-[#0b0c0f]"
                }`}
              >
                <div className="flex items-center justify-between gap-1.5 text-[11.5px] font-medium text-[var(--text-primary)]">
                  <span className="truncate">{title}</span>
                  <span
                    className={`shrink-0 whitespace-nowrap rounded px-1.5 py-0.5 text-[10px] ${
                      item.live ? "bg-emerald-500/20 text-emerald-300" : "bg-white/[0.06] text-[var(--text-muted)]"
                    }`}
                  >
                    {item.live ? "云端在线" : "本地零成本"}
                  </span>
                </div>
                <div className="mt-1 truncate font-mono text-[11px] text-[var(--text-muted)]">
                  {item.provider} / {item.model}
                </div>
              </div>
            ))}
          </div>
        )}
      </div>

      {/* 第一步：多模态素材池（实拍图片 + 原片视频）与 AI 视觉理解 */}
      <section className="rounded-2xl border border-[var(--border-subtle)] bg-[#101116] p-5">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h3 className="flex items-center gap-2 text-[15px] font-semibold text-[var(--text-primary)]">
              <Eye className="h-4 w-4 text-[var(--accent)]" />
              步骤 A · 勾选实拍图与原片视频，让 AI 看懂你的素材库
            </h3>
            <p className="mt-0.5 text-[12.5px] text-[var(--text-muted)]">
              当前可选 {imagePool.length} 张实拍图 + {videoPool.length} 段原片视频（已勾选 {selectedMediaIds.length} 项，未建索引 {overview?.unindexed_media_count ?? 0} 项）
            </p>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <button
              type="button"
              onClick={onOpenFileDrawer}
              className="inline-flex items-center gap-1.5 rounded-full border border-[var(--border-strong)] bg-[#0b0c0e] px-3 py-1.5 text-[12px] text-[var(--text-secondary)] hover:border-[var(--accent-border)] hover:text-[var(--text-primary)]"
            >
              <FolderOpen className="h-3.5 w-3.5 text-[var(--accent)]" />
              存 / 传新图或视频
            </button>
            <button
              type="button"
              disabled={indexing}
              onClick={() => void handleIndexMedia(false)}
              className="btn-mercury inline-flex items-center gap-1.5 rounded-full px-4 py-1.5 text-[12.5px] font-semibold disabled:opacity-50"
            >
              <RefreshCw className={`h-3.5 w-3.5 ${indexing ? "animate-spin" : ""}`} />
              {indexing ? "AI 视觉理解中..." : "AI 一键看图 & 看视频建索引"}
            </button>
          </div>
        </div>

        {(overview?.media_pool || []).length === 0 ? (
          <div className="mt-4 rounded-xl border border-dashed border-[var(--border-strong)] bg-[#0b0c0e] py-8 text-center text-[13px] text-[var(--text-muted)]">
            素材库暂无实拍图片或原片视频。你可以点击右上角「存 / 传新图或视频」导入，也可以直接跳到下方步骤 B 用纯 AI 创意提示词从零生成大片！
          </div>
        ) : (
          <div className="mt-4 grid max-h-[300px] grid-cols-1 gap-2.5 overflow-y-auto pr-1 sm:grid-cols-2 lg:grid-cols-3">
            {(overview?.media_pool || []).map((m) => {
              const checked = selectedMediaIds.includes(m.media_id);
              const thumb = m.thumbnail_url ? mediaAbsoluteUrl(m.thumbnail_url) : null;
              return (
                <button
                  key={m.media_id}
                  type="button"
                  onClick={() => toggleMediaSelect(m.media_id)}
                  className={`flex gap-3 rounded-xl border p-2.5 text-left transition-all ${
                    checked
                      ? "border-[var(--accent-border)] bg-[var(--accent-surface)]/45"
                      : "border-[var(--border-subtle)] bg-[#0c0d11] hover:border-[var(--border-strong)]"
                  }`}
                >
                  <div className="relative h-16 w-16 shrink-0 overflow-hidden rounded-lg bg-[#161820]">
                    {thumb ? (
                      <img src={thumb} alt={m.original_name} className="h-full w-full object-cover" />
                    ) : (
                      <div className="grid h-full w-full place-items-center text-[var(--text-muted)]">
                        {m.media_kind === "video" ? <Video className="h-5 w-5" /> : <ImageIcon className="h-5 w-5" />}
                      </div>
                    )}
                    <span
                      className={`absolute left-1 top-1 rounded px-1 py-0.5 text-[9px] font-bold ${
                        m.media_kind === "video"
                          ? "bg-sky-500/90 text-[#04141f]"
                          : "bg-black/75 text-[var(--text-primary)]"
                      }`}
                    >
                      {m.media_kind === "video" ? "原片" : "实拍"}
                    </span>
                    {checked && (
                      <span className="absolute right-1 top-1 grid h-4 w-4 place-items-center rounded-full bg-emerald-400 text-[#052016]">
                        <Check className="h-2.5 w-2.5" />
                      </span>
                    )}
                  </div>
                  <div className="min-w-0 flex-1">
                    <div className="flex items-center justify-between gap-1">
                      <span className="truncate text-[12px] font-semibold text-[var(--text-primary)]">
                        {m.original_name}
                      </span>
                      {m.hero_score > 0 && (
                        <span className="shrink-0 rounded bg-white/[0.06] px-1.5 py-0.5 text-[10px] font-semibold text-[var(--accent-bright)]">
                          ★ {m.hero_score}
                        </span>
                      )}
                    </div>
                    <p className="mt-1 line-clamp-2 text-[11px] leading-snug text-[var(--text-muted)]">
                      {m.scene_summary}
                    </p>
                    {m.highlight_segments.length > 0 && (
                      <div className="mt-1 truncate text-[10px] text-sky-300">
                        高光实剪：{(m.highlight_segments[0].start_ms / 1000).toFixed(1)}s–
                        {(m.highlight_segments[0].end_ms / 1000).toFixed(1)}s
                      </div>
                    )}
                  </div>
                </button>
              );
            })}
          </div>
        )}
      </section>

      {/* 第二步：创意提示词 + 四源混剪配比 → 导演大脑生成分镜 */}
      <section className="rounded-2xl border border-[var(--border-subtle)] bg-[#101116] p-5">
        <h3 className="flex items-center gap-2 text-[15px] font-semibold text-[var(--text-primary)]">
          <Wand2 className="h-4 w-4 text-[var(--accent)]" />
          步骤 B · 输入你的广告创意指令，导演大脑自动混排四源分镜
        </h3>

        <div className="mt-3 flex flex-wrap gap-1.5">
          {PROMPT_INSPIRATIONS.map((tpl, idx) => (
            <button
              key={idx}
              type="button"
              onClick={() => setCreativePrompt(tpl)}
              className="rounded-full border border-[var(--border-subtle)] bg-[#0b0c0e] px-2.5 py-1 text-[11px] text-[var(--text-muted)] transition-colors hover:border-[var(--accent-border)] hover:text-[var(--accent-bright)]"
            >
              灵感模板 #{idx + 1}：{tpl.slice(0, 18)}...
            </button>
          ))}
        </div>

        <textarea
          rows={3}
          value={creativePrompt}
          onChange={(e) => setCreativePrompt(e.target.value)}
          placeholder="写下你的创意构想：例如前 3 秒怎么抓人、哪些画面用实拍原片、哪一镜想要 AI 生成什么特效奇观、整体情绪与目标人群..."
          className="mt-3 w-full rounded-xl border border-[var(--border-strong)] bg-[#0b0c0e] px-3.5 py-2.5 text-[13px] leading-relaxed text-[var(--text-primary)] outline-none focus:border-[var(--accent)]"
        />

        <div className="mt-3.5 grid grid-cols-1 gap-2.5 md:grid-cols-3">
          {MIX_STYLE_OPTIONS.map((opt) => {
            const active = mixStyle === opt.id;
            return (
              <button
                key={opt.id}
                type="button"
                onClick={() => setMixStyle(opt.id)}
                className={`rounded-xl border p-3 text-left transition-all ${
                  active
                    ? "border-[var(--accent-border)] bg-[var(--accent-surface)]/70"
                    : "border-[var(--border-subtle)] bg-[#0c0d11] hover:border-[var(--border-strong)]"
                }`}
              >
                <div className="text-[12.5px] font-semibold text-[var(--text-primary)]">{opt.label}</div>
                <div className="mt-1 text-[11px] text-[var(--text-muted)]">{opt.desc}</div>
              </button>
            );
          })}
        </div>

        <div className="mt-4 flex flex-wrap items-center justify-between gap-3 border-t border-[var(--border-subtle)] pt-4">
          <div className="flex items-center gap-3 text-[12.5px] text-[var(--text-secondary)]">
            <label className="inline-flex items-center gap-2">
              <span>目标片长（秒）</span>
              <input
                type="number"
                min={10}
                max={180}
                value={targetSec}
                onChange={(e) => setTargetSec(Number(e.target.value) || 30)}
                className="tabular w-20 rounded-lg border border-[var(--border-strong)] bg-[#0b0c0e] px-2.5 py-1 text-center text-[13px] text-[var(--text-primary)]"
              />
            </label>
            <span className="hidden text-[11.5px] text-[var(--text-muted)] sm:inline">
              自动过广告法雷达 + 10 条可拍性规则，直接生成新版本分镜
            </span>
          </div>

          <button
            type="button"
            disabled={planning}
            onClick={() => void handleGenerateHybridPlan()}
            className="btn-mercury inline-flex items-center gap-1.5 rounded-full px-5 py-2 text-[13px] font-semibold disabled:opacity-50"
          >
            <Clapperboard className="h-4 w-4" />
            {planning ? "导演大脑构思混剪方案中..." : "生成 3.0 创意混剪分镜"}
          </button>
        </div>
      </section>

      {/* 第三步：四源混剪导演分镜表 + 一键混合生产 */}
      {overview && overview.shots.length > 0 && (
        <section className="rounded-2xl border border-[var(--border-subtle)] bg-[#101116] p-5">
          <div className="flex flex-wrap items-start justify-between gap-4 border-b border-[var(--border-subtle)] pb-4">
            <div className="min-w-0 flex-1">
              <div className="flex flex-wrap items-center gap-2">
                <h3 className="text-[16px] font-semibold text-[var(--text-primary)]">
                  步骤 C · 四源混剪分镜表（v{overview.version_no} · {overview.shots.length} 镜）
                </h3>
                <span className="rounded-full border border-emerald-500/35 bg-emerald-500/15 px-2.5 py-0.5 text-[11px] font-medium text-emerald-300">
                  已出片定稿 {producedCount}/{overview.shots.length}
                </span>
              </div>
              {overview.creative_hook && (
                <p className="mt-1.5 text-[12.5px] text-[var(--accent-bright)]">
                  3 秒创意钩子：{overview.creative_hook}
                </p>
              )}
              {overview.narrative_structure && (
                <p className="mt-0.5 text-[12px] text-[var(--text-muted)]">
                  叙事结构：{overview.narrative_structure}
                </p>
              )}
            </div>

            {/* 成本预估与一键四源混合生产按钮 */}
            <div className="flex flex-col items-end gap-2">
              <div className="flex flex-wrap items-center gap-2 text-[11.5px]">
                <span className="rounded bg-sky-500/15 px-2 py-0.5 text-sky-300">
                  原片实剪 {counts?.real_video_clip ?? 0}
                </span>
                <span className="rounded bg-violet-500/15 px-2 py-0.5 text-violet-300">
                  图生视频 {counts?.i2v_from_photo ?? 0}
                </span>
                <span className="rounded bg-emerald-500/15 px-2 py-0.5 text-emerald-300">
                  AI 创意 {counts?.ai_creative_t2v ?? 0}
                </span>
                <span className="rounded bg-[var(--accent-surface)] px-2 py-0.5 text-[var(--accent-bright)]">
                  4080 虚摄 {counts?.photo_cinema_motion ?? 0}
                </span>
                <span className="tabular font-semibold text-[var(--text-primary)]">
                  预估云费 {formatCny(overview.cost_summary.estimated_cloud_cost_cny)}
                </span>
              </div>

              <div className="flex flex-wrap items-center gap-2.5">
                <label className="inline-flex cursor-pointer items-center gap-1.5 text-[11.5px] text-[var(--text-secondary)]">
                  <input
                    type="checkbox"
                    checked={preferT2iMotion}
                    onChange={(e) => setPreferT2iMotion(e.target.checked)}
                    className="h-3.5 w-3.5 accent-emerald-400"
                  />
                  AI 创意镜走「云端文生图 + 4080 运镜」省钱模式
                </label>

                <button
                  type="button"
                  disabled={Boolean(producingJobId)}
                  onClick={() => void handleProduce()}
                  className="btn-mercury inline-flex items-center gap-1.5 rounded-full px-4 py-1.5 text-[12.5px] font-semibold disabled:opacity-50"
                >
                  <Film className="h-3.5 w-3.5" />
                  {producingJobId ? `混合生产中 ${produceProgress}%` : "一键执行全片四源混合生产"}
                </button>
              </div>
            </div>
          </div>

          {/* 翡翠绿渐变进度条（严格遵循高定暗黑视觉红线） */}
          {(producingJobId || produceProgress > 0) && (
            <div className="mt-4 rounded-xl border border-emerald-500/30 bg-[#0b0e0d] p-3">
              <div className="flex items-center justify-between text-[12px]">
                <span className="text-emerald-300">{produceMessage || "准备就绪"}</span>
                <span className="tabular font-mono text-emerald-400">{produceProgress}%</span>
              </div>
              <div className="mt-2 h-2 w-full overflow-hidden rounded-full bg-white/10">
                <div
                  className="h-full rounded-full transition-all duration-300"
                  style={{
                    width: `${Math.max(3, Math.min(100, produceProgress))}%`,
                    background: "linear-gradient(90deg, #10B981 0%, #34D399 100%)",
                  }}
                />
              </div>
            </div>
          )}

          {/* 逐镜四源可编辑卡片 */}
          <div className="mt-4 space-y-3">
            {overview.shots.map((shot) => {
              const isPatching = patchingShotId === shot.shot_id;
              const promptOpen = expandedPromptShotId === shot.shot_id;
              return (
                <div
                  key={shot.shot_id}
                  className="rounded-xl border border-[var(--border-subtle)] bg-[#0c0d11] p-4 transition-colors hover:border-[var(--border-strong)]"
                >
                  <div className="flex flex-col gap-4 lg:flex-row">
                    {/* 左侧信息与来源切换 */}
                    <div className="min-w-0 flex-1 space-y-2.5">
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <div className="flex flex-wrap items-center gap-2">
                          <span className="tabular rounded bg-white/[0.07] px-2 py-0.5 font-mono text-[11.5px] font-bold text-[var(--text-primary)]">
                            #{shot.order_index + 1}
                          </span>
                          <span className="text-[13.5px] font-semibold text-[var(--text-primary)]">
                            {shot.beat_label}
                          </span>
                          <span
                            className={`rounded-full border px-2 py-0.5 text-[11px] font-semibold ${
                              SOURCE_BADGE_STYLE[shot.source_mode]
                            }`}
                          >
                            {shot.source_mode_badge}
                          </span>
                          <span className="tabular text-[11.5px] text-[var(--text-muted)]">
                            {(shot.duration_ms / 1000).toFixed(1)}s · {shot.shot_size} · {shot.camera_motion}
                          </span>
                        </div>

                        <div className="flex items-center gap-2">
                          <button
                            type="button"
                            disabled={Boolean(producingJobId)}
                            onClick={() => void handleProduce([shot.shot_id])}
                            className="inline-flex items-center gap-1 rounded-full border border-[var(--border-strong)] bg-[#13151c] px-2.5 py-1 text-[11px] text-[var(--text-secondary)] hover:border-[var(--accent-border)] hover:text-[var(--accent-bright)] disabled:opacity-40"
                          >
                            <Play className="h-3 w-3" />
                            单镜生产
                          </button>
                        </div>
                      </div>

                      {/* 快捷切换来源模式 + 绑定素材 */}
                      <div className="flex flex-wrap items-center gap-2">
                        <select
                          aria-label={`镜 #${shot.order_index + 1} 来源模式`}
                          disabled={isPatching}
                          value={shot.source_mode}
                          onChange={(e) => {
                            const nextMode = e.target.value as ShotSourceMode;
                            const fallbackMedia =
                              nextMode === "real_video_clip"
                                ? videoPool[0]?.media_id || null
                                : nextMode === "ai_creative_t2v"
                                  ? null
                                  : imagePool[0]?.media_id || null;
                            void handlePatchShot(shot, {
                              source_mode: nextMode,
                              source_media_id: fallbackMedia,
                              clear_source_media: nextMode === "ai_creative_t2v",
                            });
                          }}
                          className="rounded-lg border border-[var(--border-strong)] bg-[#12141b] px-2.5 py-1 text-[12px] text-[var(--text-primary)]"
                        >
                          <option value="real_video_clip">🎬 原片高光实剪（¥0）</option>
                          <option value="i2v_from_photo">✨ 实拍图 → 图生视频 I2V</option>
                          <option value="ai_creative_t2v">🚀 AI 创意纯生成大片</option>
                          <option value="photo_cinema_motion">📷 实拍图 4080 电影虚摄（¥0）</option>
                        </select>

                        {shot.source_mode === "real_video_clip" && (
                          <>
                            <select
                              aria-label={`镜 #${shot.order_index + 1} 绑定原片视频`}
                              disabled={isPatching}
                              value={shot.source_media_id || ""}
                              onChange={(e) =>
                                void handlePatchShot(shot, {
                                  source_mode: "real_video_clip",
                                  source_media_id: e.target.value || null,
                                })
                              }
                              className="max-w-[220px] truncate rounded-lg border border-sky-500/35 bg-[#10141c] px-2.5 py-1 text-[12px] text-sky-200"
                            >
                              <option value="">选择原片视频...</option>
                              {videoPool.map((v) => (
                                <option key={v.media_id} value={v.media_id}>
                                  {v.original_name} ({((v.duration_ms || 0) / 1000).toFixed(1)}s)
                                </option>
                              ))}
                            </select>
                            <span className="inline-flex items-center gap-1 rounded-lg border border-[var(--border-subtle)] bg-[#101116] px-2 py-1 text-[11px] text-[var(--text-muted)]">
                              <Scissors className="h-3 w-3 text-sky-400" />
                              起点 {((shot.trim_in_ms || 0) / 1000).toFixed(1)}s
                            </span>
                          </>
                        )}

                        {(shot.source_mode === "i2v_from_photo" || shot.source_mode === "photo_cinema_motion") && (
                          <select
                            aria-label={`镜 #${shot.order_index + 1} 绑定实拍图片`}
                            disabled={isPatching}
                            value={shot.source_media_id || ""}
                            onChange={(e) =>
                              void handlePatchShot(shot, {
                                source_mode: shot.source_mode,
                                source_media_id: e.target.value || null,
                              })
                            }
                            className="max-w-[220px] truncate rounded-lg border border-[var(--border-strong)] bg-[#12141b] px-2.5 py-1 text-[12px] text-[var(--text-secondary)]"
                          >
                            <option value="">选择实拍锚图...</option>
                            {imagePool.map((im) => (
                              <option key={im.media_id} value={im.media_id}>
                                {im.original_name}
                              </option>
                            ))}
                          </select>
                        )}
                      </div>

                      <p className="text-[12.5px] leading-relaxed text-[var(--text-secondary)]">
                        {shot.visual_desc}
                      </p>

                      {shot.narration_text && (
                        <div className="rounded-lg border border-[var(--border-subtle)] bg-[#111319] px-3 py-1.5 text-[12px] text-[var(--text-primary)]">
                          <span className="text-[var(--accent)]">口播：</span>
                          {shot.narration_text}
                        </div>
                      )}

                      <div className="flex flex-wrap items-center justify-between gap-2 text-[11px] text-[var(--text-muted)]">
                        <span>导演思路：{shot.creative_rationale || "按四源混剪策略编排"}</span>
                        <button
                          type="button"
                          onClick={() => setExpandedPromptShotId(promptOpen ? null : shot.shot_id)}
                          className="text-[var(--accent)] hover:underline"
                        >
                          {promptOpen ? "收起 AI Prompt" : "查看 AI Prompt"}
                        </button>
                      </div>

                      {promptOpen && (
                        <div className="rounded-lg border border-[var(--border-subtle)] bg-[#08090c] p-2.5 font-mono text-[11px] text-[var(--text-secondary)]">
                          {shot.ai_generation_prompt}
                        </div>
                      )}
                    </div>

                    {/* 右侧实时成片播放器预览区 */}
                    <div className="w-full shrink-0 lg:w-[210px]">
                      {shot.selected_take_stream_url ? (
                        <div className="space-y-1.5">
                          <video
                            src={mediaAbsoluteUrl(shot.selected_take_stream_url) || undefined}
                            controls
                            playsInline
                            className="h-[136px] w-full rounded-lg border border-emerald-500/35 bg-black object-contain"
                          />
                          <div className="flex items-center justify-between text-[10.5px] text-emerald-300">
                            <span className="inline-flex items-center gap-1 truncate">
                              <CheckCircle2 className="h-3 w-3 shrink-0" />
                              {shot.selected_take_provider || "已定稿"}
                            </span>
                            <span className="tabular shrink-0">{formatCny(shot.selected_take_cost_cny)}</span>
                          </div>
                        </div>
                      ) : (
                        <div className="grid h-[136px] w-full place-items-center rounded-lg border border-dashed border-[var(--border-strong)] bg-[#090a0d] p-3 text-center text-[11.5px] text-[var(--text-muted)]">
                          <div>
                            <Cpu className="mx-auto mb-1.5 h-4 w-4 text-[var(--accent)]/70" />
                            <div>待生产定稿</div>
                            <div className="mt-0.5 text-[10px] opacity-75">点击「一键执行四源混合生产」</div>
                          </div>
                        </div>
                      )}
                    </div>
                  </div>
                </div>
              );
            })}
          </div>

          {/* 底部流转引导：无缝进入 Step 3 配音对齐 / Step 6 三轨混音与成片包装 */}
          <div className="mt-5 flex flex-wrap items-center justify-between gap-3 border-t border-[var(--border-subtle)] pt-4">
            <span className="text-[12px] text-[var(--text-muted)]">
              混合镜头已自动写入项目正式定稿池，可直接配音对齐并合成带口播、音效、字幕与包装的完整商业大片。
            </span>
            <div className="flex flex-wrap items-center gap-2">
              <button
                type="button"
                onClick={onJumpToAudioLock}
                className="inline-flex items-center gap-1.5 rounded-full border border-[var(--border-strong)] bg-[#0b0c0e] px-3.5 py-1.5 text-[12px] font-medium text-[var(--text-secondary)] hover:border-[var(--accent-border)] hover:text-[var(--text-primary)]"
              >
                去生成真人配音与对齐
                <ArrowRight className="h-3.5 w-3.5" />
              </button>
              <button
                type="button"
                onClick={onJumpToDelivery}
                className="btn-mercury inline-flex items-center gap-1.5 rounded-full px-4 py-1.5 text-[12px] font-semibold"
              >
                前往 Step 6 三轨混音 & 成片包装
                <ArrowRight className="h-3.5 w-3.5" />
              </button>
            </div>
          </div>
        </section>
      )}
    </div>
  );
}
