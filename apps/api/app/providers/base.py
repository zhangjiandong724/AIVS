from __future__ import annotations

import json
import re
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal, TypeVar

from pydantic import BaseModel, Field

from app.schemas.domain import AdapterType

ProviderSlot = Literal["llm", "vision", "image", "video", "tts", "music_sfx"]
ModelTier = Literal["fast", "balanced", "pro", "draft_720p", "standard_1080p", "hero_4k"]

TModel = TypeVar("TModel", bound=BaseModel)

SLOT_LABELS: dict[ProviderSlot, str] = {
    "llm": "大语言编剧与策略大脑 (LLM)",
    "vision": "多模态参考片拆解与质检裁判 (Vision)",
    "image": "关键帧与产品重打光引擎 (Image)",
    "video": "多路由视频生成工厂 (Video)",
    "tts": "旁白与角色配音合成 (TTS)",
    "music_sfx": "画面拟音与配乐生成 (SFX / BGM)",
}


@dataclass(frozen=True)
class UsageCost:
    """每一次模型调用的标准计量与人民币成本回执（供 @billable_call 强制落账）。"""

    adapter_type: AdapterType
    provider: str
    model_name: str
    usage_units: float
    unit_name: str
    amount_cny: float
    prompt_tokens: int = 0
    completion_tokens: int = 0
    latency_ms: int = 0
    is_retry: bool = False
    raw_meta: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class ProviderPingResult:
    ok: bool
    slot: ProviderSlot
    provider: str
    model_name: str
    latency_ms: int
    message: str
    is_mock: bool = False
    details: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class GeneratedMediaArtifact:
    """图片 / 音频 / 视频 Adapter 的统一落盘产物元数据。"""

    local_path: Path
    mime_type: str
    sha256: str
    size_bytes: int
    duration_ms: int | None = None
    width: int | None = None
    height: int | None = None
    fps: float | None = None
    media_id: str | None = None
    provider_meta: dict[str, Any] = field(default_factory=dict)


class VoiceProfile(BaseModel):
    voice_id: str = Field(default="zh_commercial_warm_male", min_length=1, max_length=120)
    speed: float = Field(default=1.0, ge=0.5, le=2.0)
    emotion: str = Field(default="confident", max_length=60)
    language: str = Field(default="zh-CN", max_length=20)
    sample_media_id: str | None = None


class SceneBeatDNA(BaseModel):
    beat_index: int = Field(..., ge=1)
    start_ms: int = Field(..., ge=0)
    end_ms: int = Field(..., gt=0)
    shot_scale: str = Field(..., min_length=1)
    camera_motion: str = Field(..., min_length=1)
    visual_focus: str = Field(..., min_length=1)
    emotion_beat: str = Field(..., min_length=1)


class VideoStructureDNA(BaseModel):
    """入口 01 多模态参考片拆解结构化契约（爆款节奏骨架）。"""

    duration_ms: int = Field(..., ge=1)
    resolution: str = Field(..., min_length=3)
    fps: float = Field(..., gt=0)
    hook_window_ms: int = Field(default=3000, ge=500, le=10000)
    hook_summary: str = Field(..., min_length=1)
    pacing_style: str = Field(..., min_length=1)
    average_shot_ms: int = Field(..., ge=500)
    scene_beats: list[SceneBeatDNA] = Field(default_factory=list)
    visual_keywords: list[str] = Field(default_factory=list)
    audio_notes: str = Field(default="")


def extract_json_payload(raw_text: str) -> str:
    """从模型原始文本中稳健提取 JSON 对象或数组（兼容 Markdown 代码块包裹）。"""
    text = raw_text.strip()
    if not text:
        raise ValueError("模型返回为空白文本")

    fenced = re.search(r"```(?:json)?\s*([\s\S]*?)\s*```", text, flags=re.IGNORECASE)
    if fenced:
        candidate = fenced.group(1).strip()
        if candidate:
            return candidate

    # 直接尝试完整解析
    try:
        json.loads(text)
        return text
    except json.JSONDecodeError:
        pass

    # 扫描首个完整花括号对象
    start = text.find("{")
    end = text.rfind("}")
    if start != -1 and end > start:
        snippet = text[start : end + 1]
        json.loads(snippet)
        return snippet

    raise ValueError(f"无法在模型输出中提取合法 JSON 对象：{text[:180]}")


class BaseProviderAdapter(ABC):
    """六大 ProviderAdapter 公共基类。"""

    slot: ProviderSlot
    provider_name: str
    model_name: str
    is_mock: bool = False

    @abstractmethod
    async def ping(self) -> ProviderPingResult:
        """非计费连通性与鉴权健康检查。"""


class LLMAdapter(BaseProviderAdapter):
    slot: ProviderSlot = "llm"

    @abstractmethod
    def estimate_cost_cny(self, prompt: str, *, max_output_tokens: int = 1200) -> float:
        """发包前估算人民币费用（供并发预算预占守卫使用）。"""

    @abstractmethod
    async def generate_structured(
        self,
        prompt: str,
        response_schema: type[TModel],
        *,
        system_prompt: str | None = None,
        model_tier: ModelTier = "balanced",
        temperature: float = 0.35,
        max_schema_retries: int = 2,
    ) -> tuple[TModel, list[UsageCost]]:
        """生成强 Schema 约束的结构化对象，返回 (已校验对象, 全部尝试/重试的计量账单列表)。"""


class VisionUnderstandAdapter(BaseProviderAdapter):
    slot: ProviderSlot = "vision"

    @abstractmethod
    def estimate_cost_cny(self, duration_ms: int = 30_000) -> float:
        """按视频时长估算视觉理解费用。"""

    @abstractmethod
    async def analyze_video(
        self,
        video_path: Path,
        prompt: str,
        *,
        model_tier: ModelTier = "balanced",
    ) -> tuple[VideoStructureDNA, UsageCost]:
        """解析参考视频或成片质检序列，输出结构化节奏 DNA。"""


class ImageAdapter(BaseProviderAdapter):
    slot: ProviderSlot = "image"

    @abstractmethod
    def estimate_cost_cny(self, count: int = 1) -> float:
        """按张数估算图像生成费用。"""

    @abstractmethod
    async def generate_frame(
        self,
        prompt: str,
        *,
        anchor_images: list[Path] | None = None,
        control_opts: dict[str, Any] | None = None,
        width: int = 1280,
        height: int = 720,
        output_dir: Path | None = None,
    ) -> tuple[GeneratedMediaArtifact, UsageCost]:
        """生成受圣经锚图约束的关键帧静图。"""


class VideoAdapter(BaseProviderAdapter):
    slot: ProviderSlot = "video"

    @abstractmethod
    def estimate_cost_cny(
        self,
        duration_s: float = 3.0,
        tier: Literal["draft_720p", "standard_1080p", "hero_4k"] = "draft_720p",
    ) -> float:
        """按镜头时长与画质档位估算视频生成费用。"""

    @abstractmethod
    async def submit_and_poll(
        self,
        prompt: str,
        *,
        first_frame: Path | None = None,
        last_frame: Path | None = None,
        duration_s: float = 3.0,
        tier: Literal["draft_720p", "standard_1080p", "hero_4k"] = "draft_720p",
        output_dir: Path | None = None,
    ) -> tuple[GeneratedMediaArtifact, UsageCost]:
        """提交 I2V / 首尾帧视频生成任务并轮询落盘。"""


class AudioTTSAdapter(BaseProviderAdapter):
    slot: ProviderSlot = "tts"

    @abstractmethod
    def estimate_cost_cny(self, text: str) -> float:
        """按文案字符数估算语音合成费用。"""

    @abstractmethod
    async def synthesize(
        self,
        text: str,
        *,
        voice_profile: VoiceProfile | dict[str, Any] | None = None,
        output_dir: Path | None = None,
    ) -> tuple[GeneratedMediaArtifact, UsageCost]:
        """合成旁白/对白配音文件并返回落盘元数据与费用。"""


class MusicSFXAdapter(BaseProviderAdapter):
    slot: ProviderSlot = "music_sfx"

    @abstractmethod
    def estimate_cost_cny(self, duration_s: float = 4.0, kind: Literal["sfx", "bgm"] = "sfx") -> float:
        """按秒数估算音效或配乐生成费用。"""

    @abstractmethod
    async def generate_audio(
        self,
        prompt: str,
        *,
        duration_s: float = 4.0,
        kind: Literal["sfx", "bgm"] = "sfx",
        output_dir: Path | None = None,
    ) -> tuple[GeneratedMediaArtifact, UsageCost]:
        """生成画面拟音 SFX 或情绪配乐 BGM 并返回落盘元数据与费用。"""
