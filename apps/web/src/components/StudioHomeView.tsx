"use client";

import { useEffect, useState } from "react";
import {
  ArrowRight,
  Box,
  Check,
  Film,
  FolderOpen,
  Layers,
  Plus,
  Sparkles,
  Wand2,
} from "lucide-react";
import { BLUEPRINT_META, STAGE_LABELS, formatCny } from "@/lib/labels";
import type {
  BlueprintType,
  ProjectItem,
  ProviderSlot,
  ProvidersOverview,
  SkillRecipeItem,
} from "@/lib/types";
import {
  FloatingIcon3D,
  SIX_PIPELINE_STEPS,
  WORKBENCH_TYPE_CARDS,
  type StepId,
} from "./StudioIcons3D";

export type ModalityTab = "video" | "image" | "audio";

interface StudioHomeViewProps {
  projects: ProjectItem[];
  providersOverview: ProvidersOverview | null;
  skills: SkillRecipeItem[];
  mountedSkillIds: string[];
  onToggleMountSkill: (skillId: string) => void;
  onCreateProjectWithBlueprint: (bp: BlueprintType) => void;
  onOpenProjectAtStep: (projectId: string, stepId: StepId) => void;
  onOpenFileDrawer: () => void;
  onViewAllProjects: () => void;
  onOpenModalityStudio: (tab: ModalityTab, presetModel?: string) => void;
  onOpenDirector3D: () => void;
  onOpenModelsHub: () => void;
  onOpenSkillHub: () => void;
}

const SHOWREELS = [
  {
    id: "reel-01",
    code: "01",
    label: "01-商业产品光影",
    tagline: "ASSET-FIRST · 高定暗调棚拍",
    src: "/showreel/reel-01-product.mp4",
    headlineA: "商业制片",
    headlineB: "万镜成真",
    desc: "从一句需求到 3D 白模预演、锁音分镜与商业母版交付。本地 RTX 4080 零成本算力与多模型聚合路由同台协同。",
  },
  {
    id: "reel-02",
    code: "02",
    label: "02-暗调微距质感",
    tagline: "AUDIO-LOCKED · 词级时间戳强制对齐",
    src: "/showreel/reel-02-macro.mp4",
    headlineA: "先锁声画",
    headlineB: "再拍成片",
    desc: "先配音定节拍，反推 2–5 秒原子镜头与多机位运镜，让高客单商业广告告别盲抽烧钱。",
  },
  {
    id: "reel-03",
    code: "03",
    label: "03-电影级双色眩光",
    tagline: "MULTI-ROUTER · 167 级聚合模型调度",
    src: "/showreel/reel-03-cinema.mp4",
    headlineA: "多模路由",
    headlineB: "算力可控",
    desc: "一键热切 Seedance、可灵、DeepSeek 与本机 ComfyUI，并发预占与 25% 预算熔断死守每一单毛利。",
  },
  {
    id: "reel-04",
    code: "04",
    label: "04-3D 导演台预演",
    tagline: "ANIMATIC-FIRST · 浏览器零算力白模锁镜",
    src: "/showreel/reel-04-director3d.mp4",
    headlineA: "白模预演",
    headlineB: "精准锁镜",
    desc: "在纯浏览器 3D 导演台免费搭景、摆多机位与调 24h 光照，零算力导出预演片再喂给视频模型出终稿。",
  },
];

interface AccordionModelCard {
  id: string;
  name: string;
  vendor: string;
  slot: ProviderSlot;
  modalityTarget?: ModalityTab;
  priceText: string;
  badge: string;
  summary: string;
  specs: string[];
  accentTint: string;
}

const ACCORDION_CATALOG: Record<"video" | "image" | "llm" | "audio", AccordionModelCard[]> = {
  video: [
    {
      id: "seedance-2.5",
      name: "Seedance 2.5",
      vendor: "字节 · 聚合网关",
      slot: "video",
      modalityTarget: "video",
      priceText: "¥0.22 起/秒",
      badge: "原生音轨 · 多参考",
      summary: "支持最长 30 秒高一致叙事镜头，多图/参考视频/音频联合锚定，最适合高客单商业产品片与多镜连戏。",
      specs: ["原生音轨", "4K 可选", "受 Animatic 门禁保护"],
      accentTint: "from-[#2d2311] via-[#171512] to-[#0f1014]",
    },
    {
      id: "kling-4.5-preview",
      name: "可灵 4.5 预览版",
      vendor: "快手 · 聚合网关",
      slot: "video",
      modalityTarget: "video",
      priceText: "¥0.42 起/秒",
      badge: "45s 长镜 · 样片档",
      summary: "支持双声道原生音轨与 480P 低价样片试拍模式，人物肢体物理连贯度极高。",
      specs: ["1080P 双声道", "样片省钱档", "精准运镜响应"],
      accentTint: "from-[#1c232d] via-[#13161d] to-[#0f1014]",
    },
    {
      id: "happy-wan",
      name: "阿里 Happy Wan",
      vendor: "阿里巴巴 · 聚合网关",
      slot: "video",
      modalityTarget: "video",
      priceText: "¥0.17 起/秒",
      badge: "45s 直出 · 性价比",
      summary: "单次最长 45 秒直出，适合电商信息流广告快速批量测款与节奏试错。",
      specs: ["超低单秒价", "45s 长片段", "快速出样"],
      accentTint: "from-[#241b2c] via-[#15131c] to-[#0f1014]",
    },
    {
      id: "minimax-h3",
      name: "MiniMax H3",
      vendor: "海螺 · 聚合网关",
      slot: "video",
      modalityTarget: "video",
      priceText: "¥0.35 起/秒",
      badge: "2K 原生音轨",
      summary: "兼顾画质锐度与商业人像表现力，支持数字人口播与对口型精修。",
      specs: ["2K 高清", "人物稳定", "口型联动"],
      accentTint: "from-[#142623] via-[#111918] to-[#0f1014]",
    },
    {
      id: "wan-2.1-4080-local",
      name: "Wan 2.1 · 4080 本机",
      vendor: "本机 RTX 4080 SUPER",
      slot: "video",
      modalityTarget: "video",
      priceText: "¥0.00 / 秒",
      badge: "本机零边际费",
      summary: "通过 AIVS 4080 单卡显存互斥队列离线渲染，客户涉密素材绝不出本机。",
      specs: ["¥0 算力费", "16GB 显存互斥", "数据私有"],
      accentTint: "from-[#17281e] via-[#111915] to-[#0f1014]",
    },
    {
      id: "veo-3-fast",
      name: "Google Veo 3 Fast",
      vendor: "Google · 原生/聚合",
      slot: "video",
      modalityTarget: "video",
      priceText: "¥1.10 起/秒",
      badge: "电影级光影物理",
      summary: "顶级电影镜头物理模拟与高复杂度光影折射，适合高预算品牌大片 Hero 镜头。",
      specs: ["电影物理光影", "旗舰母版档", "高动态范围"],
      accentTint: "from-[#2a2216] via-[#171511] to-[#0f1014]",
    },
  ],
  image: [
    {
      id: "comfyui-flux-fp8",
      name: "ComfyUI Flux FP8",
      vendor: "本机 RTX 4080 SUPER",
      slot: "image",
      modalityTarget: "image",
      priceText: "¥0.00 / 张",
      badge: "本地 4080 零成本",
      summary: "专攻圣经资产三视图与高定暗黑棚拍底图，在本地 4080 上无限次抽卡零边际算力费。",
      specs: ["¥0 无限试稿", "16GB FP8 满速", "Asset-First 主力"],
      accentTint: "from-[#16281e] via-[#111815] to-[#0f1014]",
    },
    {
      id: "seedream-5.5",
      name: "豆包 Seedream 5.5",
      vendor: "字节 · 聚合网关",
      slot: "image",
      modalityTarget: "image",
      priceText: "¥0.14 起/张",
      badge: "10 图融合 · 图层拆分",
      summary: "支持最多 10 张参考图风格融合与前景图层拆分，商业商品主图与详情页利器。",
      specs: ["10 参考图融合", "2K/3K 输出", "高一致商品图"],
      accentTint: "from-[#2d2211] via-[#171512] to-[#0f1014]",
    },
    {
      id: "gpt-image-1",
      name: "GT Image 2 / 1",
      vendor: "OpenAI / 聚合网关",
      slot: "image",
      modalityTarget: "image",
      priceText: "¥0.30 起/张",
      badge: "语义精准 · 排版强",
      summary: "对复杂中文商业简报和构图指令理解极准，适合概念海报与精准局部编辑。",
      specs: ["16 图融合槽", "PNG/JPEG 可选", "语义零偏差"],
      accentTint: "from-[#1a2230] via-[#12151d] to-[#0f1014]",
    },
    {
      id: "kling-image-4.0",
      name: "可灵图片 4.0",
      vendor: "快手 · 聚合网关",
      slot: "image",
      modalityTarget: "image",
      priceText: "¥0.20 起/张",
      badge: "最高 8K 细节",
      summary: "与可灵视频同源视觉底座，生成首尾帧关键图后直出视频一致性最佳。",
      specs: ["2K/4K/8K", "视频同源锚点", "人像自然"],
      accentTint: "from-[#251b2c] via-[#15131c] to-[#0f1014]",
    },
    {
      id: "flux-pro-1.1",
      name: "Flux Pro 1.1",
      vendor: "BFL · 聚合网关",
      slot: "image",
      modalityTarget: "image",
      priceText: "¥0.29 起/张",
      badge: "高定摄影质感",
      summary: "商业级微距金属、玻璃与影棚布光表现突出，无塑料感。",
      specs: ["写实棚拍", "微距材质强", "快速出图"],
      accentTint: "from-[#232018] via-[#151412] to-[#0f1014]",
    },
  ],
  llm: [
    {
      id: "deepseek-chat",
      name: "DeepSeek V4.1 / Chat",
      vendor: "DeepSeek · 官方/聚合",
      slot: "llm",
      priceText: "¥0.002 / 1K in",
      badge: "高性价比编剧大脑",
      summary: "强中文商业文案与结构化 JSON 稳定输出，驱动策略师、编剧与 10 条可拍性 Linter 审查。",
      specs: ["强 Schema 输出", "极低 Token 成本", "广告法雷达"],
      accentTint: "from-[#1a2332] via-[#12161e] to-[#0f1014]",
    },
    {
      id: "gemini-2.5-flash",
      name: "Gemini 2.5 Flash",
      vendor: "Google · 原生/聚合",
      slot: "llm",
      priceText: "¥0.0022 / 1K in",
      badge: "百万上下文 · 原生视频",
      summary: "原生直读参考视频与音频，负责入口 01 爆款节奏骨架拆解与长剧本全局连戏审校。",
      specs: ["1M 上下文", "原生视频理解", "极速响应"],
      accentTint: "from-[#2c2312] via-[#171512] to-[#0f1014]",
    },
    {
      id: "qwen-max",
      name: "通义千问 Max",
      vendor: "阿里云 · DashScope",
      slot: "llm",
      priceText: "¥0.02 / 1K in",
      badge: "本土商业文案旗舰",
      summary: "对国内品牌调性、抖音/小红书平台语境和广告法红线把握极准。",
      specs: ["中文商业语感", "平台方言", "国内直连稳定"],
      accentTint: "from-[#241b2c] via-[#15131c] to-[#0f1014]",
    },
    {
      id: "claude-sonnet-4-20250514",
      name: "Claude Sonnet 4",
      vendor: "Anthropic · 聚合网关",
      slot: "llm",
      priceText: "¥0.022 / 1K in",
      badge: "导演分镜推理标杆",
      summary: "极强的长剧本文本张力与多镜头视听语言设计能力，适合高端品牌 TCV 剧本精修。",
      specs: ["视听调度细腻", "低幻觉率", "英文 Prompt 顶配"],
      accentTint: "from-[#281e16] via-[#171412] to-[#0f1014]",
    },
    {
      id: "doubao-1-5-pro-32k",
      name: "豆包 Seed Pro",
      vendor: "火山方舟 · 聚合网关",
      slot: "llm",
      priceText: "¥0.0008 / 1K in",
      badge: "极速低成本",
      summary: "超高并发与极低 Token 单价，适合批量短剧剧本初稿与提示词多版本变体扩展。",
      specs: ["极速吞吐", "批量低耗", "字节生态协同"],
      accentTint: "from-[#162624] via-[#111918] to-[#0f1014]",
    },
  ],
  audio: [
    {
      id: "hailuo-voice-2.8",
      name: "海螺 语音克隆 2.8",
      vendor: "MiniMax · 聚合网关",
      slot: "tts",
      modalityTarget: "audio",
      priceText: "¥0.42 / 万字",
      badge: "328 音色 · 声纹克隆",
      summary: "支持 10 秒参考音频复刻品牌专属声纹，语速、情绪与影棚音效精细可控，Audio-Locked 主力。",
      specs: ["专属品牌声纹", "HD/Turbo 双档", "情绪微调"],
      accentTint: "from-[#2a2112] via-[#161512] to-[#0f1014]",
    },
    {
      id: "doubao-tts-3.0",
      name: "豆包 语音合成 3.0",
      vendor: "字节 · 聚合网关",
      slot: "tts",
      modalityTarget: "audio",
      priceText: "¥0.18 / 万字",
      badge: "119 语种 · 同步 SRT",
      summary: "高自然度商业旁白与多角色对白，同步输出精准时间轴字幕，无缝衔接反推原子分镜。",
      specs: ["同步 SRT 时间轴", "方言/多语种", "口播自然"],
      accentTint: "from-[#1a2230] via-[#12161d] to-[#0f1014]",
    },
    {
      id: "suno-v6",
      name: "Suno v6 音乐生成",
      vendor: "Suno · 聚合网关",
      slot: "music_sfx",
      modalityTarget: "audio",
      priceText: "¥0.50 起/首",
      badge: "原声配乐 · 品牌主题曲",
      summary: "按商业片情绪节拍定制无版权纠纷原创 BGM 或品牌主题曲，44.1kHz 高保真输出。",
      specs: ["纯音乐/人声双模", "排除风格控制", "商用版权可控"],
      accentTint: "from-[#251b2c] via-[#15131c] to-[#0f1014]",
    },
    {
      id: "cosyvoice2-4080-local",
      name: "CosyVoice2 · 4080 本机",
      vendor: "本机 RTX 4080 SUPER",
      slot: "tts",
      modalityTarget: "audio",
      priceText: "¥0.00 / 字",
      badge: "本地 4080 零成本",
      summary: "本机离线高自然度声纹克隆与旁白合成，反复修改文案试听零费用。",
      specs: ["¥0 无限重录", "离线低延迟", "数据私有"],
      accentTint: "from-[#16281e] via-[#111815] to-[#0f1014]",
    },
    {
      id: "elevenlabs-sfx",
      name: "ElevenLabs SFX",
      vendor: "ElevenLabs · 聚合/直连",
      slot: "music_sfx",
      modalityTarget: "audio",
      priceText: "¥0.12 起/秒",
      badge: "商业拟音音效",
      summary: "精准生成咖啡萃取、金属咔哒、转场 Whoosh 等瞬态商业拟音，撑起前 3 秒听觉钩子。",
      specs: ["瞬态拟音强", "时长精确", "三轨混音素材"],
      accentTint: "from-[#232018] via-[#151412] to-[#0f1014]",
    },
  ],
};

const COVER_ARTS: Record<BlueprintType, string> = {
  product_ad: "/art/amber-product.svg",
  talking_head: "/art/studio-arch.svg",
  short_drama: "/art/dusk-city.svg",
  viral_ab: "/art/dusk-city.svg",
};

export function StudioHomeView({
  projects,
  providersOverview,
  skills,
  mountedSkillIds,
  onToggleMountSkill,
  onCreateProjectWithBlueprint,
  onOpenProjectAtStep,
  onOpenFileDrawer,
  onViewAllProjects,
  onOpenModalityStudio,
  onOpenDirector3D,
  onOpenModelsHub,
  onOpenSkillHub,
}: StudioHomeViewProps) {
  const [activeReelIdx, setActiveReelIdx] = useState(0);
  const [selectedBp, setSelectedBp] = useState<BlueprintType>("product_ad");
  const [staggerMode, setStaggerMode] = useState<"business" | "steps">("business");
  const [accordionTab, setAccordionTab] = useState<"video" | "image" | "llm" | "audio">("video");
  const [expandedModelIdx, setExpandedModelIdx] = useState(0);

  // 每 6 秒自动轮播展映台（遵循 4 段进度条节奏）
  useEffect(() => {
    const timer = setInterval(() => {
      setActiveReelIdx((prev) => (prev + 1) % SHOWREELS.length);
    }, 6000);
    return () => clearInterval(timer);
  }, []);

  const activeReel = SHOWREELS[activeReelIdx];
  const selectedCard = WORKBENCH_TYPE_CARDS.find((c) => c.blueprint === selectedBp) || WORKBENCH_TYPE_CARDS[3];
  const activeModels = ACCORDION_CATALOG[accordionTab];
  const safeExpandedIdx = Math.min(expandedModelIdx, activeModels.length - 1);

  // 用真实后端槽位状态增强模型手风琴展示
  const liveSlotMap = new Map(providersOverview?.slots.map((s) => [s.slot, s]) || []);

  const handleClickStep = (stepId: StepId) => {
    if (projects.length > 0) {
      onOpenProjectAtStep(projects[0].id, stepId);
    } else {
      onCreateProjectWithBlueprint(selectedBp);
    }
  };

  return (
    <div className="w-full pb-16">
      {/* ================================================================
          第一层：全幅循环大片展映 Hero（本地 RTX 4080 NVENC 合成，零外网依赖）
         ================================================================ */}
      <section
        aria-label="展映台"
        className="relative isolate min-h-[430px] w-full overflow-hidden border-b border-[var(--border-subtle)] bg-[#07080a] lg:min-h-[490px]"
      >
        <video
          key={activeReel.src}
          src={activeReel.src}
          autoPlay
          muted
          loop
          playsInline
          className="pointer-events-none absolute inset-0 h-full w-full object-cover opacity-80"
        />
        {/* 电影感暗角渐变层：保证左文极度锐利、底缘无缝融进 #0B0C0E */}
        <div
          className="pointer-events-none absolute inset-0"
          style={{
            background:
              "linear-gradient(90deg, rgba(11,12,14,0.92) 0%, rgba(11,12,14,0.58) 48%, rgba(11,12,14,0.28) 100%), linear-gradient(180deg, rgba(11,12,14,0.35) 0%, rgba(11,12,14,0.12) 45%, #0b0c0e 100%)",
          }}
        />

        <div className="relative z-10 mx-auto flex min-h-[430px] max-w-[1360px] flex-col justify-between px-5 pb-9 pt-10 lg:min-h-[490px] lg:flex-row lg:items-end lg:px-10 lg:pb-12">
          {/* 左：高定电影斜体主标题 + 极简药丸双 CTA */}
          <div className="max-w-[660px] space-y-5">
            <div className="inline-flex items-center gap-2 rounded-full border border-[var(--accent-border)] bg-[#14130f]/80 px-3 py-1 text-[11.5px] font-medium tracking-[0.12em] text-[var(--accent-bright)] backdrop-blur-md">
              <span className="h-1.5 w-1.5 rounded-full bg-[var(--accent)]" />
              {activeReel.tagline}
            </div>

            <h1 className="cinema-display-title text-[40px] font-black leading-[1.06] text-[var(--text-primary)] sm:text-[52px] lg:text-[62px]">
              <span className="block">{activeReel.headlineA}</span>
              <span className="block pl-5 text-[var(--accent-bright)] sm:pl-9">{activeReel.headlineB}</span>
            </h1>

            <p className="max-w-[540px] text-[14px] leading-relaxed text-[var(--text-secondary)] sm:text-[15px]">
              {activeReel.desc}
            </p>

            <div className="flex flex-wrap items-center gap-3 pt-1">
              <button
                type="button"
                onClick={() => onCreateProjectWithBlueprint(selectedBp)}
                className="inline-flex items-center gap-2 rounded-full bg-[var(--accent)] px-6 py-2.5 text-[14px] font-semibold text-[var(--accent-ink)] shadow-[0_8px_30px_rgba(242,201,76,0.28)] transition-all hover:-translate-y-0.5 hover:bg-[var(--accent-bright)]"
              >
                开始制片
                <ArrowRight className="h-4 w-4" />
              </button>

              <button
                type="button"
                onClick={onOpenDirector3D}
                className="inline-flex items-center gap-2 rounded-full border border-white/15 bg-[#121318]/80 px-5 py-2.5 text-[13.5px] font-medium text-[var(--text-primary)] backdrop-blur-md transition-colors hover:border-[var(--accent-border)] hover:text-[var(--accent-bright)]"
              >
                <Box className="h-4 w-4 text-[var(--accent)]" />
                3D 导演台白模预演
              </button>

              <button
                type="button"
                onClick={() => onOpenModalityStudio("video")}
                className="inline-flex items-center gap-2 rounded-full border border-white/10 bg-white/[0.04] px-4 py-2.5 text-[13.5px] font-medium text-[var(--text-secondary)] backdrop-blur-md transition-colors hover:border-white/25 hover:text-[var(--text-primary)]"
              >
                <Film className="h-4 w-4" />
                单模态悬浮工坊
              </button>
            </div>
          </div>

          {/* 右：4 段极细进度条展映切换器 */}
          <div className="mt-8 w-full max-w-[340px] space-y-2.5 lg:mt-0">
            <div className="flex items-center justify-between text-[12px] font-medium text-[var(--text-secondary)]">
              <span>{activeReel.label}</span>
              <span className="tabular font-mono text-[var(--accent-bright)]">
                {activeReel.code} / 0{SHOWREELS.length}
              </span>
            </div>
            <div role="tablist" aria-label="切换展映片" className="grid grid-cols-4 gap-2">
              {SHOWREELS.map((reel, idx) => {
                const isActive = idx === activeReelIdx;
                return (
                  <button
                    key={reel.id}
                    type="button"
                    role="tab"
                    aria-selected={isActive}
                    aria-label={reel.label}
                    onClick={() => setActiveReelIdx(idx)}
                    className="group py-2 text-left"
                  >
                    <span className="relative block h-[3px] w-full overflow-hidden rounded-full bg-white/15">
                      {isActive && (
                        <span
                          key={`${reel.id}-${activeReelIdx}`}
                          className="animate-reel-progress absolute inset-0 block rounded-full bg-[var(--accent)]"
                        />
                      )}
                      {idx < activeReelIdx && (
                        <span className="absolute inset-0 block rounded-full bg-white/45" />
                      )}
                    </span>
                    <span
                      className={`mt-1.5 block truncate text-[11px] transition-colors ${
                        isActive
                          ? "font-medium text-[var(--text-primary)]"
                          : "text-[var(--text-muted)] group-hover:text-[var(--text-secondary)]"
                      }`}
                    >
                      {reel.label.slice(3)}
                    </span>
                  </button>
                );
              })}
            </div>
          </div>
        </div>
      </section>

      <div className="mx-auto w-full max-w-[1360px] space-y-14 px-5 pt-10 lg:px-10">
        {/* ================================================================
            第二层：错落高差（Staggered Offset）竖版动态 3D 制片矩阵
           ================================================================ */}
        <section className="space-y-6">
          <div className="flex flex-wrap items-end justify-between gap-4">
            <div>
              <div className="text-[11.5px] font-medium uppercase tracking-[0.18em] text-[var(--accent)]">
                STUDIO PIPELINE & MODULES
              </div>
              <h2 className="mt-1 text-[22px] font-semibold tracking-[-0.02em] text-[var(--text-primary)]">
                商业生产线与核心工坊
              </h2>
            </div>

            <div className="flex flex-wrap items-center gap-2.5">
              <div className="inline-flex rounded-full border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-1">
                <button
                  type="button"
                  onClick={() => setStaggerMode("business")}
                  className={`rounded-full px-3.5 py-1 text-[12.5px] font-medium transition-colors ${
                    staggerMode === "business"
                      ? "bg-[var(--accent)] text-[var(--accent-ink)]"
                      : "text-[var(--text-muted)] hover:text-[var(--text-primary)]"
                  }`}
                >
                  4 大赛道 + 硬核工坊
                </button>
                <button
                  type="button"
                  onClick={() => setStaggerMode("steps")}
                  className={`rounded-full px-3.5 py-1 text-[12.5px] font-medium transition-colors ${
                    staggerMode === "steps"
                      ? "bg-[var(--accent)] text-[var(--accent-ink)]"
                      : "text-[var(--text-muted)] hover:text-[var(--text-primary)]"
                  }`}
                >
                  6 大工业制片步骤（01–06）
                </button>
              </div>

              <button
                type="button"
                onClick={onOpenFileDrawer}
                className="inline-flex items-center gap-1.5 rounded-full border border-[var(--border-strong)] bg-[var(--bg-surface)] px-3.5 py-1.5 text-[12.5px] text-[var(--text-secondary)] hover:border-[var(--accent-border)] hover:text-[var(--text-primary)]"
              >
                <FolderOpen className="h-3.5 w-3.5 text-[var(--accent)]" />
                存 / 调文件
              </button>
            </div>
          </div>

          {staggerMode === "business" ? (
            /* 错落高差 6 张竖版卡（4 大 3D 商业业务赛道 + 3D 导演台 + 单模态悬浮工坊） */
            <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-6">
              {WORKBENCH_TYPE_CARDS.map((card, idx) => {
                const active = selectedBp === card.blueprint;
                const isOffset = idx % 2 === 1;
                return (
                  <button
                    key={card.blueprint}
                    type="button"
                    aria-pressed={active}
                    onClick={() => setSelectedBp(card.blueprint)}
                    onDoubleClick={() => onCreateProjectWithBlueprint(card.blueprint)}
                    className={`group stagger-card flex min-h-[296px] flex-col justify-between rounded-2xl p-4 text-left ${
                      active ? "lox-card-active card-3d-active" : ""
                    } ${isOffset ? "xl:mt-7" : ""}`}
                  >
                    <div className="flex items-center justify-between">
                      <span className="tabular font-mono text-[11px] tracking-[0.14em] text-[var(--text-muted)]">
                        {card.code}
                      </span>
                      {active ? (
                        <span className="grid h-5 w-5 place-items-center rounded-full bg-[var(--accent)] text-[var(--accent-ink)]">
                          <Check className="h-3.5 w-3.5 stroke-[2.8]" />
                        </span>
                      ) : (
                        <span className="h-4 w-4 rounded-full border border-[var(--border-strong)]" />
                      )}
                    </div>

                    <div className="my-2 flex justify-center">
                      <FloatingIcon3D src={card.iconSrc} alt={card.title} size={136} />
                    </div>

                    <div>
                      <div className="text-[16px] font-semibold tracking-[-0.01em] text-[var(--text-primary)]">
                        {card.title}
                      </div>
                      <div className="mt-1 text-[12px] leading-relaxed text-[var(--text-muted)]">
                        {card.subtitle}
                      </div>
                      <div className="mt-3 inline-flex items-center gap-1 text-[11.5px] font-medium text-[var(--accent)] opacity-85 transition-opacity group-hover:opacity-100">
                        {active ? "已选定蓝图 · 双击建项" : "点击设为默认蓝图"}
                      </div>
                    </div>
                  </button>
                );
              })}

              {/* 第 5 张错落卡：3D 导演台（白模预演 · 精准锁镜） */}
              <button
                type="button"
                onClick={onOpenDirector3D}
                className="group stagger-card flex min-h-[296px] flex-col justify-between overflow-hidden rounded-2xl border-[var(--accent-border)]/50 p-4 text-left"
              >
                <div className="flex items-center justify-between">
                  <span className="rounded-full bg-[var(--accent-surface)] px-2 py-0.5 text-[10.5px] font-semibold text-[var(--accent-bright)]">
                    NEW · 零算力
                  </span>
                  <Box className="h-4 w-4 text-[var(--accent)]" />
                </div>

                <div className="relative my-2 flex h-[136px] items-center justify-center overflow-hidden rounded-xl border border-white/10 bg-[#08090c]">
                  <video
                    src="/showreel/reel-04-director3d.mp4"
                    autoPlay
                    muted
                    loop
                    playsInline
                    className="h-full w-full object-cover opacity-85 transition-transform duration-500 group-hover:scale-105"
                  />
                  <span className="absolute bottom-2 left-2 rounded bg-black/75 px-1.5 py-0.5 font-mono text-[10px] text-[var(--accent-bright)]">
                    WebGL 3D PRE-VIS
                  </span>
                </div>

                <div>
                  <div className="text-[16px] font-semibold text-[var(--text-primary)] group-hover:text-[var(--accent-bright)]">
                    3D 导演台
                  </div>
                  <div className="mt-1 text-[12px] leading-relaxed text-[var(--text-muted)]">
                    白模摆机位 · 24h 光照 · 免费导出预演 MP4
                  </div>
                  <div className="mt-3 inline-flex items-center gap-1 text-[11.5px] font-medium text-[var(--accent)]">
                    进入白模棚 <ArrowRight className="h-3 w-3" />
                  </div>
                </div>
              </button>

              {/* 第 6 张错落卡（下错）：单模态底部悬浮胶囊工坊 */}
              <button
                type="button"
                onClick={() => onOpenModalityStudio("video")}
                className="group stagger-card flex min-h-[296px] flex-col justify-between overflow-hidden rounded-2xl p-4 text-left xl:mt-7"
              >
                <div className="flex items-center justify-between">
                  <span className="rounded-full bg-white/[0.06] px-2 py-0.5 text-[10.5px] font-medium text-[var(--text-secondary)]">
                    悬浮胶囊坞
                  </span>
                  <Wand2 className="h-4 w-4 text-[var(--accent)]" />
                </div>

                <div className="relative my-2 flex h-[136px] items-center justify-center overflow-hidden rounded-xl border border-white/10 bg-[#08090c]">
                  <video
                    src="/showreel/reel-03-cinema.mp4"
                    autoPlay
                    muted
                    loop
                    playsInline
                    className="h-full w-full object-cover opacity-85 transition-transform duration-500 group-hover:scale-105"
                  />
                  <span className="absolute bottom-2 left-2 rounded bg-black/75 px-1.5 py-0.5 font-mono text-[10px] text-[var(--text-primary)]">
                    25 运镜 · 实时报价
                  </span>
                </div>

                <div>
                  <div className="text-[16px] font-semibold text-[var(--text-primary)] group-hover:text-[var(--accent-bright)]">
                    单模态工坊
                  </div>
                  <div className="mt-1 text-[12px] leading-relaxed text-[var(--text-muted)]">
                    视频 / 图像 / 音频 · 底部悬浮胶囊与策略路由
                  </div>
                  <div className="mt-3 inline-flex items-center gap-1 text-[11.5px] font-medium text-[var(--accent)]">
                    打开工坊 <ArrowRight className="h-3 w-3" />
                  </div>
                </div>
              </button>
            </div>
          ) : (
            /* 错落高差 6 大工业制片步骤（完整保留 6 枚 PBR 3D 步骤雕塑图标） */
            <div className="grid grid-cols-2 gap-4 md:grid-cols-3 xl:grid-cols-6">
              {SIX_PIPELINE_STEPS.map((step, idx) => {
                const isReady = step.status === "ready";
                return (
                  <button
                    key={step.id}
                    type="button"
                    onClick={() => handleClickStep(step.id)}
                    className={`group stagger-card flex min-h-[280px] flex-col justify-between rounded-2xl p-4 text-left ${
                      idx % 2 === 1 ? "xl:mt-7" : ""
                    }`}
                  >
                    <div className="flex items-center justify-between text-[12px]">
                      <span className="tabular font-mono font-semibold text-[var(--accent)]">
                        STEP {step.index}
                      </span>
                      <span className={isReady ? "font-medium text-[var(--ok)]" : "text-[var(--text-muted)]"}>
                        {step.statusLabel}
                      </span>
                    </div>

                    <div className="my-2 flex justify-center">
                      <FloatingIcon3D src={step.iconSrc} alt={step.title} size={112} />
                    </div>

                    <div>
                      <div className="text-[15.5px] font-semibold text-[var(--text-primary)] group-hover:text-[var(--accent-bright)]">
                        {step.title}
                      </div>
                      <p className="mt-1 text-[12px] leading-snug text-[var(--text-muted)]">
                        {step.shortDesc}
                      </p>
                    </div>
                  </button>
                );
              })}
            </div>
          )}
        </section>

        {/* ================================================================
            第三层：热门模型横向手风琴展柜（1 张展开大卡 + 竖条折拢平滑切换）
           ================================================================ */}
        <section className="space-y-5 border-t border-[var(--border-subtle)] pt-10">
          <div className="flex flex-wrap items-center justify-between gap-4">
            <div className="flex flex-wrap items-center gap-4">
              <h2 className="text-[22px] font-semibold tracking-[-0.02em] text-[var(--text-primary)]">
                热门模型矩阵
              </h2>
              <div className="inline-flex rounded-full border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-1">
                {(
                  [
                    { id: "video", label: "视频" },
                    { id: "image", label: "图片" },
                    { id: "llm", label: "对话编剧" },
                    { id: "audio", label: "音频配乐" },
                  ] as const
                ).map((t) => (
                  <button
                    key={t.id}
                    type="button"
                    onClick={() => {
                      setAccordionTab(t.id);
                      setExpandedModelIdx(0);
                    }}
                    className={`rounded-full px-3.5 py-1 text-[12.5px] font-medium transition-colors ${
                      accordionTab === t.id
                        ? "bg-[var(--accent)] text-[var(--accent-ink)]"
                        : "text-[var(--text-muted)] hover:text-[var(--text-primary)]"
                    }`}
                  >
                    {t.label}
                  </button>
                ))}
              </div>
            </div>

            <button
              type="button"
              onClick={onOpenModelsHub}
              className="inline-flex items-center gap-1.5 text-[13px] font-medium text-[var(--accent)] hover:text-[var(--accent-bright)]"
            >
              全部模型与聚合网关路由
              <ArrowRight className="h-3.5 w-3.5" />
            </button>
          </div>

          {/* 桌面端横向手风琴（min-h 330px），小屏自然纵排 */}
          <div className="flex flex-col gap-2.5 lg:h-[330px] lg:flex-row">
            {activeModels.map((model, idx) => {
              const isExpanded = idx === safeExpandedIdx;
              const liveSlot = liveSlotMap.get(model.slot);
              const isCurrentBound = liveSlot?.model_name === model.id;
              return (
                <div
                  key={model.id}
                  onMouseEnter={() => setExpandedModelIdx(idx)}
                  onClick={() => setExpandedModelIdx(idx)}
                  role="button"
                  tabIndex={0}
                  onKeyDown={(e) => {
                    if (e.key === "Enter" || e.key === " ") setExpandedModelIdx(idx);
                  }}
                  className={`model-accordion-strip relative flex cursor-pointer overflow-hidden rounded-2xl border bg-gradient-to-br ${model.accentTint} ${
                    isExpanded
                      ? "border-[var(--accent-border)] p-6 lg:flex-[3.4]"
                      : "border-[var(--border-subtle)] p-4 opacity-85 hover:border-[var(--border-strong)] hover:opacity-100 lg:flex-[0.68] lg:items-center lg:justify-center"
                  }`}
                >
                  {isExpanded ? (
                    <div className="flex h-full w-full flex-col justify-between gap-4">
                      <div className="space-y-3">
                        <div className="flex flex-wrap items-center justify-between gap-2">
                          <span className="rounded-full border border-[var(--accent-border)] bg-[var(--accent-surface)] px-2.5 py-0.5 text-[11px] font-medium text-[var(--accent-bright)]">
                            {model.badge}
                          </span>
                          <span className="tabular font-mono text-[13px] font-semibold text-[var(--accent-bright)]">
                            {model.priceText}
                          </span>
                        </div>

                        <div>
                          <div className="flex items-center gap-2">
                            <h3 className="text-[22px] font-bold tracking-[-0.02em] text-[var(--text-primary)]">
                              {model.name}
                            </h3>
                            {isCurrentBound && (
                              <span className="rounded bg-[var(--ok-surface)] px-2 py-0.5 text-[11px] font-medium text-[var(--ok)]">
                                当前槽位活跃
                              </span>
                            )}
                          </div>
                          <div className="mt-0.5 text-[12.5px] text-[var(--text-muted)]">
                            {model.vendor} · 路由策略：{liveSlot?.routing_strategy_label || "本地 4080 零成本优先"}
                          </div>
                        </div>

                        <p className="max-w-[520px] text-[13.5px] leading-relaxed text-[var(--text-secondary)]">
                          {model.summary}
                        </p>

                        <div className="flex flex-wrap gap-2 pt-1">
                          {model.specs.map((sp) => (
                            <span
                              key={sp}
                              className="rounded-md border border-white/10 bg-black/35 px-2.5 py-1 text-[11.5px] text-[var(--text-secondary)]"
                            >
                              {sp}
                            </span>
                          ))}
                        </div>
                      </div>

                      <div className="flex flex-wrap items-center gap-2.5">
                        <button
                          type="button"
                          onClick={(e) => {
                            e.stopPropagation();
                            if (model.modalityTarget) {
                              onOpenModalityStudio(model.modalityTarget, model.id);
                            } else {
                              onOpenModelsHub();
                            }
                          }}
                          className="inline-flex items-center gap-1.5 rounded-full bg-[var(--accent)] px-4 py-2 text-[13px] font-semibold text-[var(--accent-ink)] transition-colors hover:bg-[var(--accent-bright)]"
                        >
                          {model.modalityTarget ? "立即进入工坊" : "配置此编剧大脑"}
                          <ArrowRight className="h-3.5 w-3.5" />
                        </button>
                        <button
                          type="button"
                          onClick={(e) => {
                            e.stopPropagation();
                            onOpenModelsHub();
                          }}
                          className="rounded-full border border-white/15 bg-black/30 px-3.5 py-2 text-[12.5px] text-[var(--text-secondary)] hover:border-[var(--accent-border)] hover:text-[var(--text-primary)]"
                        >
                          切换聚合 API Key
                        </button>
                      </div>
                    </div>
                  ) : (
                    /* 折拢态：桌面竖排优雅光条，移动端紧凑单行 */
                    <div className="flex w-full items-center justify-between lg:h-full lg:flex-col lg:py-2">
                      <span className="tabular font-mono text-[11px] text-[var(--accent)]">
                        0{idx + 1}
                      </span>
                      <span className="text-[14px] font-semibold text-[var(--text-primary)] lg:vertical-strip-label lg:tracking-[0.12em]">
                        {model.name}
                      </span>
                      <span className="tabular text-[11px] text-[var(--text-muted)] lg:hidden">
                        {model.priceText}
                      </span>
                    </div>
                  )}
                </div>
              );
            })}
          </div>
        </section>

        {/* ================================================================
            第四层：继续创作（最近项目 + 导演 Skill 配方速览）
           ================================================================ */}
        <section className="grid grid-cols-1 gap-8 border-t border-[var(--border-subtle)] pt-10 xl:grid-cols-12">
          {/* 左 8 列：继续创作（最近商业项目 16:9 剧照卡） */}
          <div className="space-y-5 xl:col-span-8">
            <div className="flex items-center justify-between">
              <h2 className="text-[20px] font-semibold tracking-[-0.015em] text-[var(--text-primary)]">
                继续创作
              </h2>
              <button
                type="button"
                onClick={onViewAllProjects}
                className="inline-flex items-center gap-1 text-[13px] font-medium text-[var(--accent)] hover:text-[var(--accent-bright)]"
              >
                全部项目（{projects.length}）
                <ArrowRight className="h-3.5 w-3.5" />
              </button>
            </div>

            <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-3">
              {projects.slice(0, 2).map((p, idx) => {
                const art =
                  idx === 1 && p.blueprint_type === "product_ad"
                    ? "/art/dusk-city.svg"
                    : COVER_ARTS[p.blueprint_type];
                return (
                  <button
                    key={p.id}
                    type="button"
                    onClick={() => onOpenProjectAtStep(p.id, p.stage === "INTAKE" ? "step1" : "step2")}
                    className="group overflow-hidden rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] text-left transition-all hover:-translate-y-0.5 hover:border-[var(--accent-border)]"
                  >
                    <div className="relative aspect-[16/9] w-full overflow-hidden bg-[#0e1014]">
                      <img
                        src={art}
                        alt=""
                        className="h-full w-full object-cover opacity-85 transition-transform duration-300 group-hover:scale-[1.04]"
                      />
                      <div className="pointer-events-none absolute inset-0 bg-gradient-to-t from-[#121317] via-transparent to-transparent" />
                      <span className="absolute left-3 top-2.5 rounded-md border border-white/10 bg-[#0b0c0e]/80 px-2 py-0.5 text-[11px] text-[var(--text-secondary)] backdrop-blur-sm">
                        {BLUEPRINT_META[p.blueprint_type].name.split(" / ")[0]}
                      </span>
                    </div>
                    <div className="px-4 py-3.5">
                      <div className="truncate text-[14.5px] font-semibold text-[var(--text-primary)]">
                        {p.title}
                      </div>
                      <div className="tabular mt-2 flex items-center justify-between text-[12px]">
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
                className="flex min-h-[200px] flex-col items-center justify-center rounded-2xl border border-dashed border-[var(--border-strong)] bg-[var(--bg-surface)]/50 p-5 text-center transition-colors hover:border-[var(--accent-border)] hover:bg-[var(--bg-surface)]"
              >
                <span className="grid h-10 w-10 place-items-center rounded-xl border border-[var(--accent-border)] bg-[var(--accent-surface)] text-[var(--accent)]">
                  <Plus className="h-5 w-5" />
                </span>
                <span className="mt-3 text-[14.5px] font-semibold text-[var(--text-primary)]">
                  新建{selectedCard.title}
                </span>
                <span className="mt-1 text-[12px] text-[var(--text-muted)]">
                  支持「精品 6 步」与「批量圣经直出」双轨
                </span>
              </button>
            </div>
          </div>

          {/* 右 4 列：热门商业导演 Skill 配方（一键挂载） */}
          <div className="space-y-4 xl:col-span-4">
            <div className="flex items-center justify-between">
              <div className="flex items-center gap-2">
                <Sparkles className="h-4 w-4 text-[var(--accent)]" />
                <h2 className="text-[20px] font-semibold tracking-[-0.015em] text-[var(--text-primary)]">
                  商业导演 Skill
                </h2>
              </div>
              <button
                type="button"
                onClick={onOpenSkillHub}
                className="inline-flex items-center gap-1 text-[13px] font-medium text-[var(--accent)] hover:text-[var(--accent-bright)]"
              >
                全部 {skills.length} 项
                <ArrowRight className="h-3.5 w-3.5" />
              </button>
            </div>

            <div className="space-y-2.5">
              {skills.slice(0, 3).map((sk) => {
                const mounted = mountedSkillIds.includes(sk.id);
                return (
                  <div
                    key={sk.id}
                    className={`rounded-xl border p-3.5 transition-colors ${
                      mounted
                        ? "border-[var(--accent-border)] bg-[var(--accent-surface)]/50"
                        : "border-[var(--border-subtle)] bg-[var(--bg-surface)] hover:border-[var(--border-strong)]"
                    }`}
                  >
                    <div className="flex items-start justify-between gap-2">
                      <div className="min-w-0">
                        <div className="truncate text-[13.5px] font-semibold text-[var(--text-primary)]">
                          {sk.name}
                        </div>
                        <p className="mt-1 line-clamp-2 text-[12px] text-[var(--text-muted)]">
                          {sk.summary}
                        </p>
                      </div>
                      <button
                        type="button"
                        onClick={() => onToggleMountSkill(sk.id)}
                        className={`shrink-0 rounded-full px-2.5 py-1 text-[11px] font-semibold transition-colors ${
                          mounted
                            ? "bg-[var(--accent)] text-[var(--accent-ink)]"
                            : "border border-[var(--border-strong)] text-[var(--text-secondary)] hover:border-[var(--accent-border)] hover:text-[var(--text-primary)]"
                        }`}
                      >
                        {mounted ? "已挂载" : "挂载"}
                      </button>
                    </div>
                  </div>
                );
              })}

              <button
                type="button"
                onClick={onOpenSkillHub}
                className="flex w-full items-center justify-center gap-1.5 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-elevated)]/60 py-2.5 text-[12.5px] font-medium text-[var(--text-secondary)] hover:border-[var(--accent-border)] hover:text-[var(--text-primary)]"
              >
                <Layers className="h-3.5 w-3.5 text-[var(--accent)]" />
                浏览与自定义导演配方（当前已挂载 {mountedSkillIds.length} 项）
              </button>
            </div>
          </div>
        </section>
      </div>
    </div>
  );
}
