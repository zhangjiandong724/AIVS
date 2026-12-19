import type {
  AspectRatio,
  BibleAssetType,
  BlueprintType,
  JobStatus,
  LicenseStatus,
  OrderStatus,
  ProjectStage,
  TargetPlatform,
} from "./types";

export const BLUEPRINT_META: Record<
  BlueprintType,
  { name: string; focus: string; costHint: string; featured?: boolean }
> = {
  product_ad: {
    name: "商业产品广告 / 企业宣传片",
    focus: "产品多角度锚定、OCR 品牌文字零乱码与高保真光影融合",
    costHint: "首发主场 · 算力 ¥40 至 ¥120",
    featured: true,
  },
  talking_head: {
    name: "专家与老板口播精剪",
    focus: "音频去气口自动切剪、语义匹配素材库画面与动态金句卡",
    costHint: "15 分钟快交付 · 单条算力 ¥1 至 ¥8",
  },
  short_drama: {
    name: "连续性短剧工厂",
    focus: "跨集角色、服装、场景与声纹四维圣经锁定防换脸穿帮",
    costHint: "支持 10 至 60 集连载生产",
  },
  viral_ab: {
    name: "热点与投流钩子矩阵",
    focus: "共享中后段主体资产，并发产出 3 套不同 3 秒黄金开场测爆",
    costHint: "1 主体 × 3 钩子 · 投流赛马专用",
  },
};

export const STAGE_SEQUENCE: ProjectStage[] = [
  "INTAKE",
  "BIBLE_LOCKED",
  "SCRIPT_APPROVED",
  "AUDIO_LOCKED",
  "ANIMATIC_REVIEW",
  "SHOT_PRODUCTION",
  "POST_COMPOSE",
  "QC_GATE",
  "CLIENT_DELIVERY",
];

export const STAGE_LABELS: Record<ProjectStage, string> = {
  INTAKE: "立项摄取",
  BIBLE_LOCKED: "圣经锁定",
  SCRIPT_APPROVED: "脚本确认",
  AUDIO_LOCKED: "音轨定长",
  ANIMATIC_REVIEW: "动态预演审片",
  SHOT_PRODUCTION: "多镜视频工厂",
  POST_COMPOSE: "时间轴与包装",
  QC_GATE: "双层质检门禁",
  CLIENT_DELIVERY: "商业母版交付",
  ARCHIVED: "已归档",
};

export const PLATFORM_LABELS: Record<TargetPlatform, string> = {
  douyin: "抖音竖屏",
  xiaohongshu: "小红书",
  wechat_channels: "微信视频号",
  bilibili: "B 站横屏",
  youtube: "YouTube",
};

export const ASPECT_OPTIONS: AspectRatio[] = ["9:16", "16:9", "1:1"];

export const INTAKE_SOURCES = [
  "自有素材与实拍资料",
  "有构思，需深化商业方案",
  "有文案，需升级镜头表达",
  "参考爆款结构拆解",
  "直接下达制片任务单",
];

export const PROJECT_GOALS = ["商业获客", "品牌宣传", "产品销售", "流量传播", "故事表达"];

export const BIBLE_TYPE_LABELS: Record<BibleAssetType, string> = {
  product: "产品主体锚定",
  brand_kit: "企业 VI 与品牌规范",
  character: "人物角色锚定",
  scene: "核心场景空间",
  voice: "专属声纹音色",
  style_lut: "影调与 LUT 规范",
};

export const LICENSE_LABELS: Record<LicenseStatus, string> = {
  owned: "工作室自有版权",
  client_authorized: "客户书面授权",
  commercial_purchased: "正版商业采购",
  cc0: "CC0 公共领域",
  unverified: "未核验（禁商发母版）",
};

export const ORDER_STATUS_LABELS: Record<OrderStatus, string> = {
  pending: "待付定金",
  deposit_paid: "定金已到账",
  in_production: "制片生产中",
  reviewing: "客户审片确认",
  settled: "尾款结清交付",
  cancelled: "已取消",
};

export const JOB_STATUS_LABELS: Record<JobStatus, string> = {
  queued: "排队中",
  running: "执行中",
  succeeded: "已完成",
  failed: "执行失败",
  cancelled: "已取消",
};

export function formatBytes(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  if (bytes < 1024 * 1024 * 1024) return `${(bytes / (1024 * 1024)).toFixed(2)} MB`;
  return `${(bytes / (1024 * 1024 * 1024)).toFixed(2)} GB`;
}

export function formatDurationMs(ms: number | null): string {
  if (!ms || ms <= 0) return "--";
  const totalSec = ms / 1000;
  if (totalSec < 60) return `${totalSec.toFixed(1)} 秒`;
  const m = Math.floor(totalSec / 60);
  const s = (totalSec % 60).toFixed(0).padStart(2, "0");
  return `${m} 分 ${s} 秒`;
}

export function formatCny(amount: number): string {
  return `¥${amount.toLocaleString("zh-CN", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
}
