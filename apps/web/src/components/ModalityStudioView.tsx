"use client";

import { useEffect, useMemo, useState } from "react";
import {
  AlertTriangle,
  AudioLines,
  Box,
  Camera,
  CheckCircle2,
  ChevronDown,
  ChevronUp,
  Clapperboard,
  FolderOpen,
  Image as ImageIcon,
  Lock,
  Maximize2,
  Music2,
  Play,
  ShieldAlert,
  Sparkles,
  Trash2,
  Unlock,
  Video,
  Wand2,
} from "lucide-react";
import { ApiClientError, api } from "@/lib/api";
import { formatCny } from "@/lib/labels";
import type {
  ProjectItem,
  ProviderEstimateResponse,
  ProviderSandboxProbeResponse,
  ProviderSlot,
  ProvidersOverview,
  RoutingStrategy,
  SkillRecipeItem,
} from "@/lib/types";
import type { ModalityTab } from "./StudioHomeView";

interface ModalityStudioViewProps {
  initialTab: ModalityTab;
  initialModel?: string;
  projects: ProjectItem[];
  providersOverview: ProvidersOverview | null;
  skills: SkillRecipeItem[];
  mountedSkillIds: string[];
  onToggleMountSkill: (skillId: string) => void;
  onOpenFileDrawer: () => void;
  onOpenDirector3D: () => void;
  onOpenModelsHub: () => void;
  onOpenSkillHub: () => void;
  onRefreshAll: () => Promise<void>;
  onNotify: (msg: string, tone?: "info" | "ok" | "error") => void;
}

const CAMERA_MOVEMENT_GROUPS: Array<{
  group: string;
  items: Array<{ id: string; label: string; prompt: string }>;
}> = [
  {
    group: "基础 (5)",
    items: [
      { id: "static", label: "固定机位", prompt: "locked tripod static shot" },
      { id: "handheld", label: "轻手持呼吸感", prompt: "subtle documentary handheld micro-motion" },
      { id: "rack_focus", label: "前后景变焦", prompt: "cinematic rack focus from foreground to subject" },
      { id: "slow_mo", label: "120fps 升格慢镜", prompt: "120fps silky slow-motion capture" },
      { id: "macro_hold", label: "微距定格凝视", prompt: "100mm macro close-up steady hold" },
    ],
  },
  {
    group: "推拉 (5)",
    items: [
      { id: "dolly_in", label: "缓慢前推", prompt: "slow steady dolly-in toward product" },
      { id: "dolly_out", label: "缓缓后拉", prompt: "smooth dolly-out reveal wide scene" },
      { id: "crash_zoom", label: "疾速推进", prompt: "energetic fast push-in transition" },
      { id: "dolly_zoom", label: "希区柯克变焦", prompt: "vertigo dolly-zoom dramatic tension" },
      { id: "through_lens", label: "穿梭过前景", prompt: "glide forward through foreground glass bokeh" },
    ],
  },
  {
    group: "摇移升降 (5)",
    items: [
      { id: "pan_right", label: "水平右摇", prompt: "controlled horizontal pan right" },
      { id: "pan_left", label: "水平左摇", prompt: "controlled horizontal pan left" },
      { id: "tilt_up", label: "低角度上摇", prompt: "low-angle slow tilt-up heroic reveal" },
      { id: "truck_slide", label: "滑轨横移", prompt: "precision slider lateral truck shot" },
      { id: "crane_rise", label: "摇臂拉升", prompt: "cinematic crane rise overview" },
    ],
  },
  {
    group: "旋转环绕 (5)",
    items: [
      { id: "orbit_90", label: "90° 弧线环绕", prompt: "smooth 90-degree arc orbit around hero object" },
      { id: "orbit_360", label: "360° 棚拍环绕", prompt: "continuous 360-degree studio turntable orbit" },
      { id: "dutch_roll", label: "微倾斜荷兰角", prompt: "subtle dutch angle cinematic roll" },
      { id: "whip_pan", label: "甩镜转场", prompt: "fast whip-pan motion blur transition" },
      { id: "spiral_up", label: "螺旋攀升", prompt: "ascending spiral orbit reveal" },
    ],
  },
  {
    group: "特殊视角 (5)",
    items: [
      { id: "fpv_dive", label: "FPV 穿越俯冲", prompt: "agile FPV drone glide through space" },
      { id: "top_down", label: "90° 上帝俯拍", prompt: "overhead 90-degree flat-lay top-down shot" },
      { id: "low_hero", label: "贴地仰拍", prompt: "ultra low-angle heroic perspective" },
      { id: "ots", label: "过肩镜头", prompt: "over-the-shoulder narrative framing" },
      { id: "pov", label: "第一视角 POV", prompt: "immersive first-person POV camera" },
    ],
  },
];

const STRATEGY_OPTIONS: Array<{ id: RoutingStrategy; label: string }> = [
  { id: "local_first", label: "本地 4080 零成本优先" },
  { id: "stable", label: "稳定优先" },
  { id: "price", label: "价格优先" },
  { id: "speed", label: "速度优先" },
  { id: "quality", label: "质量优先" },
];

const MODALITY_MODELS: Record<ModalityTab, Array<{ id: string; label: string; slot: ProviderSlot; subMode?: "tts" | "music" | "dialogue" }>> = {
  video: [
    { id: "seedance-2.5", label: "Seedance 2.5（聚合网关）", slot: "video" },
    { id: "kling-4.5-preview", label: "可灵 4.5 预览版", slot: "video" },
    { id: "happy-wan", label: "阿里 Happy Wan (45s)", slot: "video" },
    { id: "minimax-h3", label: "MiniMax H3 (2K)", slot: "video" },
    { id: "wan-2.1-4080-local", label: "Wan 2.1 · 本机 4080 (¥0)", slot: "video" },
    { id: "mock-video-v2", label: "离线仿真视频驱动", slot: "video" },
  ],
  image: [
    { id: "comfyui-flux-fp8", label: "ComfyUI Flux FP8 · 本机 4080 (¥0)", slot: "image" },
    { id: "seedream-5.5", label: "豆包 Seedream 5.5", slot: "image" },
    { id: "gpt-image-1", label: "GT Image 2 / 1", slot: "image" },
    { id: "kling-image-4.0", label: "可灵图片 4.0 (8K)", slot: "image" },
    { id: "mock-image-v2", label: "离线故事板关键帧引擎", slot: "image" },
  ],
  audio: [
    { id: "hailuo-voice-2.8", label: "海螺 语音克隆 2.8（TTS/克隆）", slot: "tts", subMode: "tts" },
    { id: "doubao-tts-3.0", label: "豆包 语音合成 3.0（同步 SRT）", slot: "tts", subMode: "tts" },
    { id: "cosyvoice2-4080-local", label: "CosyVoice2 · 本机 4080 (¥0)", slot: "tts", subMode: "tts" },
    { id: "suno-v6", label: "Suno v6 音乐生成（歌曲/纯音）", slot: "music_sfx", subMode: "music" },
    { id: "elevenlabs-sfx", label: "ElevenLabs 商业拟音 / 多轨配音", slot: "music_sfx", subMode: "dialogue" },
    { id: "mock-tts-v2", label: "离线 24kHz 精准配音引擎", slot: "tts", subMode: "tts" },
  ],
};

export function ModalityStudioView({
  initialTab,
  initialModel,
  projects,
  providersOverview,
  skills,
  mountedSkillIds,
  onToggleMountSkill,
  onOpenFileDrawer,
  onOpenDirector3D,
  onOpenModelsHub,
  onOpenSkillHub,
  onRefreshAll,
  onNotify,
}: ModalityStudioViewProps) {
  const [tab, setTab] = useState<ModalityTab>(initialTab);
  const [dockCollapsed, setDockCollapsed] = useState(false);
  const [fullscreenInput, setFullscreenInput] = useState(false);

  // 关联项目（受 Animatic-First 与 25% 预算熔断硬保护）
  const [projectId, setProjectId] = useState<string>(projects[0]?.id || "");
  useEffect(() => {
    if (!projectId && projects.length > 0) setProjectId(projects[0].id);
  }, [projects, projectId]);

  // 响应外部跳转（如从首页模型手风琴直接带模型进入）
  useEffect(() => {
    setTab(initialTab);
    if (initialModel) {
      setSelectedModel(initialModel);
    } else {
      setSelectedModel(MODALITY_MODELS[initialTab][0].id);
    }
  }, [initialTab, initialModel]);

  const [selectedModel, setSelectedModel] = useState<string>(
    initialModel || MODALITY_MODELS[initialTab][0].id
  );
  const [strategy, setStrategy] = useState<RoutingStrategy>("local_first");

  // 各模态专属模式
  const [videoMode, setVideoMode] = useState<"t2v" | "first_frame" | "first_last" | "ref_pack">("t2v");
  const [imageMode, setImageMode] = useState<"t2i" | "edit" | "multi_blend">("t2i");

  // 参数胶囊状态
  const [aspectRatio, setAspectRatio] = useState("16:9");
  const [resolution, setResolution] = useState("1080p");
  const [durationS, setDurationS] = useState(5);
  const [quantity, setQuantity] = useState(1);

  // 音频动态表单专属字段
  const [voiceSpeed, setVoiceSpeed] = useState("1.0x");
  const [voiceEmotion, setVoiceEmotion] = useState("沉稳商业");
  const [songTitle, setSongTitle] = useState("极光之境 · 品牌氛围主题曲");
  const [excludeStyle, setExcludeStyle] = useState("重金属, 嘈杂电音");

  // 25 运镜预设（最多选 3 个，按点击顺序拼入提示词）
  const [cameraPickerOpen, setCameraPickerOpen] = useState(false);
  const [cameraGroupIdx, setCameraGroupIdx] = useState(0);
  const [selectedCameras, setSelectedCameras] = useState<string[]>(["dolly_in"]);

  // 提示词与沙盒执行结果
  const [promptText, setPromptText] = useState(
    "暗调商业摄影棚内，极光旗舰咖啡机 AURORA X1 拉丝金属机身被 45° 暖金轮廓光照亮，浓缩咖啡油脂缓慢滴落，电影浅景深质感。"
  );
  const [estimate, setEstimate] = useState<ProviderEstimateResponse | null>(null);
  const [running, setRunning] = useState(false);
  const [probeResult, setProbeResult] = useState<ProviderSandboxProbeResponse | null>(null);
  const [probeError, setProbeError] = useState<{ code: string; status: number; message: string } | null>(null);

  const activeModelMeta = useMemo(
    () => MODALITY_MODELS[tab].find((m) => m.id === selectedModel) || MODALITY_MODELS[tab][0],
    [tab, selectedModel]
  );
  const activeAudioSubMode = activeModelMeta.subMode || "tts";
  const activeSlot: ProviderSlot = activeModelMeta.slot;
  const activeProject = projects.find((p) => p.id === projectId) || null;
  const mountedSkills = skills.filter((s) => mountedSkillIds.includes(s.id));

  // 实时请求后端报价引擎（零假数字）
  useEffect(() => {
    let alive = true;
    api
      .estimateProviderCost({
        slot: activeSlot,
        model_name: selectedModel,
        routing_strategy: strategy,
        quantity,
        duration_s: tab === "audio" && activeAudioSubMode === "music" ? 30 : durationS,
        resolution,
        text_chars: Math.max(40, promptText.length),
      })
      .then((res) => {
        if (alive) setEstimate(res);
      })
      .catch(() => {});
    return () => {
      alive = false;
    };
  }, [activeSlot, selectedModel, strategy, quantity, durationS, resolution, promptText.length, tab, activeAudioSubMode]);

  const allCameraItems = useMemo(() => CAMERA_MOVEMENT_GROUPS.flatMap((g) => g.items), []);

  const toggleCamera = (camId: string) => {
    setSelectedCameras((prev) => {
      if (prev.includes(camId)) return prev.filter((id) => id !== camId);
      if (prev.length >= 3) {
        onNotify("每个原子镜头最多叠加 3 项运镜预设，保证物理运动稳定不崩坏", "info");
        return prev;
      }
      return [...prev, camId];
    });
  };

  const injectContextIntoPrompt = () => {
    const camPrompts = selectedCameras
      .map((id) => allCameraItems.find((c) => c.id === id)?.prompt)
      .filter(Boolean);
    const skillHints = mountedSkills.map((s) => `@Skill[${s.name}]`);
    const parts = [
      activeProject ? `@项目[${activeProject.title}]` : "",
      ...skillHints,
      camPrompts.length > 0 && tab === "video" ? `Camera: ${camPrompts.join(", ")}` : "",
    ].filter(Boolean);
    if (parts.length === 0) {
      onNotify("当前未挂载 Skill 或项目上下文，请先勾选 Skill 或选定项目", "info");
      return;
    }
    setPromptText((prev) => `${parts.join(" · ")}\n${prev}`);
    onNotify("已自动注入项目锚点、运镜方言与已挂载 Skill", "ok");
  };

  const handleRunSandboxProbe = async () => {
    if (!projectId) {
      onNotify("请先在顶栏关联一个制片项目（所有生成必须记入项目成本账本）", "error");
      return;
    }
    setRunning(true);
    setProbeError(null);
    setProbeResult(null);
    try {
      const enrichedPrompt = `${promptText}${
        tab === "video" && selectedCameras.length > 0
          ? ` | Camera: ${selectedCameras.join(",")}`
          : ""
      }`.slice(0, 580);
      const res = await api.runProviderSandboxProbe({
        project_id: projectId,
        slot: activeSlot,
        prompt: enrichedPrompt || "商业视频沙盒探测",
        stage: activeSlot === "video" ? "SHOT_PRODUCTION" : "SCRIPT_APPROVED",
      });
      setProbeResult(res);
      await onRefreshAll();
      onNotify(`受保护沙盒执行成功，已自动落账至 ${activeProject?.title || "当前项目"}`, "ok");
    } catch (err) {
      if (err instanceof ApiClientError) {
        setProbeError({ code: err.code, status: err.status, message: err.message });
        onNotify(`门禁拦截 HTTP ${err.status} [${err.code}]`, "error");
      } else {
        setProbeError({
          code: "UNKNOWN",
          status: 500,
          message: err instanceof Error ? err.message : "调用失败",
        });
      }
    } finally {
      setRunning(false);
    }
  };

  const liveSlotInfo = providersOverview?.slots.find((s) => s.slot === activeSlot);

  return (
    <div className="relative flex min-h-[calc(100vh-80px)] flex-col justify-between bg-[#07080a]">
      {/* 顶部轻薄工坊子栏 */}
      <div className="flex flex-wrap items-center justify-between gap-3 border-b border-[var(--border-subtle)] bg-[#0b0c0f]/90 px-5 py-2.5 backdrop-blur-md">
        <div className="flex flex-wrap items-center gap-2">
          <div className="inline-flex rounded-full border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-0.5">
            {(
              [
                { id: "video", label: "视频工坊", icon: Video },
                { id: "image", label: "图像工坊", icon: ImageIcon },
                { id: "audio", label: "音频工坊", icon: AudioLines },
              ] as const
            ).map((item) => {
              const Icon = item.icon;
              const active = tab === item.id;
              return (
                <button
                  key={item.id}
                  type="button"
                  onClick={() => {
                    setTab(item.id);
                    setSelectedModel(MODALITY_MODELS[item.id][0].id);
                    setProbeError(null);
                    setProbeResult(null);
                  }}
                  className={`inline-flex items-center gap-1.5 rounded-full px-3.5 py-1 text-[12.5px] font-medium transition-colors ${
                    active
                      ? "bg-[var(--accent)] text-[var(--accent-ink)]"
                      : "text-[var(--text-muted)] hover:text-[var(--text-primary)]"
                  }`}
                >
                  <Icon className="h-3.5 w-3.5" />
                  {item.label}
                </button>
              );
            })}
          </div>

          <button
            type="button"
            onClick={onOpenDirector3D}
            className="inline-flex items-center gap-1.5 rounded-full border border-[var(--accent-border)] bg-[var(--accent-surface)] px-3 py-1 text-[12px] font-medium text-[var(--accent-bright)] hover:bg-[var(--accent)] hover:text-[var(--accent-ink)]"
          >
            <Box className="h-3.5 w-3.5" />
            3D 白模锁镜
          </button>
        </div>

        <div className="flex flex-wrap items-center gap-2.5">
          <label className="flex items-center gap-1.5 text-[12px] text-[var(--text-muted)]">
            <span>归属项目</span>
            <select
              value={projectId}
              onChange={(e) => setProjectId(e.target.value)}
              className="h-7 rounded-lg px-2 text-[12px]"
            >
              {projects.map((p) => (
                <option key={p.id} value={p.id}>
                  {p.title}
                </option>
              ))}
            </select>
          </label>

          {activeProject && (
            <span
              className={`inline-flex items-center gap-1 rounded-full px-2.5 py-0.5 text-[11.5px] font-medium ${
                activeProject.animatic_locked
                  ? "bg-[var(--ok-surface)] text-[var(--ok)]"
                  : "bg-[var(--warn-surface)] text-[var(--warn)]"
              }`}
            >
              {activeProject.animatic_locked ? (
                <Unlock className="h-3 w-3" />
              ) : (
                <Lock className="h-3 w-3" />
              )}
              {activeProject.animatic_locked ? "Animatic 已锁稿" : "Animatic 未锁稿（视频硬阻断）"}
            </span>
          )}

          <button
            type="button"
            onClick={onOpenModelsHub}
            className="rounded-full border border-[var(--border-strong)] bg-[var(--bg-surface)] px-3 py-1 font-mono text-[11.5px] text-[var(--text-secondary)] hover:border-[var(--accent-border)] hover:text-[var(--text-primary)]"
          >
            路由：{liveSlotInfo?.model_name || selectedModel}
          </button>
        </div>
      </div>

      {/* 中央纯黑沉浸画布（展示活跃模型声波/徽标 或 真实沙盒与门禁结果） */}
      <div className="mx-auto flex w-full max-w-[960px] flex-1 flex-col items-center justify-center px-5 py-8">
        {probeError ? (
          <div className="w-full max-w-[680px] rounded-2xl border border-[rgba(248,113,113,0.45)] bg-[#201114] p-6 shadow-2xl">
            <div className="flex items-start gap-3">
              <ShieldAlert className="mt-0.5 h-6 w-6 shrink-0 text-[var(--danger)]" />
              <div className="space-y-2">
                <div className="flex flex-wrap items-center gap-2">
                  <span className="font-mono text-[13px] font-bold text-[var(--danger)]">
                    HTTP {probeError.status} · [{probeError.code}]
                  </span>
                  <span className="rounded bg-[var(--danger-surface)] px-2 py-0.5 text-[11px] text-[#fecaca]">
                    AIVS 工业防烧钱硬门禁已触发
                  </span>
                </div>
                <p className="text-[14px] leading-relaxed text-[#fee2e2]">{probeError.message}</p>
                <p className="text-[12.5px] text-[var(--text-secondary)]">
                  这是 AIVS 2.0 区别于普通 C 端抽卡平台的核心护城河：未完成「3D 白模预演 / 动态故事板锁稿」或触达 25% 预算熔断红线前，后端在并发预占前即物理阻断付费视频调用，零冤枉扣费。
                </p>
              </div>
            </div>
          </div>
        ) : probeResult ? (
          <div className="w-full max-w-[740px] space-y-4 rounded-2xl border border-[var(--ok)]/35 bg-[#0f1715] p-6 shadow-2xl">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="flex items-center gap-2 text-[var(--ok)]">
                <CheckCircle2 className="h-5 w-5" />
                <span className="text-[15px] font-semibold">
                  @billable_call 沙盒实跑通过 · 已自动写入 cost_ledger
                </span>
              </div>
              <span className="tabular font-mono text-[12.5px] text-[var(--text-secondary)]">
                剩余预算 {formatCny(probeResult.budget.remaining_cny)} / 红线{" "}
                {formatCny(probeResult.budget.budget_cap_cny)}
              </span>
            </div>
            <pre className="max-h-[220px] overflow-auto rounded-xl border border-white/10 bg-[#090b0e] p-4 font-mono text-[12px] text-[var(--text-secondary)]">
              {JSON.stringify(probeResult.output, null, 2)}
            </pre>
            <div className="flex flex-wrap items-center justify-between gap-2 text-[12px] text-[var(--text-muted)]">
              <span>
                本次入账 {probeResult.ledger_entries.length} 条流水 · 合计{" "}
                {formatCny(
                  probeResult.ledger_entries.reduce((s, r) => s + r.amount_cny, 0)
                )}
              </span>
              <button
                type="button"
                onClick={() => setProbeResult(null)}
                className="text-[var(--accent)] hover:underline"
              >
                返回空画布
              </button>
            </div>
          </div>
        ) : (
          <div className="flex flex-col items-center text-center">
            <div className="grid h-16 w-16 place-items-center rounded-2xl border border-[var(--accent-border)] bg-[var(--accent-surface)] shadow-[0_0_48px_rgba(242,201,76,0.16)]">
              {tab === "audio" ? (
                <div className="flex h-7 items-center gap-1">
                  {[0, 1, 2, 3, 4].map((n) => (
                    <span
                      key={n}
                      className="wave-bar h-6 w-1 rounded-full bg-[var(--accent)]"
                      style={{ animationDelay: `${n * 0.14}s` }}
                    />
                  ))}
                </div>
              ) : tab === "image" ? (
                <ImageIcon className="h-7 w-7 text-[var(--accent)]" />
              ) : (
                <Clapperboard className="h-7 w-7 text-[var(--accent)]" />
              )}
            </div>

            <div className="mt-4 text-[11.5px] font-medium uppercase tracking-[0.2em] text-[var(--accent)]">
              {tab === "video"
                ? "VIDEO STUDIO · ANIMATIC-FIRST GUARDED"
                : tab === "image"
                  ? "IMAGE STUDIO · ASSET-FIRST ANCHOR"
                  : activeAudioSubMode === "music"
                    ? "MUSIC STUDIO · ORIGINAL BGM"
                    : "VOICE STUDIO · AUDIO-LOCKED"}
            </div>

            <h1 className="mt-1.5 text-[28px] font-bold tracking-[-0.02em] text-[var(--text-primary)]">
              {activeModelMeta.label}
            </h1>

            <p className="mt-2 max-w-[540px] rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)]/70 px-4 py-3 text-[13px] leading-relaxed text-[var(--text-secondary)]">
              {estimate?.strategy_note ||
                "支持本地 RTX 4080 零成本算力与多模型聚合网关混合调度；每次调用均经 @billable_call 实时预占与 25% 利润红线守卫。"}
            </p>

            {mountedSkills.length > 0 && (
              <div className="mt-4 flex flex-wrap justify-center gap-1.5">
                {mountedSkills.map((sk) => (
                  <span
                    key={sk.id}
                    className="inline-flex items-center gap-1 rounded-full border border-[var(--accent-border)] bg-[var(--accent-surface)] px-2.5 py-0.5 text-[11.5px] text-[var(--accent-bright)]"
                  >
                    <Sparkles className="h-3 w-3" />
                    已挂载 Skill：{sk.name}
                  </span>
                ))}
              </div>
            )}
          </div>
        )}
      </div>

      {/* ================================================================
          底部居中悬浮可折叠胶囊操控坞（左右贴边垂直工具条 + 动态变形表单）
         ================================================================ */}
      <div className="sticky bottom-8 z-20 mx-auto w-full max-w-[980px] px-4 pb-4">
        {/* 25 种专业影视运镜预设弹出层 */}
        {cameraPickerOpen && tab === "video" && (
          <div className="floating-dock mb-2.5 rounded-2xl p-4">
            <div className="flex flex-wrap items-center justify-between gap-2 border-b border-white/10 pb-2.5">
              <div className="flex items-center gap-2">
                <Camera className="h-4 w-4 text-[var(--accent)]" />
                <span className="text-[13.5px] font-semibold text-[var(--text-primary)]">
                  影视运镜预设（25 种 · 已选 {selectedCameras.length} / 3）
                </span>
              </div>
              <div className="flex flex-wrap gap-1">
                {CAMERA_MOVEMENT_GROUPS.map((g, idx) => (
                  <button
                    key={g.group}
                    type="button"
                    onClick={() => setCameraGroupIdx(idx)}
                    className={`rounded-full px-2.5 py-0.5 text-[11.5px] transition-colors ${
                      cameraGroupIdx === idx
                        ? "bg-[var(--accent)] font-semibold text-[var(--accent-ink)]"
                        : "bg-white/[0.05] text-[var(--text-muted)] hover:text-[var(--text-primary)]"
                    }`}
                  >
                    {g.group}
                  </button>
                ))}
              </div>
            </div>
            <div className="mt-3 grid grid-cols-2 gap-2 sm:grid-cols-5">
              {CAMERA_MOVEMENT_GROUPS[cameraGroupIdx].items.map((cam) => {
                const pickedIdx = selectedCameras.indexOf(cam.id);
                const picked = pickedIdx >= 0;
                return (
                  <button
                    key={cam.id}
                    type="button"
                    onClick={() => toggleCamera(cam.id)}
                    className={`rounded-xl border px-3 py-2 text-left transition-colors ${
                      picked
                        ? "border-[var(--accent)] bg-[var(--accent-surface)] text-[var(--accent-bright)]"
                        : "border-white/10 bg-black/30 text-[var(--text-secondary)] hover:border-white/25"
                    }`}
                  >
                    <div className="flex items-center justify-between text-[12.5px] font-medium">
                      <span>{cam.label}</span>
                      {picked && (
                        <span className="grid h-4 w-4 place-items-center rounded-full bg-[var(--accent)] text-[10px] font-bold text-[var(--accent-ink)]">
                          {pickedIdx + 1}
                        </span>
                      )}
                    </div>
                    <div className="mt-0.5 truncate font-mono text-[10px] text-[var(--text-muted)]">
                      {cam.prompt}
                    </div>
                  </button>
                );
              })}
            </div>
          </div>
        )}

        <div className="relative flex items-end gap-2">
          {/* 左侧贴边垂直 3 枚极简工具条 */}
          {!dockCollapsed && (
            <div className="floating-dock hidden flex-col gap-1 rounded-2xl p-1.5 sm:flex">
              <button
                type="button"
                title="打开本地素材库"
                onClick={onOpenFileDrawer}
                className="grid h-8 w-8 place-items-center rounded-xl text-[var(--text-muted)] transition-colors hover:bg-white/[0.07] hover:text-[var(--accent-bright)]"
              >
                <FolderOpen className="h-4 w-4" />
              </button>
              {tab === "video" && (
                <button
                  type="button"
                  title="打开 3D 导演台白模锁镜"
                  onClick={onOpenDirector3D}
                  className="grid h-8 w-8 place-items-center rounded-xl text-[var(--text-muted)] transition-colors hover:bg-white/[0.07] hover:text-[var(--accent-bright)]"
                >
                  <Box className="h-4 w-4" />
                </button>
              )}
              <button
                type="button"
                title="管理与挂载商业 Skill 配方"
                onClick={onOpenSkillHub}
                className="relative grid h-8 w-8 place-items-center rounded-xl text-[var(--text-muted)] transition-colors hover:bg-white/[0.07] hover:text-[var(--accent-bright)]"
              >
                <Sparkles className="h-4 w-4" />
                {mountedSkills.length > 0 && (
                  <span className="absolute right-1 top-1 h-1.5 w-1.5 rounded-full bg-[var(--accent)]" />
                )}
              </button>
            </div>
          )}

          {/* 主悬浮胶囊 */}
          <div className="floating-dock relative flex-1 rounded-2xl p-3.5">
            {/* 折叠按钮 */}
            <button
              type="button"
              aria-label={dockCollapsed ? "展开悬浮操控坞" : "收起悬浮操控坞"}
              onClick={() => setDockCollapsed((v) => !v)}
              className="absolute -top-3.5 right-4 grid h-7 w-7 place-items-center rounded-full border border-white/15 bg-[#15171d] text-[var(--text-secondary)] hover:border-[var(--accent-border)] hover:text-[var(--accent-bright)]"
            >
              {dockCollapsed ? <ChevronUp className="h-4 w-4" /> : <ChevronDown className="h-4 w-4" />}
            </button>

            {/* 顶行：子模式 Tab + 后端实时报价 */}
            <div className="flex flex-wrap items-center justify-between gap-2 pb-2.5">
              <div className="flex flex-wrap items-center gap-1.5">
                {tab === "video" &&
                  (
                    [
                      { id: "t2v", label: "文生视频" },
                      { id: "first_frame", label: "首帧" },
                      { id: "first_last", label: "首尾帧" },
                      { id: "ref_pack", label: "多参考图/白模" },
                    ] as const
                  ).map((m) => (
                    <button
                      key={m.id}
                      type="button"
                      onClick={() => setVideoMode(m.id)}
                      className={`rounded-lg px-2.5 py-1 text-[12px] font-medium transition-colors ${
                        videoMode === m.id
                          ? "bg-white/12 text-[var(--text-primary)]"
                          : "text-[var(--text-muted)] hover:text-[var(--text-secondary)]"
                      }`}
                    >
                      {m.label}
                    </button>
                  ))}

                {tab === "image" &&
                  (
                    [
                      { id: "t2i", label: "文生图" },
                      { id: "edit", label: "图编辑" },
                      { id: "multi_blend", label: "多图融合 (0/16)" },
                    ] as const
                  ).map((m) => (
                    <button
                      key={m.id}
                      type="button"
                      onClick={() => setImageMode(m.id)}
                      className={`rounded-lg px-2.5 py-1 text-[12px] font-medium transition-colors ${
                        imageMode === m.id
                          ? "bg-white/12 text-[var(--text-primary)]"
                          : "text-[var(--text-muted)] hover:text-[var(--text-secondary)]"
                      }`}
                    >
                      {m.label}
                    </button>
                  ))}

                {tab === "audio" && (
                  <span className="inline-flex items-center gap-1.5 rounded-lg bg-white/10 px-2.5 py-1 text-[12px] font-medium text-[var(--accent-bright)]">
                    {activeAudioSubMode === "music" ? (
                      <>
                        <Music2 className="h-3.5 w-3.5" />
                        动态表单：原创歌曲与歌词模式
                      </>
                    ) : activeAudioSubMode === "dialogue" ? (
                      <>
                        <AudioLines className="h-3.5 w-3.5" />
                        动态表单：商业拟音 / 视频对白配音
                      </>
                    ) : (
                      <>
                        <AudioLines className="h-3.5 w-3.5" />
                        动态表单：品牌声纹 TTS 配音模式
                      </>
                    )}
                  </span>
                )}
              </div>

              {/* 后端真实实时报价胶囊 */}
              <div className="tabular flex items-center gap-2 text-[12px]">
                {estimate?.is_local_free ? (
                  <span className="rounded-full bg-[var(--ok-surface)] px-2.5 py-0.5 font-mono font-semibold text-[var(--ok)]">
                    本机 4080 · 预计 ¥0.00
                  </span>
                ) : (
                  <span className="rounded-full border border-[var(--accent-border)] bg-[var(--accent-surface)] px-2.5 py-0.5 font-mono text-[var(--accent-bright)]">
                    预计 {formatCny(estimate?.estimated_cny ?? 0)} · 最高{" "}
                    {formatCny(estimate?.max_cny ?? 0)}
                  </span>
                )}
                {estimate && (
                  <span className="hidden text-[11px] text-[var(--text-muted)] md:inline">
                    {estimate.unit_breakdown}
                  </span>
                )}
              </div>
            </div>

            {!dockCollapsed && (
              <>
                {/* 动态表单输入区 */}
                {tab === "audio" && activeAudioSubMode === "music" ? (
                  <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
                    <input
                      value={songTitle}
                      onChange={(e) => setSongTitle(e.target.value)}
                      placeholder="歌曲标题 / 品牌主题曲名称"
                      className="px-3 py-2 text-[13px]"
                    />
                    <input
                      value={excludeStyle}
                      onChange={(e) => setExcludeStyle(e.target.value)}
                      placeholder="排除风格（如：嘈杂电音、重鼓点）"
                      className="px-3 py-2 text-[13px]"
                    />
                    <textarea
                      rows={fullscreenInput ? 6 : 2}
                      value={promptText}
                      onChange={(e) => setPromptText(e.target.value)}
                      placeholder="输入曲风编排、情绪弧线或分段歌词 [Verse] / [Chorus]..."
                      className="sm:col-span-2 resize-none bg-transparent px-2 py-1.5 text-[13.5px] border-white/10"
                    />
                  </div>
                ) : (
                  <textarea
                    rows={fullscreenInput ? 6 : 2}
                    value={promptText}
                    onChange={(e) => setPromptText(e.target.value)}
                    placeholder={
                      tab === "audio"
                        ? "输入要朗读的商业口播文案，将按词级时间戳锁死后续原子分镜..."
                        : "描述你要生成的画面主体、光影物理与动作节拍（可点右侧 @ 自动注入已挂载 Skill）..."
                    }
                    className="w-full resize-none border-none bg-transparent px-1 py-1 text-[13.5px] leading-relaxed focus:border-none"
                  />
                )}

                {/* 已选运镜标签回显 */}
                {tab === "video" && selectedCameras.length > 0 && (
                  <div className="mt-1.5 flex flex-wrap items-center gap-1.5">
                    {selectedCameras.map((cid, i) => {
                      const c = allCameraItems.find((x) => x.id === cid);
                      return (
                        <button
                          key={cid}
                          type="button"
                          onClick={() => toggleCamera(cid)}
                          className="inline-flex items-center gap-1 rounded-md border border-[var(--accent-border)] bg-[var(--accent-surface)] px-2 py-0.5 text-[11px] text-[var(--accent-bright)]"
                        >
                          <span>
                            {i + 1}. {c?.label}
                          </span>
                          <span className="opacity-70">×</span>
                        </button>
                      );
                    })}
                  </div>
                )}

                {/* 底部横向可滚动参数胶囊栏 + 提交主 CTA */}
                <div className="mt-3 flex flex-wrap items-center justify-between gap-2 border-t border-white/10 pt-2.5">
                  <div className="flex flex-wrap items-center gap-1.5">
                    {/* 模型选择 */}
                    <select
                      aria-label="选择工坊模型"
                      value={selectedModel}
                      onChange={(e) => setSelectedModel(e.target.value)}
                      className="h-8 rounded-full bg-[#13151c] px-3 text-[12px]"
                    >
                      {MODALITY_MODELS[tab].map((m) => (
                        <option key={m.id} value={m.id}>
                          {m.label}
                        </option>
                      ))}
                    </select>

                    {/* 多渠道策略 */}
                    <select
                      aria-label="渠道路由策略"
                      value={strategy}
                      onChange={(e) => setStrategy(e.target.value as RoutingStrategy)}
                      className="h-8 rounded-full bg-[#13151c] px-3 text-[12px]"
                    >
                      {STRATEGY_OPTIONS.map((st) => (
                        <option key={st.id} value={st.id}>
                          {st.label}
                        </option>
                      ))}
                    </select>

                    {tab !== "audio" && (
                      <>
                        <select
                          aria-label="画幅比例"
                          value={aspectRatio}
                          onChange={(e) => setAspectRatio(e.target.value)}
                          className="h-8 rounded-full bg-[#13151c] px-2.5 text-[12px]"
                        >
                          {["16:9", "9:16", "1:1", "4:3", "21:9"].map((r) => (
                            <option key={r} value={r}>
                              {r}
                            </option>
                          ))}
                        </select>
                        <select
                          aria-label="输出分辨率"
                          value={resolution}
                          onChange={(e) => setResolution(e.target.value)}
                          className="h-8 rounded-full bg-[#13151c] px-2.5 text-[12px]"
                        >
                          {tab === "video"
                            ? ["480p 样片", "720p", "1080p", "4K"].map((r) => (
                                <option key={r} value={r}>
                                  {r}
                                </option>
                              ))
                            : ["1K", "2K", "4K"].map((r) => (
                                <option key={r} value={r}>
                                  {r}
                                </option>
                              ))}
                        </select>
                      </>
                    )}

                    {tab === "video" && (
                      <>
                        <select
                          aria-label="镜头时长"
                          value={durationS}
                          onChange={(e) => setDurationS(Number(e.target.value))}
                          className="h-8 rounded-full bg-[#13151c] px-2.5 text-[12px]"
                        >
                          {[2, 3, 5, 8, 10, 15, 30].map((s) => (
                            <option key={s} value={s}>
                              {s}s
                            </option>
                          ))}
                        </select>
                        <button
                          type="button"
                          onClick={() => setCameraPickerOpen((v) => !v)}
                          className={`inline-flex h-8 items-center gap-1 rounded-full border px-3 text-[12px] font-medium transition-colors ${
                            cameraPickerOpen || selectedCameras.length > 0
                              ? "border-[var(--accent-border)] bg-[var(--accent-surface)] text-[var(--accent-bright)]"
                              : "border-[var(--border-strong)] bg-[#13151c] text-[var(--text-secondary)]"
                          }`}
                        >
                          <Camera className="h-3.5 w-3.5" />
                          运镜 ({selectedCameras.length}/3)
                        </button>
                      </>
                    )}

                    {tab === "audio" && activeAudioSubMode === "tts" && (
                      <>
                        <select
                          aria-label="语速"
                          value={voiceSpeed}
                          onChange={(e) => setVoiceSpeed(e.target.value)}
                          className="h-8 rounded-full bg-[#13151c] px-2.5 text-[12px]"
                        >
                          {["0.85x", "1.0x", "1.15x", "1.3x"].map((sp) => (
                            <option key={sp} value={sp}>
                              语速 {sp}
                            </option>
                          ))}
                        </select>
                        <select
                          aria-label="配音情绪"
                          value={voiceEmotion}
                          onChange={(e) => setVoiceEmotion(e.target.value)}
                          className="h-8 rounded-full bg-[#13151c] px-2.5 text-[12px]"
                        >
                          {["沉稳商业", "热情种草", "松弛叙事", "悬疑张力"].map((em) => (
                            <option key={em} value={em}>
                              {em}
                            </option>
                          ))}
                        </select>
                      </>
                    )}

                    <select
                      aria-label="批量数"
                      value={quantity}
                      onChange={(e) => setQuantity(Number(e.target.value))}
                      className="h-8 rounded-full bg-[#13151c] px-2.5 text-[12px]"
                    >
                      {[1, 2, 4, 8].map((q) => (
                        <option key={q} value={q}>
                          {q}x
                        </option>
                      ))}
                    </select>
                  </div>

                  <button
                    type="button"
                    disabled={running}
                    onClick={() => void handleRunSandboxProbe()}
                    className="inline-flex h-9 items-center gap-1.5 rounded-full bg-[var(--accent)] px-5 text-[13px] font-semibold text-[var(--accent-ink)] shadow-[0_6px_24px_rgba(242,201,76,0.28)] transition-colors hover:bg-[var(--accent-bright)]"
                  >
                    {tab === "video" && !activeProject?.animatic_locked ? (
                      <AlertTriangle className="h-3.5 w-3.5" />
                    ) : (
                      <Play className="h-3.5 w-3.5 fill-current" />
                    )}
                    {running
                      ? "执行中..."
                      : tab === "video"
                        ? "生成视频（受门禁）"
                        : tab === "image"
                          ? "生成关键帧"
                          : "合成音频"}
                  </button>
                </div>
              </>
            )}
          </div>

          {/* 右侧贴边垂直 3 枚极简工具条 */}
          {!dockCollapsed && (
            <div className="floating-dock hidden flex-col gap-1 rounded-2xl p-1.5 sm:flex">
              <button
                type="button"
                title="自动 @ 注入项目锚点、运镜与已挂载 Skill"
                onClick={injectContextIntoPrompt}
                className="grid h-8 w-8 place-items-center rounded-xl text-[var(--text-muted)] transition-colors hover:bg-white/[0.07] hover:text-[var(--accent-bright)]"
              >
                <Wand2 className="h-4 w-4" />
              </button>
              <button
                type="button"
                title="展开/收起多行编辑"
                onClick={() => setFullscreenInput((v) => !v)}
                className="grid h-8 w-8 place-items-center rounded-xl text-[var(--text-muted)] transition-colors hover:bg-white/[0.07] hover:text-[var(--text-primary)]"
              >
                <Maximize2 className="h-4 w-4" />
              </button>
              <button
                type="button"
                title="一键清空提示词"
                onClick={() => setPromptText("")}
                className="grid h-8 w-8 place-items-center rounded-xl text-[var(--text-muted)] transition-colors hover:bg-white/[0.07] hover:text-[var(--danger)]"
              >
                <Trash2 className="h-4 w-4" />
              </button>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
