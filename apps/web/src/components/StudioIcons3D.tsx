"use client";

import type { BlueprintType } from "@/lib/types";

export interface TypeCardSpec {
  blueprint: BlueprintType;
  code: string;
  title: string;
  subtitle: string;
  iconSrc: string;
}

export const WORKBENCH_TYPE_CARDS: TypeCardSpec[] = [
  {
    blueprint: "viral_ab",
    code: "01",
    title: "短视频",
    subtitle: "热点节奏 · 3 秒钩子矩阵",
    iconSrc: "/icons-3d/type-short-video.png",
  },
  {
    blueprint: "short_drama",
    code: "02",
    title: "短剧",
    subtitle: "跨集连续 · 角色声纹锁定",
    iconSrc: "/icons-3d/type-short-drama.png",
  },
  {
    blueprint: "talking_head",
    code: "03",
    title: "口播",
    subtitle: "音频切剪 · 智能素材混剪",
    iconSrc: "/icons-3d/type-talking-head.png",
  },
  {
    blueprint: "product_ad",
    code: "04",
    title: "广告创意片",
    subtitle: "产品高保真 · 企业宣传大片",
    iconSrc: "/icons-3d/type-product-ad.png",
  },
];

export type StepId = "step1" | "step2" | "step3" | "step4" | "step5" | "step6";

export interface StepSubItem {
  id: string;
  label: string;
  phaseBadge?: string;
}

export interface PipelineStepSpec {
  id: StepId;
  index: string;
  title: string;
  shortDesc: string;
  iconSrc: string;
  status: "ready" | "phase2" | "phase3" | "phase4_5";
  statusLabel: string;
  contractSummary: string;
  inputs: string[];
  outputs: string[];
  apiSlot: string;
  subItems: StepSubItem[];
  agentSkills: string[];
}

export const SIX_PIPELINE_STEPS: PipelineStepSpec[] = [
  {
    id: "step1",
    index: "01",
    title: "立项与剧本",
    shortDesc: "业务蓝图、需求规格与商业报价",
    iconSrc: "/icons-3d/step-01-intake.png",
    status: "ready",
    statusLabel: "已就绪",
    contractSummary:
      "确立项目商业目标、画幅时长与预算红线，零拷贝挂载本机 4K 原片，并在 Phase 2 接入多模态参考片拆解与差异化脚本生成。",
    inputs: ["商业需求简报与目标平台", "本地 4K 实拍/参考视频", "商业合同报价（自动锁 25% 红线）"],
    outputs: ["Project 状态机立项单", "零拷贝 SHA-256 媒体台账", "Phase 2：爆款节奏骨架与脚本快照"],
    apiSlot: "POST /api/v1/projects · POST /projects/{id}/reference-analysis",
    subItems: [
      { id: "drama_studio", label: "4.0 真短剧工坊" },
      { id: "autopilot", label: "AI 全自动总控" },
      { id: "setup", label: "起步与蓝图" },
      { id: "blueprint_dag", label: "专用 DAG 引擎" },
      { id: "brief", label: "需求与规格" },
      { id: "budget", label: "报价与红线" },
      { id: "ref", label: "参考片拆解" },
    ],
    agentSkills: ["商业卖点提炼", "目标受众拆解", "广告法极限词预检", "三档算力报价测算"],
  },
  {
    id: "step2",
    index: "02",
    title: "资产圣经",
    shortDesc: "产品锚定、品牌 VI、OCR 与版权",
    iconSrc: "/icons-3d/step-02-bible.png",
    status: "ready",
    statusLabel: "已就绪",
    contractSummary:
      "遵循 Asset-First 工业定律：先锁定产品多角度锚定图、企业 VI 与 OCR 必保文字，并通过物理级版权水印门禁检查。",
    inputs: ["产品多角度白底/实拍图", "企业 VI 色盘与禁用色规范", "书面授权或正版商用凭证"],
    outputs: ["已锁定 BibleAsset 圣经资产", "OCR 零乱码必保文字清册", "物理级版权门禁绿灯"],
    apiSlot: "POST /api/v1/projects/{id}/bible-assets · GET /compliance-gate",
    subItems: [
      { id: "product", label: "产品主体与 OCR" },
      { id: "brand", label: "企业 VI 与品牌" },
      { id: "cast", label: "场景 · 角色 · 声纹" },
      { id: "compliance", label: "版权水印门禁" },
    ],
    agentSkills: ["产品外观一致性描述", "OCR 必保词抽取", "企业 VI 视觉规范", "版权授权风险复核"],
  },
  {
    id: "step3",
    index: "03",
    title: "分镜与音轨",
    shortDesc: "AI 编剧、广告法雷达与毫秒定长",
    iconSrc: "/icons-3d/step-03-audio.png",
    status: "ready",
    statusLabel: "已就绪",
    contractSummary:
      "遵循 Audio-Locked 定律：三大专家先完成策略诊断与《广告法》红线词清洗，再合成或导入真人配音执行毫秒级强制对齐，自动切分为 2–5 秒可拖拽编辑原子镜头。",
    inputs: ["已锁定圣经资产与立项简报", "参考片《爆款节奏骨架 JSON》", "AI TTS / 真人实拍音频 + BGM"],
    outputs: ["不可变 PlanVersion 脚本快照", "毫秒级字词强制对齐音轨", "可增删拆合拖拽原子分镜表"],
    apiSlot: "POST /api/v1/projects/{id}/plans/{vid}/audio-lock · /shots",
    subItems: [
      { id: "hybrid_v3", label: "3.0 创意混剪" },
      { id: "script", label: "脚本与广告法" },
      { id: "audio", label: "配音与毫秒对齐" },
      { id: "shots", label: "原子分镜表" },
    ],
    agentSkills: ["3 秒黄金钩子改写", "口语化节奏控字", "广告法红线替换", "2–5 秒镜头切分"],
  },
  {
    id: "step4",
    index: "04",
    title: "动态预演",
    shortDesc: "可拍性编译、关键帧与安全区锁稿",
    iconSrc: "/icons-3d/step-04-animatic.png",
    status: "ready",
    statusLabel: "已就绪",
    contractSummary:
      "遵循 Animatic-First 省钱铁律：通过 10 条可拍性 Linter 校验后，60 秒内合成带真配音、字幕与抖音安全区框的动态预演片 MP4，签字锁稿后才放行视频算力。",
    inputs: ["音频对齐后的原子分镜", "关键帧静图与圣经锚图", "平台 Safe Zone 安全区坐标"],
    outputs: ["带声动态预演片 Animatic MP4", "多模型方言 Prompt 编译集", "animatic_locked 硬门禁凭证"],
    apiSlot: "POST /api/v1/projects/{id}/animatic/render · /lock-animatic",
    subItems: [
      { id: "gate", label: "动态预演与锁稿" },
      { id: "linter", label: "可拍性 10 条规则" },
      { id: "safezone", label: "平台安全区规范" },
    ],
    agentSkills: ["可拍性风险拆镜", "Flux 静帧布光词", "抖音安全区排布", "预演节奏复核"],
  },
  {
    id: "step5",
    index: "05",
    title: "视频工厂",
    shortDesc: "多路由抽卡、首尾帧与 4080 升格",
    iconSrc: "/icons-3d/step-05-factory.png",
    status: "ready",
    statusLabel: "Phase 3 完备",
    contractSummary:
      "先由 RTX 4080 显存仲裁器与 ComfyUI 无头三模板完成 ¥0 云费商业重打光/锁脸，再多路由低价 720p Draft 并发抽卡、首尾帧锚定，最终经本地 4080 一键升格至 4K/60fps 电影 LUT 母版。",
    inputs: ["已锁定的 Animatic 与首尾帧锚图", "RTX 4080 16GB 显存独占锁", "Kling / Seedance / Veo / ComfyUI 路由"],
    outputs: ["零 OOM 4080 重打光静帧", "单镜 Multi-Take 盲选池与废片率", "本地 4080 4K 60fps 电影镜头群（¥0 云费）"],
    apiSlot: "POST /api/v1/projects/{id}/shots/{sid}/takes/generate · /upscale-4080",
    subItems: [
      { id: "takes", label: "Multi-Take 抽卡池" },
      { id: "frames", label: "首尾帧锚定" },
      { id: "vram_comfy", label: "4080 显存与 ComfyUI" },
      { id: "upscale", label: "4080 4K 升格" },
    ],
    agentSkills: ["运镜方言编译", "重抽参数微调", "首尾帧连贯性建议", "预算损耗诊断"],
  },
  {
    id: "step6",
    index: "06",
    title: "剪辑与交付",
    shortDesc: "剪映 / OTIO 双导出、质检与审片",
    iconSrc: "/icons-3d/step-06-delivery.png",
    status: "ready",
    statusLabel: "Step 5.2 完备",
    contractSummary:
      "生成 6 轨声明式 Timeline IR 与 -14 LUFS 三轨闪避母带，经 RTX 4080 NVENC 一键渲染多比例母版，支持剪映/OTIO 双轨导出、双层自动 QC 门禁，以及带动态水印与帧级打点回流的轻量 Frame.io 外部客户审片门户。",
    inputs: ["定稿 4K 镜头与三轨音频", "FFprobe / OCR / VLM 双层质检", "版权水印门禁与订单收款态"],
    outputs: ["9:16 / 16:9 / 1:1 商用母版", "剪映草稿 & OTIO/FCPXML 工程", "带动态水印的客户帧级审片门户与锁稿凭证"],
    apiSlot: "POST /api/v1/projects/{id}/reviews/sessions · /review-portal/{token}",
    subItems: [
      { id: "timeline", label: "6 轨时间轴 IR" },
      { id: "masters", label: "多比例母版" },
      { id: "export", label: "剪映 / OTIO 导出" },
      { id: "qc", label: "双层自动质检" },
      { id: "review", label: "客户帧级审片" },
    ],
    agentSkills: ["三轨响度检查", "字幕安全区校验", "客户批注定位", "毛利与废片复盘"],
  },
];

export function BrandMark({ className = "h-5 w-5" }: { className?: string }) {
  return (
    <svg className={className} viewBox="0 0 24 24" fill="none" aria-hidden="true">
      <rect x="2" y="3" width="4.5" height="18" rx="1.5" fill="#F2C94C" />
      <rect x="9.75" y="3" width="4.5" height="18" rx="1.5" fill="#F2C94C" fillOpacity="0.62" />
      <rect x="17.5" y="3" width="4.5" height="18" rx="1.5" fill="#F2C94C" fillOpacity="0.28" />
    </svg>
  );
}

export function FloatingIcon3D({
  src,
  alt,
  size = 112,
  className = "",
}: {
  src: string;
  alt: string;
  size?: number;
  className?: string;
}) {
  return (
    <div
      className={`icon-3d-stage shrink-0 ${className}`}
      style={{ width: size, height: size }}
    >
      <img
        src={src}
        alt={alt}
        width={size}
        height={size}
        loading="eager"
        className="icon-3d-img h-full w-full object-contain select-none"
      />
    </div>
  );
}
