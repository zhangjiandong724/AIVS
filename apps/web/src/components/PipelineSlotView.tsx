"use client";

import { useEffect, useState } from "react";
import { ArrowRight, CheckCircle2, Cpu, FolderOpen, Layers, Lock, Plug, ShieldCheck, Unlock } from "lucide-react";
import { api } from "@/lib/api";
import { BIBLE_TYPE_LABELS, STAGE_LABELS } from "@/lib/labels";
import type { BibleAssetItem, HealthResponse, ProjectItem } from "@/lib/types";
import type { PipelineStepSpec } from "./StudioIcons3D";

export function PipelineStepSlotView({
  step,
  projects,
  onOpenProject,
  onOpenFileDrawer,
}: {
  step: PipelineStepSpec;
  projects: ProjectItem[];
  onOpenProject: (id: string) => void;
  onOpenFileDrawer: () => void;
}) {
  const isReady = step.status === "ready";
  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-end justify-between gap-4 border-b border-[var(--border-subtle)] pb-5">
        <div>
          <div className="flex items-center gap-3">
            <span className="tabular rounded-lg border border-[var(--accent-border)] bg-[var(--accent-surface)] px-2.5 py-1 text-[13px] font-semibold text-[var(--accent-bright)]">
              STEP {step.index}
            </span>
            <h1 className="text-[24px] font-semibold tracking-[-0.02em] text-[var(--text-primary)]">
              {step.title}
            </h1>
            <span
              className={`rounded-full px-2.5 py-0.5 text-[12px] font-medium ${
                isReady
                  ? "bg-[var(--ok-surface)] text-[var(--ok)]"
                  : "border border-[var(--accent-border)] bg-[var(--accent-surface)] text-[var(--accent-bright)]"
              }`}
            >
              {step.statusLabel}
            </span>
          </div>
          <p className="mt-2 max-w-3xl text-[14px] text-[var(--text-secondary)]">{step.contractSummary}</p>
        </div>

        <button
          type="button"
          onClick={onOpenFileDrawer}
          className="inline-flex items-center gap-2 rounded-lg border border-[var(--border-strong)] bg-[var(--bg-surface)] px-3.5 py-2 text-[13px] font-medium text-[var(--text-primary)] hover:border-[var(--accent)]"
        >
          <FolderOpen className="h-4 w-4 text-[var(--accent)]" />
          快捷存 / 调文件
        </button>
      </div>

      {/* 输入输出契约预留卡 */}
      <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
        <div className="rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-5">
          <h2 className="text-[15px] font-semibold text-[var(--text-primary)]">上游输入接口</h2>
          <ul className="mt-3 space-y-2 text-[14px] text-[var(--text-secondary)]">
            {step.inputs.map((item) => (
              <li key={item} className="flex items-center gap-2.5">
                <CheckCircle2 className="h-4 w-4 shrink-0 text-[var(--accent)]" />
                <span>{item}</span>
              </li>
            ))}
          </ul>
        </div>

        <div className="rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-5">
          <h2 className="text-[15px] font-semibold text-[var(--text-primary)]">标准化交付产物</h2>
          <ul className="mt-3 space-y-2 text-[14px] text-[var(--text-secondary)]">
            {step.outputs.map((item) => (
              <li key={item} className="flex items-center gap-2.5">
                <Layers className="h-4 w-4 shrink-0 text-[var(--ok)]" />
                <span>{item}</span>
              </li>
            ))}
          </ul>
        </div>
      </div>

      <div className="rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-5">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <div className="text-[13px] text-[var(--text-muted)]">已预留后端契约路由槽位</div>
            <div className="mt-1 font-mono text-[13px] text-[var(--accent-bright)]">{step.apiSlot}</div>
          </div>
          {projects.length > 0 && (
            <button
              type="button"
              onClick={() => onOpenProject(projects[0].id)}
              className="inline-flex items-center gap-1.5 rounded-lg bg-[var(--accent)] px-4 py-2 text-[13px] font-semibold text-[var(--accent-ink)] hover:bg-[var(--accent-bright)]"
            >
              前往项目制片台操作（{projects[0].title.slice(0, 14)}…）
              <ArrowRight className="h-4 w-4" />
            </button>
          )}
        </div>
      </div>
    </div>
  );
}

export function BibleHubView({
  projects,
  onOpenProject,
}: {
  projects: ProjectItem[];
  onOpenProject: (id: string) => void;
}) {
  const [rows, setRows] = useState<Array<{ project: ProjectItem; asset: BibleAssetItem }>>([]);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    let active = true;
    Promise.all(
      projects.map(async (p) => {
        const list = await api.listProjectBible(p.id);
        return list.map((asset) => ({ project: p, asset }));
      })
    )
      .then((nested) => {
        if (active) setRows(nested.flat());
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, [projects]);

  return (
    <div className="space-y-6">
      <div className="border-b border-[var(--border-subtle)] pb-5">
        <h1 className="text-[24px] font-semibold tracking-[-0.02em] text-[var(--text-primary)]">
          视觉与品牌圣经总库
        </h1>
        <p className="mt-1 text-[14px] text-[var(--text-secondary)]">
          集中管理跨项目的产品主体锚定、企业 VI 规范、OCR 必保文字与角色声纹资产（Asset-First）。
        </p>
      </div>

      {loading ? (
        <div className="py-12 text-center text-[14px] text-[var(--text-muted)]">正在读取全库圣经资产...</div>
      ) : rows.length === 0 ? (
        <div className="rounded-2xl border border-dashed border-[var(--border-strong)] bg-[var(--bg-surface)] px-6 py-12 text-center text-[14px] text-[var(--text-muted)]">
          暂无圣经资产，请进入任意商业项目制片台新建并锁定产品或品牌 VI 圣经。
        </div>
      ) : (
        <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
          {rows.map(({ project, asset }) => (
            <button
              key={`${project.id}-${asset.id}`}
              type="button"
              onClick={() => onOpenProject(project.id)}
              className="flex flex-col justify-between rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-5 text-left transition-colors hover:border-[var(--accent-border)]"
            >
              <div>
                <div className="flex items-start justify-between gap-3">
                  <div>
                    <div className="text-[16px] font-semibold text-[var(--text-primary)]">{asset.name}</div>
                    <div className="mt-0.5 text-[13px] text-[var(--text-muted)]">
                      {BIBLE_TYPE_LABELS[asset.asset_type]} · 所属项目：{project.title}
                    </div>
                  </div>
                  <span
                    className={`inline-flex items-center gap-1 rounded-full px-2.5 py-0.5 text-[12px] font-medium ${
                      asset.locked
                        ? "bg-[var(--ok-surface)] text-[var(--ok)]"
                        : "bg-[var(--bg-elevated)] text-[var(--text-muted)]"
                    }`}
                  >
                    {asset.locked ? <Lock className="h-3 w-3" /> : <Unlock className="h-3 w-3" />}
                    {asset.locked ? "已锁定" : "草稿"}
                  </span>
                </div>
                <p className="mt-3 line-clamp-2 text-[14px] text-[var(--text-secondary)]">{asset.canonical_prompt}</p>
              </div>

              <div className="mt-4 flex items-center justify-between border-t border-[var(--border-subtle)] pt-3 text-[13px]">
                <span className="text-[var(--accent-bright)]">
                  {asset.ocr_required_texts.length > 0
                    ? `OCR 必保：${asset.ocr_required_texts.join(" / ")}`
                    : `阶段：${STAGE_LABELS[project.stage]}`}
                </span>
                <span className="text-[var(--text-muted)]">进入编辑 →</span>
              </div>
            </button>
          ))}
        </div>
      )}
    </div>
  );
}

const ADAPTER_SLOTS = [
  { name: "LLMAdapter", role: "策划、编剧与可拍性编译", phase: "Phase 2 接入", targets: "Gemini / Claude / OpenAI 兼容" },
  { name: "VisionUnderstandAdapter", role: "热门参考片原生视频拆解与 VLM 质检", phase: "Phase 2 接入", targets: "Gemini 原生视频流" },
  { name: "ImageAdapter", role: "关键帧静图与产品重打光融合", phase: "Phase 2–3 接入", targets: "本地 4080 ComfyUI Flux / 云端图模" },
  { name: "VideoAdapter", role: "多 Take 动态镜头抽卡与首尾帧接续", phase: "Phase 3 接入", targets: "可灵 / 即梦 / Veo / 小云雀" },
  { name: "AudioTTSAdapter", role: "先配音与毫秒级字词强制对齐", phase: "Phase 2 接入", targets: "本地 CosyVoice2 / WhisperX / 云端 TTS" },
  { name: "MusicSFXAdapter", role: "画面拟音 SFX 与三轨闪避 BGM", phase: "Phase 4 接入", targets: "MMAudio / ElevenLabs / Suno" },
];

export function ModelsSystemView({ health }: { health: HealthResponse | null }) {
  const gpu = health?.toolchain.gpu;
  return (
    <div className="space-y-6">
      <div className="border-b border-[var(--border-subtle)] pb-5">
        <h1 className="text-[24px] font-semibold tracking-[-0.02em] text-[var(--text-primary)]">
          模型路由与本机 4080 环境体检
        </h1>
        <p className="mt-1 text-[14px] text-[var(--text-secondary)]">
          不绑定单一供应商：六大可热插拔模型适配器接口位 + 本地主力工作站实时硬件状态。
        </p>
      </div>

      <div className="grid grid-cols-1 gap-4 md:grid-cols-3">
        <div className="rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-5">
          <div className="flex items-center gap-2 text-[13px] text-[var(--text-muted)]">
            <Cpu className="h-4 w-4 text-[var(--accent)]" />
            本地 GPU 算力节点
          </div>
          <div className="mt-2 text-[18px] font-semibold text-[var(--text-primary)]">
            {gpu?.available ? gpu.name : "未检测到 NVIDIA GPU"}
          </div>
          <div className="tabular mt-1 text-[13px] text-[var(--ok)]">
            {gpu?.available && gpu.vram_free_mib && gpu.vram_total_mib
              ? `空闲 ${(gpu.vram_free_mib / 1024).toFixed(1)} GB / 总计 ${(gpu.vram_total_mib / 1024).toFixed(0)} GB · 驱动 ${gpu.driver_version}`
              : "显存仲裁待机"}
          </div>
        </div>

        <div className="rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-5">
          <div className="flex items-center gap-2 text-[13px] text-[var(--text-muted)]">
            <ShieldCheck className="h-4 w-4 text-[var(--ok)]" />
            持久化数据库内核
          </div>
          <div className="tabular mt-2 text-[18px] font-semibold text-[var(--text-primary)]">
            SQLite WAL · {health?.database.domain_table_count ?? 11} 张核心表
          </div>
          <div className="mt-1 text-[13px] text-[var(--text-secondary)]">
            Alembic 基线：{health?.database.alembic_revision || "20261219_0001"}
          </div>
        </div>

        <div className="rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-5">
          <div className="flex items-center gap-2 text-[13px] text-[var(--text-muted)]">
            <Plug className="h-4 w-4 text-[var(--accent)]" />
            本地媒体处理与硬编
          </div>
          <div className="mt-2 text-[18px] font-semibold text-[var(--text-primary)]">
            {health?.toolchain.ffmpeg_available ? "FFmpeg + FFprobe 就绪" : "未探测到 FFmpeg"}
          </div>
          <div className="mt-1 text-[13px] text-[var(--text-secondary)]">
            Python {health?.toolchain.python || "3.12"} · 支持 NVENC 4K 硬编
          </div>
        </div>
      </div>

      <section className="space-y-3">
        <h2 className="text-[18px] font-semibold text-[var(--text-primary)]">六大可热插拔模型适配器接口位</h2>
        <div className="grid grid-cols-1 gap-3 md:grid-cols-2 xl:grid-cols-3">
          {ADAPTER_SLOTS.map((slot) => (
            <div
              key={slot.name}
              className="rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-4"
            >
              <div className="flex items-center justify-between gap-2">
                <span className="font-mono text-[14px] font-semibold text-[var(--accent-bright)]">{slot.name}</span>
                <span className="rounded-full border border-[var(--border-strong)] bg-[var(--bg-elevated)] px-2 py-0.5 text-[12px] text-[var(--text-muted)]">
                  {slot.phase}
                </span>
              </div>
              <p className="mt-2 text-[13px] text-[var(--text-primary)]">{slot.role}</p>
              <p className="mt-1 text-[12px] text-[var(--text-muted)]">计划路由：{slot.targets}</p>
            </div>
          ))}
        </div>
      </section>
    </div>
  );
}
