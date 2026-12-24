from __future__ import annotations

from pathlib import Path
from typing import Any, Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.core.budget import BudgetReservationRegistry, get_budget_snapshot
from app.core.key_vault import (
    activate_vault_profile,
    delete_vault_profile,
    get_vault_overview,
    reset_slots_to_local,
    upsert_vault_profile,
)
from app.deps import (
    get_db,
    get_provider_gateway,
    get_provider_registry,
    get_reservation_registry_dep,
)
from app.models.domain import Project
from app.providers.base import ProviderSlot
from app.providers.billing import BillableProviderGateway
from app.providers.pricing import estimate_modality_cost_cny
from app.providers.registry import ProviderRegistry
from app.schemas.domain import BudgetSnapshotRead, CostLedgerRead

router = APIRouter(prefix="/api/v1/providers", tags=["providers"])


class ProviderSlotUpdate(BaseModel):
    provider: str | None = Field(default=None, min_length=1, max_length=60)
    model_name: str | None = Field(default=None, min_length=1, max_length=120)
    base_url: str | None = Field(default=None, max_length=300)
    api_key: str | None = Field(default=None, max_length=400)
    clear_api_key: bool = False
    enabled: bool | None = None
    notes: str | None = Field(default=None, max_length=300)
    routing_strategy: Literal["local_first", "stable", "price", "speed", "quality"] | None = None


class ProviderEstimateRequest(BaseModel):
    slot: Literal["llm", "vision", "image", "video", "tts", "music_sfx"] = "video"
    model_name: str | None = Field(default=None, max_length=120)
    routing_strategy: Literal["local_first", "stable", "price", "speed", "quality"] | None = None
    quantity: int = Field(default=1, ge=1, le=50)
    duration_s: float = Field(default=5.0, ge=1.0, le=120.0)
    resolution: str = Field(default="720p", max_length=30)
    text_chars: int = Field(default=180, ge=1, le=20000)


class SandboxProbeRequest(BaseModel):
    project_id: str = Field(..., min_length=1, max_length=80)
    slot: Literal["llm", "vision", "image", "video", "tts", "music_sfx"] = "llm"
    prompt: str = Field(default="为极光旗舰咖啡机 AURORA X1 提炼 3 秒商业广告开场钩子", min_length=1, max_length=600)
    stage: str = Field(default="SCRIPT_APPROVED", min_length=1, max_length=40)


class SandboxLlmBriefSchema(BaseModel):
    headline: str = Field(..., min_length=2, max_length=120)
    hook_3s: str = Field(..., min_length=4, max_length=200)
    visual_cue: str = Field(..., min_length=4, max_length=200)
    compliance_safe: bool = True


class VaultProfileUpsertRequest(BaseModel):
    profile_id: str | None = Field(default=None, max_length=60)
    label: str = Field(..., min_length=1, max_length=80)
    vendor_id: str = Field(..., min_length=1, max_length=60)
    base_url: str = Field(default="", max_length=300)
    api_key: str | None = Field(default=None, max_length=400)
    supported_slots: list[ProviderSlot] | None = None
    default_models: dict[str, str] | None = None
    routing_strategy: Literal["local_first", "stable", "price", "speed", "quality"] = "stable"
    notes: str = Field(default="", max_length=300)


class VaultProfileActivateRequest(BaseModel):
    slots: list[ProviderSlot] | None = None
    model_overrides: dict[str, str] | None = None
    routing_strategy: Literal["local_first", "stable", "price", "speed", "quality"] | None = None


class VaultResetLocalRequest(BaseModel):
    slots: list[ProviderSlot] | None = None


@router.get("/vault", summary="获取 API Key 供应商档案列表、9 大厂商预置目录与当前 6 槽位接入态")
def read_api_key_vault(
    registry: ProviderRegistry = Depends(get_provider_registry),
) -> dict[str, Any]:
    return get_vault_overview(registry)


@router.post("/vault", summary="新增或更新一条 API Key 供应商档案（仅存本机 storage，返回自动脱敏）")
def save_api_key_vault_profile(
    payload: VaultProfileUpsertRequest,
    registry: ProviderRegistry = Depends(get_provider_registry),
) -> dict[str, Any]:
    prof = upsert_vault_profile(
        registry,
        profile_id=payload.profile_id,
        label=payload.label,
        vendor_id=payload.vendor_id,
        base_url=payload.base_url,
        api_key=payload.api_key,
        supported_slots=payload.supported_slots,
        default_models=payload.default_models,
        routing_strategy=payload.routing_strategy,
        notes=payload.notes,
    )
    return {
        "profile": prof.model_dump(),
        "overview": get_vault_overview(registry),
    }


@router.delete("/vault/{profile_id}", summary="删除指定 API Key 供应商档案")
def remove_api_key_vault_profile(
    profile_id: str,
    registry: ProviderRegistry = Depends(get_provider_registry),
) -> dict[str, Any]:
    res = delete_vault_profile(registry, profile_id)
    res["overview"] = get_vault_overview(registry)
    return res


@router.post("/vault/{profile_id}/activate", summary="将指定 API Key 档案一键应用到单个/多个/全模态槽位")
def activate_api_key_vault_profile(
    profile_id: str,
    payload: VaultProfileActivateRequest,
    registry: ProviderRegistry = Depends(get_provider_registry),
) -> dict[str, Any]:
    return activate_vault_profile(
        registry,
        profile_id=profile_id,
        slots=payload.slots,
        model_overrides=payload.model_overrides,
        routing_strategy=payload.routing_strategy,
    )


@router.post("/vault/reset-local", summary="一键切回全本地零成本模式（保留档案库内所有已存 API Key）")
def reset_api_key_vault_to_local(
    payload: VaultResetLocalRequest,
    registry: ProviderRegistry = Depends(get_provider_registry),
) -> dict[str, Any]:
    return reset_slots_to_local(registry, slots=payload.slots)


@router.get("", summary="获取六大 ProviderAdapter 实时路由、单价与全局在途预占状态")
def list_providers(
    registry: ProviderRegistry = Depends(get_provider_registry),
    reservations: BudgetReservationRegistry = Depends(get_reservation_registry_dep),
) -> dict[str, Any]:
    return {
        "slots": registry.describe_all(),
        "total_reserved_cny": reservations.get_total_reserved_cny(),
        "active_reservations": reservations.active_count(),
        "config_file": registry.config_path.name,
    }


@router.patch("/{slot}", summary="运行时热更新单个模型槽位配置与密钥（无需重启引擎）")
def update_provider_slot(
    slot: ProviderSlot,
    payload: ProviderSlotUpdate,
    registry: ProviderRegistry = Depends(get_provider_registry),
) -> dict[str, Any]:
    return registry.update_slot_config(
        slot,
        provider=payload.provider,
        model_name=payload.model_name,
        base_url=payload.base_url,
        api_key=payload.api_key,
        clear_api_key=payload.clear_api_key,
        enabled=payload.enabled,
        notes=payload.notes,
        routing_strategy=payload.routing_strategy,
    )


@router.post("/estimate", summary="单模态悬浮胶囊实时单次预估报价（CNY Decimal 精度）")
def estimate_provider_cost(
    payload: ProviderEstimateRequest,
    registry: ProviderRegistry = Depends(get_provider_registry),
) -> dict[str, Any]:
    cfg = registry.get_slot_config(payload.slot)
    model = (payload.model_name or cfg.model_name).strip()
    strategy = payload.routing_strategy or cfg.routing_strategy
    est = estimate_modality_cost_cny(
        slot=payload.slot,
        model_name=model,
        routing_strategy=strategy,
        quantity=payload.quantity,
        duration_s=payload.duration_s,
        resolution=payload.resolution,
        text_chars=payload.text_chars,
    )
    return {
        "slot": payload.slot,
        "provider": cfg.provider,
        "routing_strategy": strategy,
        **est,
    }


@router.post("/{slot}/ping", summary="非计费连通性与鉴权健康检测")
async def ping_provider_slot(
    slot: ProviderSlot,
    registry: ProviderRegistry = Depends(get_provider_registry),
) -> dict[str, Any]:
    adapter = registry.build_adapter(slot)
    result = await adapter.ping()
    return {
        "ok": result.ok,
        "slot": result.slot,
        "provider": result.provider,
        "model_name": result.model_name,
        "latency_ms": result.latency_ms,
        "message": result.message,
        "is_mock": result.is_mock,
        "details": result.details,
    }


@router.post("/sandbox/billable-probe", summary="执行受 @billable_call 与工业定律守卫保护的真实计费沙盒联调")
async def run_billable_sandbox_probe(
    payload: SandboxProbeRequest,
    db: Session = Depends(get_db),
    gateway: BillableProviderGateway = Depends(get_provider_gateway),
    reservations: BudgetReservationRegistry = Depends(get_reservation_registry_dep),
) -> dict[str, Any]:
    slot = payload.slot
    preview_output: dict[str, Any] = {}

    if slot == "llm":
        parsed, ledger_rows = await gateway.invoke_llm_structured(
            db,
            project_id=payload.project_id,
            stage=payload.stage,
            prompt=payload.prompt,
            response_schema=SandboxLlmBriefSchema,
        )
        preview_output = parsed.model_dump()
    elif slot == "vision":
        dna, ledger_rows = await gateway.invoke_vision_analyze(
            db,
            project_id=payload.project_id,
            stage=payload.stage,
            video_path=Path("nonexistent_probe.mp4"),
            prompt=payload.prompt,
            duration_hint_ms=15_000,
        )
        preview_output = dna.model_dump()
    elif slot == "image":
        art, ledger_rows = await gateway.invoke_image_generate(
            db,
            project_id=payload.project_id,
            stage=payload.stage,
            prompt=payload.prompt,
            width=640,
            height=360,
        )
        preview_output = {
            "mime_type": art.mime_type,
            "size_bytes": art.size_bytes,
            "width": art.width,
            "height": art.height,
            "sha256": art.sha256[:16],
        }
    elif slot == "tts":
        art, ledger_rows = await gateway.invoke_tts_synthesize(
            db,
            project_id=payload.project_id,
            stage=payload.stage,
            text=payload.prompt,
        )
        preview_output = {
            "mime_type": art.mime_type,
            "size_bytes": art.size_bytes,
            "duration_ms": art.duration_ms,
            "sha256": art.sha256[:16],
        }
    elif slot == "music_sfx":
        art, ledger_rows = await gateway.invoke_music_sfx_generate(
            db,
            project_id=payload.project_id,
            stage=payload.stage,
            prompt=payload.prompt,
            duration_s=3.0,
            kind="sfx",
        )
        preview_output = {
            "mime_type": art.mime_type,
            "size_bytes": art.size_bytes,
            "duration_ms": art.duration_ms,
            "sha256": art.sha256[:16],
        }
    else:
        art, ledger_rows = await gateway.invoke_video_generate(
            db,
            project_id=payload.project_id,
            stage="SHOT_PRODUCTION",
            prompt=payload.prompt,
            duration_s=2.0,
            tier="draft_720p",
        )
        preview_output = {
            "mime_type": art.mime_type,
            "size_bytes": art.size_bytes,
            "duration_ms": art.duration_ms,
            "width": art.width,
            "height": art.height,
        }

    project = db.get(Project, payload.project_id)
    assert project is not None
    snap = get_budget_snapshot(db, project, reservation_registry=reservations)
    return {
        "slot": slot,
        "output": preview_output,
        "ledger_entries": [CostLedgerRead.from_orm_obj(r).model_dump() for r in ledger_rows],
        "budget": BudgetSnapshotRead(**snap.__dict__).model_dump(),
    }
