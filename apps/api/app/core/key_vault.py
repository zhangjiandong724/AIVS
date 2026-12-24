from __future__ import annotations

import json
import threading
from pathlib import Path
from typing import Any
from uuid import uuid4

from pydantic import BaseModel, Field

from app.core.errors import NotFoundError
from app.models.domain import utc_now_iso
from app.providers.base import ProviderSlot
from app.providers.registry import ALL_SLOTS, ProviderRegistry, mask_secret

_VAULT_LOCK = threading.RLock()


class ApiVendorSpec(BaseModel):
    vendor_id: str
    name: str
    category: str
    badge: str
    description: str
    default_base_url: str
    docs_hint: str
    supported_slots: list[ProviderSlot]
    provider_by_slot: dict[str, str]
    default_models: dict[str, str]


API_VENDOR_CATALOG: list[ApiVendorSpec] = [
    ApiVendorSpec(
        vendor_id="aggregator_gateway",
        name="全模态聚合中继网关（推荐）",
        category="一站式聚合",
        badge="1 Key 通全栈",
        description="支持 Token6688 / OpenRouter / NewAPI / OneAPI 等 OpenAI 兼容聚合站，填 1 条 Key 即可一键打通 LLM + 视觉 + 生图 + 视频 + 配音全链路。",
        default_base_url="https://agentai.token6688.com/v1",
        docs_hint="支持 sk-... 聚合密钥，可按槽位自由改写模型名",
        supported_slots=["llm", "vision", "image", "video", "tts", "music_sfx"],
        provider_by_slot={
            "llm": "aggregator_gateway",
            "vision": "aggregator_gateway",
            "image": "aggregator_gateway",
            "video": "aggregator_gateway",
            "tts": "aggregator_gateway",
            "music_sfx": "aggregator_gateway",
        },
        default_models={
            "llm": "deepseek-chat",
            "vision": "gemini-2.5-flash",
            "image": "nano-banana-2-2k",
            "video": "seedance-2.5",
            "tts": "hailuo-voice-2.8",
            "music_sfx": "suno-v6",
        },
    ),
    ApiVendorSpec(
        vendor_id="volcengine_ark",
        name="火山方舟 · 豆包 + 即梦 Seedance",
        category="国内旗舰",
        badge="中文视频强",
        description="字节跳动火山方舟官方平台：豆包 Pro 编剧推理 + 即梦 Seedance 2.5 电影级首尾帧视频生成，中文商业广告理解极佳。",
        default_base_url="https://ark.cn-beijing.volces.com/api/v3",
        docs_hint="在火山方舟控制台创建 API Key 与接入点 Model ID",
        supported_slots=["llm", "vision", "image", "video"],
        provider_by_slot={
            "llm": "volcengine_ark",
            "vision": "volcengine_ark",
            "image": "openai_compat",
            "video": "seedance",
        },
        default_models={
            "llm": "doubao-1-5-pro-32k",
            "vision": "doubao-1-5-vision-pro-32k",
            "image": "doubao-seedream-3-0-t2i",
            "video": "seedance-2.5",
        },
    ),
    ApiVendorSpec(
        vendor_id="kling",
        name="可灵 Kling 官方开放平台",
        category="视频旗舰",
        badge="控镜物理强",
        description="快手可灵官方视频生成平台：原生支持首尾帧锁定与推/拉/摇/环绕 camera_control 运镜参数，人物动作与材质质感稳健。",
        default_base_url="https://api.klingai.com/v1",
        docs_hint="支持官方 API Token / JWT Bearer 凭据",
        supported_slots=["image", "video"],
        provider_by_slot={
            "image": "openai_compat",
            "video": "kling",
        },
        default_models={
            "image": "kling-v2",
            "video": "kling-4.5-preview",
        },
    ),
    ApiVendorSpec(
        vendor_id="gemini",
        name="Google Gemini + Nano Banana + Veo 3",
        category="多模态旗舰",
        badge="原生看视频",
        description="Google 官方原生接口：Gemini 2.5 Flash 直接看懂原片/实拍图，Nano Banana 商拍生图，Veo 3 Fast 生成电影级视频。",
        default_base_url="https://generativelanguage.googleapis.com/v1beta",
        docs_hint="在 Google AI Studio 获取 AIza... API Key",
        supported_slots=["llm", "vision", "image", "video"],
        provider_by_slot={
            "llm": "gemini",
            "vision": "gemini",
            "image": "gemini",
            "video": "veo",
        },
        default_models={
            "llm": "gemini-2.5-flash",
            "vision": "gemini-2.5-flash",
            "image": "gemini-2.5-flash-image-preview",
            "video": "veo-3-fast",
        },
    ),
    ApiVendorSpec(
        vendor_id="deepseek",
        name="DeepSeek 官方 API",
        category="编剧推理",
        badge="高性价比",
        description="国产强推理大语言模型，极低成本驱动商业广告策划、反转钩子脚本与多模型 Prompt 润色。",
        default_base_url="https://api.deepseek.com/v1",
        docs_hint="在 DeepSeek 开放平台创建 sk-... Key",
        supported_slots=["llm"],
        provider_by_slot={"llm": "deepseek"},
        default_models={"llm": "deepseek-chat"},
    ),
    ApiVendorSpec(
        vendor_id="qwen",
        name="阿里云百炼 · 通义千问 + 万相 Wan",
        category="国内全栈",
        badge="企业稳健",
        description="阿里云 DashScope 兼容接口：通义千问 Max 编剧 + Qwen-VL 看图分拣 + 通义万相 Wan 视频生成。",
        default_base_url="https://dashscope.aliyuncs.com/compatible-mode/v1",
        docs_hint="在阿里云百炼控制台获取 sk-... API Key",
        supported_slots=["llm", "vision", "image", "video"],
        provider_by_slot={
            "llm": "qwen",
            "vision": "qwen",
            "image": "openai_compat",
            "video": "aggregator_gateway",
        },
        default_models={
            "llm": "qwen-max",
            "vision": "qwen-vl-max",
            "image": "wanx2.1-t2i-turbo",
            "video": "wan2.1-i2v-turbo",
        },
    ),
    ApiVendorSpec(
        vendor_id="openai_compat",
        name="OpenAI / 通用兼容接口 / 本地 Ollama",
        category="通用兼容",
        badge="自定义",
        description="任意符合 OpenAI REST 标准的自建反代、企业网关或本机 Ollama / vLLM 推理服务。",
        default_base_url="https://api.openai.com/v1",
        docs_hint="支持自定义任意 Base URL 与模型名",
        supported_slots=["llm", "vision", "image", "video", "tts"],
        provider_by_slot={
            "llm": "openai_compat",
            "vision": "openai_compat",
            "image": "openai_compat",
            "video": "aggregator_gateway",
            "tts": "openai_compat",
        },
        default_models={
            "llm": "gpt-4o-mini",
            "vision": "gpt-4o-mini",
            "image": "gpt-image-1",
            "video": "sora-2",
            "tts": "tts-1",
        },
    ),
    ApiVendorSpec(
        vendor_id="anthropic",
        name="Anthropic Claude 官方",
        category="编剧推理",
        badge="高级文案",
        description="Claude Sonnet 原生接口，极擅长高端品牌调性文案与长片叙事架构。",
        default_base_url="https://api.anthropic.com/v1",
        docs_hint="在 Anthropic Console 获取 sk-ant-... Key",
        supported_slots=["llm"],
        provider_by_slot={"llm": "anthropic"},
        default_models={"llm": "claude-sonnet-4-20250514"},
    ),
    ApiVendorSpec(
        vendor_id="elevenlabs",
        name="ElevenLabs 商业拟音 & 声音克隆",
        category="声学拟音",
        badge="好莱坞音效",
        description="专业 AI 画面拟音（Foley SFX）与多语种情感配音克隆，适合出海商业广告。",
        default_base_url="https://api.elevenlabs.io/v1",
        docs_hint="在 ElevenLabs 控制台获取 xi-api-key",
        supported_slots=["music_sfx"],
        provider_by_slot={"music_sfx": "elevenlabs"},
        default_models={"music_sfx": "elevenlabs-sfx"},
    ),
]

VENDOR_BY_ID: dict[str, ApiVendorSpec] = {v.vendor_id: v for v in API_VENDOR_CATALOG}


class VaultProfileStored(BaseModel):
    id: str
    label: str
    vendor_id: str
    base_url: str = ""
    api_key: str = ""
    supported_slots: list[ProviderSlot] = Field(default_factory=list)
    default_models: dict[str, str] = Field(default_factory=dict)
    routing_strategy: str = "stable"
    notes: str = ""
    created_at: str = Field(default_factory=utc_now_iso)
    updated_at: str = Field(default_factory=utc_now_iso)


class VaultProfileRead(BaseModel):
    id: str
    label: str
    vendor_id: str
    vendor_name: str
    base_url: str
    has_api_key: bool
    api_key_masked: str | None
    supported_slots: list[ProviderSlot]
    default_models: dict[str, str]
    routing_strategy: str
    notes: str
    active_slots: list[ProviderSlot] = Field(default_factory=list)
    created_at: str
    updated_at: str


def _vault_path(registry: ProviderRegistry) -> Path:
    base_dir = registry.config_path.parent
    base_dir.mkdir(parents=True, exist_ok=True)
    return base_dir / "api_key_vault.json"


def _load_profiles_raw(registry: ProviderRegistry) -> list[VaultProfileStored]:
    p = _vault_path(registry)
    if not p.is_file():
        return []
    try:
        raw = json.loads(p.read_text(encoding="utf-8"))
        items = raw.get("profiles", []) if isinstance(raw, dict) else []
        return [VaultProfileStored.model_validate(x) for x in items]
    except Exception:
        return []


def _save_profiles_raw(registry: ProviderRegistry, profiles: list[VaultProfileStored]) -> None:
    p = _vault_path(registry)
    payload = {
        "updated_at": utc_now_iso(),
        "profiles": [item.model_dump() for item in profiles],
    }
    p.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


def _to_public_profile(prof: VaultProfileStored, registry: ProviderRegistry) -> VaultProfileRead:
    vendor = VENDOR_BY_ID.get(prof.vendor_id)
    active: list[ProviderSlot] = []
    for slot in ALL_SLOTS:
        sc = registry.get_slot_config(slot)
        if sc.api_key and prof.api_key and sc.api_key == prof.api_key and sc.provider != "mock_offline":
            if not prof.base_url or not sc.base_url or sc.base_url.rstrip("/") == prof.base_url.rstrip("/"):
                active.append(slot)
    return VaultProfileRead(
        id=prof.id,
        label=prof.label,
        vendor_id=prof.vendor_id,
        vendor_name=vendor.name if vendor else prof.vendor_id,
        base_url=prof.base_url,
        has_api_key=bool(prof.api_key),
        api_key_masked=mask_secret(prof.api_key),
        supported_slots=prof.supported_slots or (vendor.supported_slots if vendor else ["llm"]),
        default_models=prof.default_models or (vendor.default_models if vendor else {}),
        routing_strategy=prof.routing_strategy,
        notes=prof.notes,
        active_slots=active,
        created_at=prof.created_at,
        updated_at=prof.updated_at,
    )


def get_vault_overview(registry: ProviderRegistry) -> dict[str, Any]:
    with _VAULT_LOCK:
        profiles = _load_profiles_raw(registry)
        public_profiles = [_to_public_profile(p, registry).model_dump() for p in profiles]
    slots_desc = registry.describe_all()
    live_slot_count = sum(1 for s in slots_desc if not s.get("is_mock") and s.get("provider") != "edge_tts")
    return {
        "vendors": [v.model_dump() for v in API_VENDOR_CATALOG],
        "profiles": public_profiles,
        "slots": slots_desc,
        "live_cloud_slot_count": live_slot_count,
        "total_profiles": len(public_profiles),
        "vault_file": "storage/api_key_vault.json（已受 .gitignore 隔离）",
    }


def upsert_vault_profile(
    registry: ProviderRegistry,
    *,
    profile_id: str | None = None,
    label: str,
    vendor_id: str,
    base_url: str = "",
    api_key: str | None = None,
    supported_slots: list[ProviderSlot] | None = None,
    default_models: dict[str, str] | None = None,
    routing_strategy: str = "stable",
    notes: str = "",
) -> VaultProfileRead:
    vendor = VENDOR_BY_ID.get(vendor_id)
    now = utc_now_iso()
    with _VAULT_LOCK:
        profiles = _load_profiles_raw(registry)
        existing = next((p for p in profiles if profile_id and p.id == profile_id), None)
        resolved_slots = supported_slots or (list(vendor.supported_slots) if vendor else ["llm"])
        resolved_models = dict(vendor.default_models) if vendor else {}
        if default_models:
            resolved_models.update({k: v.strip() for k, v in default_models.items() if v and v.strip()})
        resolved_url = (base_url or (vendor.default_base_url if vendor else "")).strip()

        if existing is not None:
            existing.label = label.strip() or existing.label
            existing.vendor_id = vendor_id
            existing.base_url = resolved_url
            if api_key is not None and api_key.strip():
                existing.api_key = api_key.strip()
            existing.supported_slots = resolved_slots
            existing.default_models = resolved_models
            existing.routing_strategy = routing_strategy or existing.routing_strategy
            existing.notes = notes.strip()
            existing.updated_at = now
            target = existing
        else:
            target = VaultProfileStored(
                id=f"key_{uuid4().hex[:10]}",
                label=label.strip() or (vendor.name if vendor else vendor_id),
                vendor_id=vendor_id,
                base_url=resolved_url,
                api_key=(api_key or "").strip(),
                supported_slots=resolved_slots,
                default_models=resolved_models,
                routing_strategy=routing_strategy or "stable",
                notes=notes.strip(),
                created_at=now,
                updated_at=now,
            )
            profiles.insert(0, target)
        _save_profiles_raw(registry, profiles)
    return _to_public_profile(target, registry)


def delete_vault_profile(registry: ProviderRegistry, profile_id: str) -> dict[str, Any]:
    with _VAULT_LOCK:
        profiles = _load_profiles_raw(registry)
        kept = [p for p in profiles if p.id != profile_id]
        if len(kept) == len(profiles):
            raise NotFoundError("API Key 档案", profile_id)
        _save_profiles_raw(registry, kept)
    return {"deleted_id": profile_id, "remaining_count": len(kept)}


def activate_vault_profile(
    registry: ProviderRegistry,
    *,
    profile_id: str,
    slots: list[ProviderSlot] | None = None,
    model_overrides: dict[str, str] | None = None,
    routing_strategy: str | None = None,
) -> dict[str, Any]:
    with _VAULT_LOCK:
        profiles = _load_profiles_raw(registry)
        prof = next((p for p in profiles if p.id == profile_id), None)
        if not prof:
            raise NotFoundError("API Key 档案", profile_id)

    vendor = VENDOR_BY_ID.get(prof.vendor_id)
    target_slots = slots or prof.supported_slots or (vendor.supported_slots if vendor else ["llm"])
    updated_slots: list[dict[str, Any]] = []
    for slot in target_slots:
        if slot not in ALL_SLOTS:
            continue
        provider_name = (
            vendor.provider_by_slot.get(slot, prof.vendor_id)
            if vendor
            else prof.vendor_id
        )
        model_name = (
            (model_overrides or {}).get(slot)
            or prof.default_models.get(slot)
            or (vendor.default_models.get(slot) if vendor else "")
        )
        res = registry.update_slot_config(
            slot,
            provider=provider_name,
            model_name=model_name or None,
            base_url=prof.base_url,
            api_key=prof.api_key,
            enabled=True,
            notes=f"已通过 API Key 档案「{prof.label}」一键接入",
            routing_strategy=routing_strategy or prof.routing_strategy or "stable",
        )
        updated_slots.append(res)

    return {
        "activated_profile_id": prof.id,
        "activated_label": prof.label,
        "activated_slots": [s["slot"] for s in updated_slots],
        "overview": get_vault_overview(registry),
    }


def reset_slots_to_local(
    registry: ProviderRegistry,
    *,
    slots: list[ProviderSlot] | None = None,
) -> dict[str, Any]:
    target_slots = slots or list(ALL_SLOTS)
    local_defaults: dict[ProviderSlot, tuple[str, str, str]] = {
        "llm": ("mock_offline", "mock-llm-v2", "已切回本地零成本离线引擎"),
        "vision": ("mock_offline", "mock-vision-v2", "已切回本地 FFprobe 离线引擎"),
        "image": ("mock_offline", "mock-image-v2", "已切回本地 4080 / 实拍零成本引擎"),
        "video": ("mock_offline", "mock-video-v2", "已切回本地 4080 电影虚拟摄影机引擎"),
        "tts": ("edge_tts", "edge-tts-free", "默认免费微软神经网络真人中文配音"),
        "music_sfx": ("mock_offline", "mock-sfx-v2", "已切回本地物理合成拟音与三轨混音引擎"),
    }
    for slot in target_slots:
        if slot not in local_defaults:
            continue
        prov, model, note = local_defaults[slot]
        registry.update_slot_config(
            slot,
            provider=prov,
            model_name=model,
            base_url="",
            clear_api_key=True,
            enabled=True,
            notes=note,
            routing_strategy="local_first",
        )
    return get_vault_overview(registry)
