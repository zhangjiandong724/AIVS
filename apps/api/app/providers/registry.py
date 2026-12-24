from __future__ import annotations

import json
import os
import threading
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from app.core.config import Settings, get_settings
from app.core.errors import ProviderConfigError
from app.providers.base import (
    AudioTTSAdapter,
    BaseProviderAdapter,
    ImageAdapter,
    LLMAdapter,
    MusicSFXAdapter,
    ProviderSlot,
    SLOT_LABELS,
    VideoAdapter,
    VisionUnderstandAdapter,
)
from app.providers.cloud_adapters import (
    AnthropicLLMAdapter,
    ComfyUILocalImageAdapter,
    EdgeNeuralTTSAdapter,
    GeminiLLMAdapter,
    GeminiNativeImageAdapter,
    GeminiVisionAdapter,
    HttpMusicSFXAdapter,
    HttpVideoRouterAdapter,
    OpenAICompatImageAdapter,
    OpenAICompatLLMAdapter,
    OpenAICompatTTSAdapter,
    OpenAICompatVisionAdapter,
)
from app.providers.mock_adapters import (
    MockAudioTTSAdapter,
    MockImageAdapter,
    MockLLMAdapter,
    MockMusicSFXAdapter,
    MockVideoAdapter,
    MockVisionAdapter,
)
from app.providers.pricing import get_price_rule


ALL_SLOTS: tuple[ProviderSlot, ...] = ("llm", "vision", "image", "video", "tts", "music_sfx")

ROUTING_STRATEGY_LABELS: dict[str, str] = {
    "local_first": "本地 4080 零成本优先",
    "stable": "稳定优先",
    "price": "价格优先",
    "speed": "速度优先",
    "quality": "质量优先",
}
VALID_ROUTING_STRATEGIES: tuple[str, ...] = tuple(ROUTING_STRATEGY_LABELS.keys())


def mask_secret(secret: str | None) -> str | None:
    if not secret:
        return None
    s = secret.strip()
    if not s:
        return None
    if len(s) <= 8:
        return "••••" + s[-2:]
    return f"{s[:3]}••••{s[-4:]}"


@dataclass
class SlotConfig:
    slot: ProviderSlot
    provider: str
    model_name: str
    base_url: str = ""
    api_key: str = ""
    enabled: bool = True
    notes: str = ""
    routing_strategy: str = "local_first"


# 常用商业制片预设（供前端一键填入 Base URL 与默认模型，全面支持聚合中转网关 + 本地 4080）
PROVIDER_PRESETS: dict[ProviderSlot, list[dict[str, str]]] = {
    "llm": [
        {"provider": "mock_offline", "label": "离线确定性引擎（零 Key 联调）", "base_url": "", "model_name": "mock-llm-v2"},
        {"provider": "aggregator_gateway", "label": "多模型聚合网关（Token6688 / OpenRouter / 兼容中转）", "base_url": "https://agentai.token6688.com/v1", "model_name": "deepseek-chat"},
        {"provider": "deepseek", "label": "DeepSeek 官方 API", "base_url": "https://api.deepseek.com/v1", "model_name": "deepseek-chat"},
        {"provider": "gemini", "label": "Google Gemini 原生 REST", "base_url": "https://generativelanguage.googleapis.com/v1beta", "model_name": "gemini-2.5-flash"},
        {"provider": "qwen", "label": "阿里云通义千问 DashScope", "base_url": "https://dashscope.aliyuncs.com/compatible-mode/v1", "model_name": "qwen-max"},
        {"provider": "volcengine_ark", "label": "火山方舟 豆包 Pro", "base_url": "https://ark.cn-beijing.volces.com/api/v3", "model_name": "doubao-1-5-pro-32k"},
        {"provider": "openai_compat", "label": "OpenAI / 通用中转 / Ollama", "base_url": "https://api.openai.com/v1", "model_name": "gpt-4o-mini"},
        {"provider": "anthropic", "label": "Anthropic Claude 原生", "base_url": "https://api.anthropic.com/v1", "model_name": "claude-sonnet-4-20250514"},
    ],
    "vision": [
        {"provider": "mock_offline", "label": "离线 FFprobe 节奏拆解引擎", "base_url": "", "model_name": "mock-vision-v2"},
        {"provider": "aggregator_gateway", "label": "多模型聚合网关（全模态视频理解中转）", "base_url": "https://agentai.token6688.com/v1", "model_name": "gemini-2.5-flash"},
        {"provider": "gemini", "label": "Google Gemini 2.5 Flash 原生视频理解", "base_url": "https://generativelanguage.googleapis.com/v1beta", "model_name": "gemini-2.5-flash"},
    ],
    "image": [
        {"provider": "aggregator_gateway", "label": "多模型聚合网关（Token6688 / Seedream 5.5 / Nano Banana）", "base_url": "https://agentai.token6688.com/v1", "model_name": "seedream-5.5"},
        {"provider": "gemini", "label": "Google Gemini 原生生图（支持圣经锚图一致参考）", "base_url": "https://generativelanguage.googleapis.com/v1beta", "model_name": "gemini-2.5-flash-image"},
        {"provider": "openai_compat", "label": "OpenAI / 通用中转生图 API", "base_url": "https://api.openai.com/v1", "model_name": "gpt-image-1"},
        {"provider": "comfyui_local", "label": "本地 RTX 4080 ComfyUI (¥0 边际费)", "base_url": "http://127.0.0.1:8188", "model_name": "comfyui-flux-fp8"},
        {"provider": "mock_offline", "label": "离线模式（优先圣经实拍多机位合成 / 无图则场记板）", "base_url": "", "model_name": "mock-image-v2"},
    ],
    "video": [
        {"provider": "mock_offline", "label": "离线视频工厂仿真驱动", "base_url": "", "model_name": "mock-video-v2"},
        {"provider": "aggregator_gateway", "label": "多模型聚合网关（Seedance 2.5 / 可灵 4.5 / Happy Wan）", "base_url": "https://agentai.token6688.com/v1", "model_name": "seedance-2.5"},
        {"provider": "kling", "label": "可灵 Kling 4.5 / 2.0 (Phase 3)", "base_url": "https://api.klingai.com/v1", "model_name": "kling-4.5-preview"},
        {"provider": "seedance", "label": "即梦 Seedance 2.5 / Lite (Phase 3)", "base_url": "https://ark.cn-beijing.volces.com/api/v3", "model_name": "seedance-2.5"},
        {"provider": "veo", "label": "Google Veo 3 Fast (Phase 3)", "base_url": "https://generativelanguage.googleapis.com/v1beta", "model_name": "veo-3-fast"},
    ],
    "tts": [
        {"provider": "edge_tts", "label": "微软神经网络真人中文配音（免费免 Key · 沉稳男声/优雅女声）", "base_url": "", "model_name": "edge-tts-free"},
        {"provider": "aggregator_gateway", "label": "多模型聚合网关（海螺克隆 2.8 / 豆包配音 3.0）", "base_url": "https://agentai.token6688.com/v1", "model_name": "hailuo-voice-2.8"},
        {"provider": "openai_compat", "label": "OpenAI 兼容 /audio/speech", "base_url": "https://api.openai.com/v1", "model_name": "tts-1"},
        {"provider": "mock_offline", "label": "离线本机 SAPI5 语音兜底", "base_url": "", "model_name": "mock-tts-v2"},
    ],
    "music_sfx": [
        {"provider": "mock_offline", "label": "离线 SFX/BGM 音频合成引擎", "base_url": "", "model_name": "mock-sfx-v2"},
        {"provider": "aggregator_gateway", "label": "多模型聚合网关（Suno v6 歌曲 / 音效）", "base_url": "https://agentai.token6688.com/v1", "model_name": "suno-v6"},
        {"provider": "elevenlabs", "label": "ElevenLabs Sound Effects (Phase 4)", "base_url": "https://api.elevenlabs.io/v1", "model_name": "elevenlabs-sfx"},
    ],
}


def _default_slot_configs(cfg: Settings) -> dict[ProviderSlot, SlotConfig]:
    return {
        "llm": SlotConfig(slot="llm", provider="mock_offline", model_name="mock-llm-v2", notes="支持一键热切 DeepSeek / Gemini / Qwen / OpenAI 中转"),
        "vision": SlotConfig(slot="vision", provider="mock_offline", model_name="mock-vision-v2", notes="离线模式直连 FFprobe 实测原片参数，云端优先 Gemini 原生视频"),
        "image": SlotConfig(slot="image", provider="mock_offline", model_name="mock-image-v2", notes="Phase 2.5/3.1 可热切本地 4080 ComfyUI Flux FP8（¥0/张）"),
        "video": SlotConfig(slot="video", provider="mock_offline", model_name="mock-video-v2", notes="严格受 Animatic-First 锁稿硬门禁保护"),
        "tts": SlotConfig(slot="tts", provider="edge_tts", model_name="edge-tts-free", notes="默认启用免费微软神经网络真人中文配音（免 Key · 支持沉稳男声/优雅女声，可热切云端 TTS）"),
        "music_sfx": SlotConfig(slot="music_sfx", provider="mock_offline", model_name="mock-sfx-v2", notes="Phase 4 接入三轨闪避混音与 SFX/BGM"),
    }


class ProviderRegistry:
    """六大 ProviderAdapter 热切换注册中心（支持环境变量覆盖 + storage/provider_config.json 持久化 + 测试注入）。"""

    def __init__(self, settings: Settings | None = None) -> None:
        self._settings = settings or get_settings()
        self._lock = threading.RLock()
        self._configs: dict[ProviderSlot, SlotConfig] = _default_slot_configs(self._settings)
        self._overrides: dict[ProviderSlot, BaseProviderAdapter] = {}
        self._load_persisted_config()
        self._apply_env_overrides()

    @property
    def config_path(self) -> Path:
        return self._settings.provider_config_path

    def _load_persisted_config(self) -> None:
        path = self.config_path
        if not path.exists():
            return
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            return
        if not isinstance(raw, dict):
            return
        slots_data = raw.get("slots", raw)
        if not isinstance(slots_data, dict):
            return
        for slot in ALL_SLOTS:
            item = slots_data.get(slot)
            if not isinstance(item, dict):
                continue
            cur = self._configs[slot]
            strat = str(item.get("routing_strategy") or cur.routing_strategy).strip()
            if strat not in ROUTING_STRATEGY_LABELS:
                strat = cur.routing_strategy
            self._configs[slot] = SlotConfig(
                slot=slot,
                provider=str(item.get("provider") or cur.provider).strip(),
                model_name=str(item.get("model_name") or cur.model_name).strip(),
                base_url=str(item.get("base_url") or "").strip(),
                api_key=str(item.get("api_key") or "").strip(),
                enabled=bool(item.get("enabled", True)),
                notes=str(item.get("notes") or cur.notes),
                routing_strategy=strat,
            )

    def _apply_env_overrides(self) -> None:
        """进程级环境变量覆盖（AIVS_<SLOT>_PROVIDER / MODEL / BASE_URL / API_KEY）。"""
        for slot in ALL_SLOTS:
            prefix = f"AIVS_{slot.upper()}_"
            cur = self._configs[slot]
            env_provider = os.getenv(f"{prefix}PROVIDER")
            env_model = os.getenv(f"{prefix}MODEL")
            env_base = os.getenv(f"{prefix}BASE_URL")
            env_key = os.getenv(f"{prefix}API_KEY")
            if env_provider:
                cur.provider = env_provider.strip()
            if env_model:
                cur.model_name = env_model.strip()
            if env_base:
                cur.base_url = env_base.strip()
            if env_key:
                cur.api_key = env_key.strip()

    def _save_persisted_config(self) -> None:
        self._settings.ensure_storage_layout()
        path = self.config_path
        tmp = path.with_suffix(".json.tmp")
        payload = {
            "version": 1,
            "slots": {slot: asdict(cfg) for slot, cfg in self._configs.items()},
        }
        tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(tmp, path)

    def get_slot_config(self, slot: ProviderSlot) -> SlotConfig:
        with self._lock:
            return SlotConfig(**asdict(self._configs[slot]))

    def update_slot_config(
        self,
        slot: ProviderSlot,
        *,
        provider: str | None = None,
        model_name: str | None = None,
        base_url: str | None = None,
        api_key: str | None = None,
        clear_api_key: bool = False,
        enabled: bool | None = None,
        notes: str | None = None,
        routing_strategy: str | None = None,
    ) -> dict[str, Any]:
        with self._lock:
            cur = self._configs[slot]
            if provider is not None:
                cur.provider = provider.strip()
            if model_name is not None:
                cur.model_name = model_name.strip()
            if base_url is not None:
                cur.base_url = base_url.strip()
            if clear_api_key:
                cur.api_key = ""
            elif api_key is not None and api_key.strip() and "••••" not in api_key:
                cur.api_key = api_key.strip()
            if enabled is not None:
                cur.enabled = enabled
            if notes is not None:
                cur.notes = notes.strip()
            if routing_strategy is not None:
                rs = routing_strategy.strip()
                if rs not in ROUTING_STRATEGY_LABELS:
                    raise ProviderConfigError(slot, cur.provider, f"不支持的渠道策略：{rs}")
                cur.routing_strategy = rs

            # 热切换时清除该槽位的测试覆写并持久化
            self._overrides.pop(slot, None)
            self._save_persisted_config()
            return self.describe_slot(slot)

    def override_adapter(self, slot: ProviderSlot, adapter: BaseProviderAdapter | None) -> None:
        """供测试或脚本在运行期无侵入替换单个槽位驱动实例。"""
        with self._lock:
            if adapter is None:
                self._overrides.pop(slot, None)
            else:
                self._overrides[slot] = adapter

    def clear_overrides(self) -> None:
        with self._lock:
            self._overrides.clear()

    def build_adapter(self, slot: ProviderSlot) -> BaseProviderAdapter:
        with self._lock:
            if slot in self._overrides:
                return self._overrides[slot]
            cfg = self._configs[slot]
            timeout = self._settings.provider_http_timeout_sec

        if not cfg.enabled:
            raise ProviderConfigError(slot, cfg.provider, "该模型槽位已被手动禁用")

        p = cfg.provider.lower()
        if slot == "llm":
            if p == "mock_offline":
                return MockLLMAdapter(model_name=cfg.model_name or "mock-llm-v2")
            if p == "gemini":
                return GeminiLLMAdapter(
                    api_key=cfg.api_key,
                    model_name=cfg.model_name or "gemini-2.5-flash",
                    base_url=cfg.base_url or "https://generativelanguage.googleapis.com/v1beta",
                    timeout_sec=timeout,
                )
            if p == "anthropic":
                return AnthropicLLMAdapter(
                    api_key=cfg.api_key,
                    model_name=cfg.model_name or "claude-sonnet-4-20250514",
                    base_url=cfg.base_url or "https://api.anthropic.com/v1",
                    timeout_sec=timeout,
                )
            if p in ("openai_compat", "aggregator_gateway", "deepseek", "qwen", "volcengine_ark", "openai", "openrouter", "ollama"):
                default_urls = {
                    "deepseek": "https://api.deepseek.com/v1",
                    "qwen": "https://dashscope.aliyuncs.com/compatible-mode/v1",
                    "volcengine_ark": "https://ark.cn-beijing.volces.com/api/v3",
                    "openai": "https://api.openai.com/v1",
                    "openai_compat": "https://api.openai.com/v1",
                    "aggregator_gateway": "https://agentai.token6688.com/v1",
                    "openrouter": "https://openrouter.ai/api/v1",
                    "ollama": "http://127.0.0.1:11434/v1",
                }
                return OpenAICompatLLMAdapter(
                    base_url=cfg.base_url or default_urls.get(p, "https://api.openai.com/v1"),
                    api_key=cfg.api_key,
                    model_name=cfg.model_name or "deepseek-chat",
                    timeout_sec=timeout,
                    provider_label=p,
                )
            raise ProviderConfigError(slot, cfg.provider, f"不支持的 LLM 驱动类型：{cfg.provider}")

        if slot == "vision":
            if p == "mock_offline":
                return MockVisionAdapter(model_name=cfg.model_name or "mock-vision-v2")
            if p == "gemini":
                return GeminiVisionAdapter(
                    api_key=cfg.api_key,
                    model_name=cfg.model_name or "gemini-2.5-flash",
                    base_url=cfg.base_url or "https://generativelanguage.googleapis.com/v1beta",
                    timeout_sec=timeout,
                )
            if p in ("aggregator_gateway", "openai_compat", "openai", "qwen", "volcengine_ark", "openrouter"):
                default_vision_urls = {
                    "aggregator_gateway": "https://agentai.token6688.com/v1",
                    "qwen": "https://dashscope.aliyuncs.com/compatible-mode/v1",
                    "volcengine_ark": "https://ark.cn-beijing.volces.com/api/v3",
                    "openai": "https://api.openai.com/v1",
                    "openai_compat": "https://api.openai.com/v1",
                    "openrouter": "https://openrouter.ai/api/v1",
                }
                return OpenAICompatVisionAdapter(
                    base_url=cfg.base_url or default_vision_urls.get(p, "https://api.openai.com/v1"),
                    api_key=cfg.api_key,
                    model_name=cfg.model_name or "gemini-2.5-flash",
                    timeout_sec=timeout,
                    provider_label=p,
                )
            raise ProviderConfigError(slot, cfg.provider, f"不支持的 Vision 驱动类型：{cfg.provider}")

        if slot == "image":
            if p == "mock_offline":
                return MockImageAdapter(model_name=cfg.model_name or "mock-image-v2")
            if p == "comfyui_local":
                return ComfyUILocalImageAdapter(
                    base_url=cfg.base_url or self._settings.comfyui_base_url,
                    model_name=cfg.model_name or "comfyui-flux-fp8",
                )
            if p == "gemini":
                return GeminiNativeImageAdapter(
                    api_key=cfg.api_key,
                    model_name=cfg.model_name or "gemini-2.5-flash-image",
                    base_url=cfg.base_url or "https://generativelanguage.googleapis.com/v1beta",
                    timeout_sec=timeout,
                )
            if p in ("openai_compat", "openai", "aggregator_gateway"):
                default_img_url = "https://agentai.token6688.com/v1" if p == "aggregator_gateway" else "https://api.openai.com/v1"
                return OpenAICompatImageAdapter(
                    base_url=cfg.base_url or default_img_url,
                    api_key=cfg.api_key,
                    model_name=cfg.model_name or ("seedream-5.5" if p == "aggregator_gateway" else "gpt-image-1"),
                    timeout_sec=timeout,
                    provider_label=p,
                )
            raise ProviderConfigError(slot, cfg.provider, f"不支持的 Image 驱动类型：{cfg.provider}")

        if slot == "video":
            if p == "mock_offline":
                return MockVideoAdapter(model_name=cfg.model_name or "mock-video-v2")
            return HttpVideoRouterAdapter(
                base_url=cfg.base_url,
                api_key=cfg.api_key,
                model_name=cfg.model_name or "kling-2.0-draft",
                provider_label=p,
            )

        if slot == "tts":
            if p == "edge_tts":
                return EdgeNeuralTTSAdapter(model_name=cfg.model_name or "edge-tts-free")
            if p == "mock_offline":
                return MockAudioTTSAdapter(model_name=cfg.model_name or "mock-tts-v2")
            if p in ("openai_compat", "openai", "aggregator_gateway"):
                default_tts_url = "https://agentai.token6688.com/v1" if p == "aggregator_gateway" else "https://api.openai.com/v1"
                return OpenAICompatTTSAdapter(
                    base_url=cfg.base_url or default_tts_url,
                    api_key=cfg.api_key,
                    model_name=cfg.model_name or "tts-1",
                    timeout_sec=timeout,
                )
            raise ProviderConfigError(slot, cfg.provider, f"不支持的 TTS 驱动类型：{cfg.provider}")

        if slot == "music_sfx":
            if p == "mock_offline":
                return MockMusicSFXAdapter(model_name=cfg.model_name or "mock-sfx-v2")
            return HttpMusicSFXAdapter(
                base_url=cfg.base_url,
                api_key=cfg.api_key,
                model_name=cfg.model_name or "elevenlabs-sfx",
                provider_label=p,
            )

        raise ProviderConfigError(slot, cfg.provider, f"未知槽位：{slot}")

    def get_llm(self) -> LLMAdapter:
        return self.build_adapter("llm")  # type: ignore[return-value]

    def get_vision(self) -> VisionUnderstandAdapter:
        return self.build_adapter("vision")  # type: ignore[return-value]

    def get_image(self) -> ImageAdapter:
        return self.build_adapter("image")  # type: ignore[return-value]

    def get_video(self) -> VideoAdapter:
        return self.build_adapter("video")  # type: ignore[return-value]

    def get_tts(self) -> AudioTTSAdapter:
        return self.build_adapter("tts")  # type: ignore[return-value]

    def get_music_sfx(self) -> MusicSFXAdapter:
        return self.build_adapter("music_sfx")  # type: ignore[return-value]

    def describe_slot(self, slot: ProviderSlot) -> dict[str, Any]:
        with self._lock:
            cfg = self._configs[slot]
            is_overridden = slot in self._overrides
        rule = get_price_rule(cfg.model_name)
        is_mock = cfg.provider.lower() == "mock_offline"
        return {
            "slot": slot,
            "slot_label": SLOT_LABELS[slot],
            "provider": cfg.provider,
            "model_name": cfg.model_name,
            "base_url": cfg.base_url,
            "has_api_key": bool(cfg.api_key),
            "api_key_masked": mask_secret(cfg.api_key),
            "enabled": cfg.enabled,
            "is_mock": is_mock,
            "is_overridden": is_overridden,
            "notes": cfg.notes,
            "routing_strategy": cfg.routing_strategy,
            "routing_strategy_label": ROUTING_STRATEGY_LABELS.get(cfg.routing_strategy, "稳定优先"),
            "available_strategies": [
                {"id": k, "label": v} for k, v in ROUTING_STRATEGY_LABELS.items()
            ],
            "pricing": {
                "unit_name": rule.unit_name,
                "input_cny_per_1k": float(rule.input_cny_per_1k),
                "output_cny_per_1k": float(rule.output_cny_per_1k),
                "unit_cny": float(rule.unit_cny),
                "min_charge_cny": float(rule.min_charge_cny),
                "is_local_free": rule.is_local_free,
            },
            "presets": PROVIDER_PRESETS.get(slot, []),
        }

    def describe_all(self) -> list[dict[str, Any]]:
        return [self.describe_slot(slot) for slot in ALL_SLOTS]
