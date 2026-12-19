"use client";

import { useState } from "react";
import { ArrowRight, Check, FolderOpen, Plus } from "lucide-react";
import { BLUEPRINT_META, STAGE_LABELS, formatCny } from "@/lib/labels";
import type { BlueprintType, ProjectItem } from "@/lib/types";
import {
  FloatingIcon3D,
  SIX_PIPELINE_STEPS,
  WORKBENCH_TYPE_CARDS,
  type StepId,
} from "./StudioIcons3D";

interface StudioHomeViewProps {
  projects: ProjectItem[];
  onCreateProjectWithBlueprint: (bp: BlueprintType) => void;
  onOpenProjectAtStep: (projectId: string, stepId: StepId) => void;
  onOpenFileDrawer: () => void;
  onViewAllProjects: () => void;
}

const COVER_ARTS: Record<BlueprintType, string> = {
  product_ad: "/art/amber-product.svg",
  talking_head: "/art/studio-arch.svg",
  short_drama: "/art/dusk-city.svg",
  viral_ab: "/art/dusk-city.svg",
};

export function StudioHomeView({
  projects,
  onCreateProjectWithBlueprint,
  onOpenProjectAtStep,
  onOpenFileDrawer,
  onViewAllProjects,
}: StudioHomeViewProps) {
  const [selectedBp, setSelectedBp] = useState<BlueprintType>("product_ad");
  const selectedCard = WORKBENCH_TYPE_CARDS.find((c) => c.blueprint === selectedBp) || WORKBENCH_TYPE_CARDS[3];

  const handleClickStep = (stepId: StepId) => {
    if (projects.length > 0) {
      onOpenProjectAtStep(projects[0].id, stepId);
    } else {
      onCreateProjectWithBlueprint(selectedBp);
    }
  };

  return (
    <div className="mx-auto w-full max-w-[1280px] space-y-12 px-5 pb-16 pt-10 lg:px-10 lg:pt-12">
      {/* 极简一行标题区：无厚重横幅，零废话，直接进入 4 大类 3D 悬浮矩阵 */}
      <section className="space-y-6">
        <div className="flex flex-wrap items-end justify-between gap-4">
          <div>
            <h1 className="text-[28px] font-semibold tracking-[-0.025em] text-[var(--text-primary)] lg:text-[34px]">
              商业视频制片工作台
            </h1>
            <p className="mt-1.5 text-[14px] text-[var(--text-secondary)]">
              选定业务类型即可启动专用生产线，或直入下方六大工业步骤与已存素材库。
            </p>
          </div>

          <div className="flex items-center gap-2.5">
            <button
              type="button"
              onClick={onOpenFileDrawer}
              className="inline-flex items-center gap-2 rounded-lg border border-[var(--border-strong)] bg-[var(--bg-surface)] px-3.5 py-2 text-[13px] font-medium text-[var(--text-secondary)] transition-colors hover:border-[var(--accent-border)] hover:text-[var(--text-primary)] md:hidden"
            >
              <FolderOpen className="h-4 w-4 text-[var(--accent)]" />
              存 / 调文件
            </button>
            <button
              type="button"
              onClick={() => onCreateProjectWithBlueprint(selectedBp)}
              className="inline-flex items-center gap-1.5 rounded-lg bg-[var(--accent)] px-4 py-2 text-[13px] font-semibold text-[var(--accent-ink)] transition-colors hover:bg-[var(--accent-bright)]"
            >
              <Plus className="h-4 w-4" />
              新建{selectedCard.title}
            </button>
          </div>
        </div>

        {/* 4 大业务类型：定制 PBR 3D 悬浮雕塑图标 */}
        <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-4">
          {WORKBENCH_TYPE_CARDS.map((card) => {
            const active = selectedBp === card.blueprint;
            return (
              <button
                key={card.blueprint}
                type="button"
                aria-pressed={active}
                onClick={() => setSelectedBp(card.blueprint)}
                onDoubleClick={() => onCreateProjectWithBlueprint(card.blueprint)}
                className={`group lox-card flex min-h-[244px] flex-col justify-between rounded-2xl p-5 text-left ${
                  active ? "lox-card-active card-3d-active" : ""
                }`}
              >
                <div className="flex items-start justify-between">
                  <span className="tabular text-[12px] font-medium tracking-[0.14em] text-[var(--text-muted)]">
                    {card.code}
                  </span>
                  {active ? (
                    <span className="grid h-5 w-5 place-items-center rounded-full bg-[var(--accent)] text-[var(--accent-ink)]">
                      <Check className="h-3.5 w-3.5 stroke-[2.8]" />
                    </span>
                  ) : (
                    <span className="h-5 w-5 rounded-full border border-[var(--border-subtle)]" />
                  )}
                </div>

                <div className="my-1.5 flex justify-center">
                  <FloatingIcon3D src={card.iconSrc} alt={card.title} size={134} />
                </div>

                <div>
                  <div className="text-[17px] font-semibold tracking-[-0.01em] text-[var(--text-primary)]">
                    {card.title}
                  </div>
                  <div className="mt-1 text-[13px] text-[var(--text-muted)]">{card.subtitle}</div>
                </div>
              </button>
            );
          })}
        </div>
      </section>

      {/* 六大工业制片步骤（每步专属 3D 悬浮图标 + 清晰就绪/预留接口状态） */}
      <section className="space-y-5 border-t border-[var(--border-subtle)] pt-9">
        <div className="flex flex-wrap items-baseline justify-between gap-4">
          <h2 className="text-[20px] font-semibold tracking-[-0.015em] text-[var(--text-primary)]">
            六大工业制片步骤
          </h2>
          <span className="text-[13px] text-[var(--text-muted)]">
            点击任一步骤即进入 LOX 级三栏项目制片台 · 03 至 06 已预留标准化扩展接口
          </span>
        </div>

        <div className="grid grid-cols-2 gap-3.5 md:grid-cols-3 xl:grid-cols-6">
          {SIX_PIPELINE_STEPS.map((step) => {
            const isReady = step.status === "ready";
            return (
              <button
                key={step.id}
                type="button"
                onClick={() => handleClickStep(step.id)}
                className={`group lox-card flex flex-col justify-between rounded-2xl p-4 text-left ${
                  isReady ? "border-[#2a2c36]" : "opacity-95"
                }`}
              >
                <div className="flex items-center justify-between text-[12px]">
                  <span className="tabular font-semibold tracking-wider text-[var(--accent)]">{step.index}</span>
                  <span className={isReady ? "font-medium text-[var(--ok)]" : "text-[var(--text-muted)]"}>
                    {step.statusLabel}
                  </span>
                </div>

                <div className="my-2.5 flex justify-center">
                  <FloatingIcon3D src={step.iconSrc} alt={step.title} size={96} />
                </div>

                <div>
                  <div className="text-[15px] font-semibold text-[var(--text-primary)] transition-colors group-hover:text-[var(--accent-bright)]">
                    {step.title}
                  </div>
                  <p className="mt-1 text-[12.5px] leading-snug text-[var(--text-muted)]">{step.shortDesc}</p>
                </div>
              </button>
            );
          })}
        </div>
      </section>

      {/* 第二屏自然承接：最近制片项目画廊（3 张宽阔 16:9 封面卡） */}
      <section className="space-y-5 border-t border-[var(--border-subtle)] pt-9">
        <div className="flex items-center justify-between gap-4">
          <h2 className="text-[20px] font-semibold tracking-[-0.015em] text-[var(--text-primary)]">最近项目</h2>
          <button
            type="button"
            onClick={onViewAllProjects}
            className="inline-flex items-center gap-1.5 text-[13px] font-medium text-[var(--accent)] transition-colors hover:text-[var(--accent-bright)]"
          >
            进入项目库
            <ArrowRight className="h-3.5 w-3.5" />
          </button>
        </div>

        <div className="grid grid-cols-1 gap-4 md:grid-cols-3">
          {projects.slice(0, 2).map((p, idx) => {
            const art =
              idx === 1 && p.blueprint_type === "product_ad" ? "/art/dusk-city.svg" : COVER_ARTS[p.blueprint_type];
            return (
              <button
                key={p.id}
                type="button"
                onClick={() => onOpenProjectAtStep(p.id, p.stage === "INTAKE" ? "step1" : "step2")}
                className="group overflow-hidden rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] text-left transition-colors hover:border-[var(--accent-border)]"
              >
                <div className="relative aspect-[16/9] w-full overflow-hidden bg-[#0e1014]">
                  <img
                    src={art}
                    alt=""
                    className="h-full w-full object-cover opacity-85 transition-transform duration-300 group-hover:scale-[1.03]"
                  />
                  <div className="pointer-events-none absolute inset-0 bg-gradient-to-t from-[#121317] via-transparent to-transparent" />
                  <span className="absolute left-3.5 top-3 rounded-md border border-white/10 bg-[#0b0c0e]/80 px-2.5 py-0.5 text-[12px] text-[var(--text-secondary)] backdrop-blur-sm">
                    {BLUEPRINT_META[p.blueprint_type].name.split(" / ")[0]}
                  </span>
                </div>
                <div className="px-4 py-4">
                  <div className="truncate text-[15px] font-semibold text-[var(--text-primary)]">{p.title}</div>
                  <div className="tabular mt-2 flex items-center justify-between text-[13px]">
                    <span className="text-[var(--ok)]">{STAGE_LABELS[p.stage]}</span>
                    <span className="text-[var(--text-muted)]">红线 {formatCny(p.budget_cap_cny)}</span>
                  </div>
                </div>
              </button>
            );
          })}

          <button
            type="button"
            onClick={() => onCreateProjectWithBlueprint(selectedBp)}
            className="flex min-h-[220px] flex-col items-center justify-center rounded-2xl border border-dashed border-[var(--border-strong)] bg-[var(--bg-surface)]/50 p-6 text-center transition-colors hover:border-[var(--accent-border)] hover:bg-[var(--bg-surface)]"
          >
            <span className="grid h-10 w-10 place-items-center rounded-xl border border-[var(--accent-border)] bg-[var(--accent-surface)] text-[var(--accent)]">
              <Plus className="h-5 w-5" />
            </span>
            <span className="mt-3 text-[15px] font-semibold text-[var(--text-primary)]">新建制片项目</span>
            <span className="mt-1 text-[13px] text-[var(--text-muted)]">
              按「{selectedCard.title}」蓝图即刻创建三栏工作台
            </span>
          </button>
        </div>
      </section>
    </div>
  );
}
