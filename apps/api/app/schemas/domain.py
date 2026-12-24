from __future__ import annotations

import json
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator, model_validator

BlueprintType = Literal["product_ad", "talking_head", "short_drama", "viral_ab"]
TargetPlatform = Literal["douyin", "xiaohongshu", "wechat_channels", "bilibili", "youtube"]
AspectRatio = Literal["9:16", "16:9", "1:1"]
ProjectStageLiteral = Literal[
    "INTAKE",
    "BIBLE_LOCKED",
    "SCRIPT_APPROVED",
    "AUDIO_LOCKED",
    "ANIMATIC_REVIEW",
    "SHOT_PRODUCTION",
    "POST_COMPOSE",
    "QC_GATE",
    "CLIENT_DELIVERY",
    "ARCHIVED",
]
BibleAssetType = Literal["character", "product", "scene", "voice", "style_lut", "brand_kit"]
AdapterType = Literal["llm", "vision", "image", "video", "tts", "sfx", "bgm", "manual"]
OrderStatus = Literal["pending", "deposit_paid", "in_production", "reviewing", "settled", "cancelled"]
LicenseStatus = Literal["owned", "client_authorized", "commercial_purchased", "cc0", "unverified"]


def _strip_required(v: str) -> str:
    cleaned = v.strip()
    if not cleaned:
        raise ValueError("字段内容不能为空白")
    return cleaned


def _parse_json_dict(raw: str | None) -> dict[str, Any]:
    if not raw:
        return {}
    data = json.loads(raw)
    return data if isinstance(data, dict) else {}


def _parse_json_list(raw: str | None) -> list[str]:
    if not raw:
        return []
    data = json.loads(raw)
    return [str(item) for item in data] if isinstance(data, list) else []


# ---------------------------------------------------------------------------
# 通用错误与健康检查契约
# ---------------------------------------------------------------------------
class ErrorBody(BaseModel):
    code: str
    message: str
    detail: dict[str, Any] = Field(default_factory=dict)


class ErrorResponse(BaseModel):
    error: ErrorBody


class HealthResponse(BaseModel):
    status: Literal["ok", "degraded"]
    app_name: str
    app_version: str
    database: dict[str, Any]
    storage_dir: str
    toolchain: dict[str, Any]


# ---------------------------------------------------------------------------
# Series（系列/剧集/品牌月度栏目）
# ---------------------------------------------------------------------------
class SeriesCreate(BaseModel):
    title: str = Field(..., min_length=1, max_length=120)
    blueprint_type: BlueprintType = "product_ad"
    world_bible: dict[str, Any] = Field(default_factory=dict)

    @field_validator("title")
    @classmethod
    def _clean_title(cls, v: str) -> str:
        return _strip_required(v)


class SeriesUpdate(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=120)
    world_bible: dict[str, Any] | None = None

    @field_validator("title")
    @classmethod
    def _clean_title(cls, v: str | None) -> str | None:
        return _strip_required(v) if v is not None else None


class SeriesRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    title: str
    blueprint_type: BlueprintType
    world_bible: dict[str, Any]
    created_at: str
    updated_at: str

    @classmethod
    def from_orm_obj(cls, obj: Any) -> SeriesRead:
        return cls(
            id=obj.id,
            title=obj.title,
            blueprint_type=obj.blueprint_type,
            world_bible=_parse_json_dict(obj.world_bible_json),
            created_at=obj.created_at,
            updated_at=obj.updated_at,
        )


# ---------------------------------------------------------------------------
# Project（核心制片项目）
# ---------------------------------------------------------------------------
class ProjectCreate(BaseModel):
    title: str = Field(..., min_length=1, max_length=120)
    blueprint_type: BlueprintType = "product_ad"
    intake_source: str = Field(..., min_length=1, max_length=60)
    target_platform: TargetPlatform = "douyin"
    aspect_ratio: AspectRatio = "9:16"
    target_duration_ms: int | None = Field(default=None, ge=5000, le=600000)
    duration_sec: int | None = Field(default=None, ge=5, le=600)
    goal: str = Field(..., min_length=1, max_length=80)
    brief_text: str = Field(..., min_length=1, max_length=20000)
    series_id: str | None = None
    episode_no: int | None = Field(default=None, ge=1)
    budget_cap_cny: float = Field(default=150.0, ge=0.0, le=1000000.0)
    max_free_revisions: int = Field(default=2, ge=0, le=20)

    @model_validator(mode="after")
    def _resolve_duration(self) -> ProjectCreate:
        if self.target_duration_ms is None:
            if self.duration_sec is not None:
                self.target_duration_ms = int(self.duration_sec) * 1000
            else:
                self.target_duration_ms = 60000
        return self

    @field_validator("title", "intake_source", "goal", "brief_text")
    @classmethod
    def _clean_req(cls, v: str) -> str:
        return _strip_required(v)


class ProjectUpdate(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=120)
    target_platform: TargetPlatform | None = None
    aspect_ratio: AspectRatio | None = None
    target_duration_ms: int | None = Field(default=None, ge=5000, le=600000)
    goal: str | None = Field(default=None, min_length=1, max_length=80)
    brief_text: str | None = Field(default=None, min_length=1, max_length=20000)
    budget_cap_cny: float | None = Field(default=None, ge=0.0, le=1000000.0)
    max_free_revisions: int | None = Field(default=None, ge=0, le=20)

    @field_validator("title", "goal", "brief_text")
    @classmethod
    def _clean_opt(cls, v: str | None) -> str | None:
        return _strip_required(v) if v is not None else None


class ProjectRead(BaseModel):
    id: str
    series_id: str | None
    episode_no: int | None
    title: str
    blueprint_type: BlueprintType
    intake_source: str
    target_platform: str
    aspect_ratio: str
    target_duration_ms: int
    goal: str
    brief_text: str
    stage: ProjectStageLiteral
    animatic_locked: bool
    budget_cap_cny: float
    max_free_revisions: int
    revision_count: int
    over_free_revisions: bool
    active_plan_version_id: str | None
    created_at: str
    updated_at: str

    @classmethod
    def from_orm_obj(cls, obj: Any) -> ProjectRead:
        return cls(
            id=obj.id,
            series_id=obj.series_id,
            episode_no=obj.episode_no,
            title=obj.title,
            blueprint_type=obj.blueprint_type,
            intake_source=obj.intake_source,
            target_platform=obj.target_platform,
            aspect_ratio=obj.aspect_ratio,
            target_duration_ms=obj.target_duration_ms,
            goal=obj.goal,
            brief_text=obj.brief_text,
            stage=obj.stage,
            animatic_locked=bool(obj.animatic_locked),
            budget_cap_cny=obj.budget_cap_cny,
            max_free_revisions=obj.max_free_revisions,
            revision_count=obj.revision_count,
            over_free_revisions=obj.revision_count > obj.max_free_revisions,
            active_plan_version_id=obj.active_plan_version_id,
            created_at=obj.created_at,
            updated_at=obj.updated_at,
        )


class ProjectTransitionRequest(BaseModel):
    target_stage: ProjectStageLiteral
    allow_watermarked_delivery: bool = False


class ProjectTransitionResponse(BaseModel):
    project: ProjectRead
    previous_stage: ProjectStageLiteral
    current_stage: ProjectStageLiteral
    revision_incremented: bool


class AnimaticLockRequest(BaseModel):
    locked: bool = True


# ---------------------------------------------------------------------------
# BibleAsset（视觉与声音圣经：深度适配商业产品广告与企业宣传片）
# ---------------------------------------------------------------------------
class BibleAssetCreate(BaseModel):
    asset_type: BibleAssetType
    name: str = Field(..., min_length=1, max_length=120)
    canonical_prompt: str = Field(..., min_length=1, max_length=8000)
    anchor_media_ids: list[str] = Field(default_factory=list)
    voice_profile: dict[str, Any] = Field(default_factory=dict)
    ocr_required_texts: list[str] = Field(
        default_factory=list,
        description="商业产品包装/品牌名必须 0 乱码保留的精准文字列表",
    )
    locked: bool = False

    @field_validator("name", "canonical_prompt")
    @classmethod
    def _clean_req(cls, v: str) -> str:
        return _strip_required(v)

    @field_validator("ocr_required_texts")
    @classmethod
    def _clean_ocr(cls, v: list[str]) -> list[str]:
        return [item.strip() for item in v if item and item.strip()]


class BibleAssetUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    canonical_prompt: str | None = Field(default=None, min_length=1, max_length=8000)
    anchor_media_ids: list[str] | None = None
    voice_profile: dict[str, Any] | None = None
    ocr_required_texts: list[str] | None = None
    locked: bool | None = None

    @field_validator("name", "canonical_prompt")
    @classmethod
    def _clean_opt(cls, v: str | None) -> str | None:
        return _strip_required(v) if v is not None else None

    @field_validator("ocr_required_texts")
    @classmethod
    def _clean_ocr_opt(cls, v: list[str] | None) -> list[str] | None:
        if v is None:
            return None
        return [item.strip() for item in v if item and item.strip()]


class BibleAssetRead(BaseModel):
    id: str
    series_id: str | None
    project_id: str | None
    asset_type: BibleAssetType
    name: str
    canonical_prompt: str
    anchor_media_ids: list[str]
    voice_profile: dict[str, Any]
    ocr_required_texts: list[str]
    locked: bool
    created_at: str
    updated_at: str

    @classmethod
    def from_orm_obj(cls, obj: Any) -> BibleAssetRead:
        return cls(
            id=obj.id,
            series_id=obj.series_id,
            project_id=obj.project_id,
            asset_type=obj.asset_type,
            name=obj.name,
            canonical_prompt=obj.canonical_prompt,
            anchor_media_ids=_parse_json_list(obj.anchor_media_ids_json),
            voice_profile=_parse_json_dict(obj.voice_profile_json),
            ocr_required_texts=_parse_json_list(obj.ocr_required_texts_json),
            locked=bool(obj.locked),
            created_at=obj.created_at,
            updated_at=obj.updated_at,
        )


# ---------------------------------------------------------------------------
# CostLedger & Budget（自动算力账本与预算熔断）
# ---------------------------------------------------------------------------
class CostLedgerCreate(BaseModel):
    stage: str = Field(..., min_length=1, max_length=40)
    adapter_type: AdapterType
    provider: str = Field(..., min_length=1, max_length=80)
    model_name: str = Field(..., min_length=1, max_length=120)
    usage_units: float = Field(default=1.0, ge=0.0)
    unit_name: str = Field(default="call", min_length=1, max_length=40)
    amount_cny: float = Field(..., ge=0.0, le=1000000.0)
    is_retry: bool = False
    job_id: str | None = None
    enforce_budget_cap: bool = True

    @field_validator("stage", "provider", "model_name", "unit_name")
    @classmethod
    def _clean_req(cls, v: str) -> str:
        return _strip_required(v)


class CostLedgerRead(BaseModel):
    id: str
    project_id: str
    job_id: str | None
    stage: str
    adapter_type: AdapterType
    provider: str
    model_name: str
    usage_units: float
    unit_name: str
    amount_cny: float
    is_retry: bool
    created_at: str

    @classmethod
    def from_orm_obj(cls, obj: Any) -> CostLedgerRead:
        return cls(
            id=obj.id,
            project_id=obj.project_id,
            job_id=obj.job_id,
            stage=obj.stage,
            adapter_type=obj.adapter_type,
            provider=obj.provider,
            model_name=obj.model_name,
            usage_units=obj.usage_units,
            unit_name=obj.unit_name,
            amount_cny=obj.amount_cny,
            is_retry=bool(obj.is_retry),
            created_at=obj.created_at,
        )


class BudgetSnapshotRead(BaseModel):
    project_id: str
    budget_cap_cny: float
    spent_cny: float
    reserved_cny: float = 0.0
    retry_cost_cny: float
    wasted_take_cny: float
    remaining_cny: float
    usage_pct: float
    warning_80pct: bool
    circuit_broken_100pct: bool
    ledger_count: int


# ---------------------------------------------------------------------------
# Compliance Gate（物理级版权水印门禁）
# ---------------------------------------------------------------------------
class BlockedMediaItemRead(BaseModel):
    media_id: str
    original_name: str
    license_status: LicenseStatus
    license_expires_at: str | None
    reason: str


class ComplianceGateRead(BaseModel):
    project_id: str
    watermark_enforced: bool
    master_export_allowed: bool
    total_referenced_media: int
    blocked_items: list[BlockedMediaItemRead]


# ---------------------------------------------------------------------------
# ClientOrder（高客单价商业订单与实时毛利）
# ---------------------------------------------------------------------------
class ClientOrderCreate(BaseModel):
    project_id: str
    client_name: str = Field(..., min_length=1, max_length=120)
    quote_cny: float = Field(..., ge=0.0, le=10000000.0)
    deposit_cny: float = Field(default=0.0, ge=0.0, le=10000000.0)
    sync_project_budget_cap: bool = Field(
        default=True,
        description="开启后自动将关联项目的算力红线锁定为合同报价的 25%",
    )

    @field_validator("client_name")
    @classmethod
    def _clean_client(cls, v: str) -> str:
        return _strip_required(v)

    @model_validator(mode="after")
    def _check_deposit_not_exceed_quote(self) -> ClientOrderCreate:
        if self.deposit_cny > self.quote_cny:
            raise ValueError("定金金额不能大于合同总报价")
        return self


class ClientOrderUpdate(BaseModel):
    client_name: str | None = Field(default=None, min_length=1, max_length=120)
    quote_cny: float | None = Field(default=None, ge=0.0, le=10000000.0)
    deposit_cny: float | None = Field(default=None, ge=0.0, le=10000000.0)
    status: OrderStatus | None = None

    @field_validator("client_name")
    @classmethod
    def _clean_client_opt(cls, v: str | None) -> str | None:
        return _strip_required(v) if v is not None else None


class OrderFinancialsRead(BaseModel):
    quote_cny: float
    deposit_cny: float
    spent_cny: float
    wasted_take_cny: float
    gross_profit_cny: float
    gross_margin_pct: float
    compute_cost_ratio_pct: float


class ClientOrderRead(BaseModel):
    id: str
    project_id: str
    client_name: str
    quote_cny: float
    deposit_cny: float
    status: OrderStatus
    review_token: str | None
    financials: OrderFinancialsRead
    created_at: str
    updated_at: str


# ---------------------------------------------------------------------------
# MediaFile（零拷贝本地挂载、CAS 流式上传、版权台账与流式播放）
# ---------------------------------------------------------------------------
StorageModeLiteral = Literal["cas_copy", "local_mount", "generated"]
MediaKindLiteral = Literal["video", "image", "audio", "document"]


class MediaMountRequest(BaseModel):
    path: str = Field(..., min_length=1, max_length=2000)
    license_status: LicenseStatus = "unverified"
    license_holder: str | None = Field(default=None, max_length=120)
    license_expires_at: str | None = Field(default=None, max_length=64)
    deduplicate: bool = True

    @field_validator("path")
    @classmethod
    def _clean_path(cls, v: str) -> str:
        return _strip_required(v)


class MediaMountDirectoryRequest(BaseModel):
    directory: str = Field(..., min_length=1, max_length=2000)
    recursive: bool = False
    license_status: LicenseStatus = "unverified"
    license_holder: str | None = Field(default=None, max_length=120)
    license_expires_at: str | None = Field(default=None, max_length=64)
    source_tag: str | None = Field(default=None, max_length=80)
    project_id: str | None = Field(default=None, max_length=80)
    deduplicate: bool = True

    @field_validator("directory")
    @classmethod
    def _clean_dir(cls, v: str) -> str:
        return _strip_required(v)


class MediaLicenseUpdate(BaseModel):
    license_status: LicenseStatus
    license_holder: str | None = Field(default=None, max_length=120)
    license_expires_at: str | None = Field(default=None, max_length=64)


class MediaFileRead(BaseModel):
    id: str
    sha256: str
    original_name: str
    storage_mode: StorageModeLiteral
    abs_path: str
    mime_type: str
    size_bytes: int
    duration_ms: int | None
    width: int | None
    height: int | None
    fps: float | None
    license_status: LicenseStatus
    license_holder: str | None
    license_expires_at: str | None
    metadata: dict[str, Any]
    has_thumbnail: bool
    stream_url: str
    thumbnail_url: str | None
    download_url: str
    created_at: str

    @classmethod
    def from_orm_obj(cls, obj: Any) -> MediaFileRead:
        meta = _parse_json_dict(obj.metadata_json)
        has_thumb = bool(meta.get("has_thumbnail"))
        return cls(
            id=obj.id,
            sha256=obj.sha256,
            original_name=obj.original_name,
            storage_mode=obj.storage_mode,
            abs_path=obj.abs_path,
            mime_type=obj.mime_type,
            size_bytes=obj.size_bytes,
            duration_ms=obj.duration_ms,
            width=obj.width,
            height=obj.height,
            fps=obj.fps,
            license_status=obj.license_status,
            license_holder=obj.license_holder,
            license_expires_at=obj.license_expires_at,
            metadata=meta,
            has_thumbnail=has_thumb,
            stream_url=f"/api/v1/media/{obj.id}/stream",
            thumbnail_url=f"/api/v1/media/{obj.id}/thumbnail" if has_thumb else None,
            download_url=f"/api/v1/media/{obj.id}/download",
            created_at=obj.created_at,
        )


class MediaIngestResponse(BaseModel):
    media: MediaFileRead
    deduplicated: bool


class MediaDirectoryMountResponse(BaseModel):
    directory: str
    mounted_count: int
    newly_mounted_count: int = 0
    deduplicated_count: int
    skipped_count: int
    failed_count: int
    skipped_files: list[str]
    failed_files: list[dict[str, str]]
    items: list[MediaFileRead]


class MediaDeleteResponse(BaseModel):
    deleted_id: str
    storage_mode: StorageModeLiteral
    physical_file_deleted: bool


# ---------------------------------------------------------------------------
# Async Jobs & SSE Queue（持久化异步任务与 4080 显存单并发调度）
# ---------------------------------------------------------------------------
JobStatusLiteral = Literal["queued", "running", "succeeded", "failed", "cancelled"]


class JobCreate(BaseModel):
    job_type: str = Field(..., min_length=1, max_length=60)
    project_id: str | None = None
    requires_local_gpu: bool = False
    max_retries: int | None = Field(default=None, ge=0, le=5)
    payload: dict[str, Any] = Field(default_factory=dict)

    @field_validator("job_type")
    @classmethod
    def _clean_job_type(cls, v: str) -> str:
        return _strip_required(v)


class JobRead(BaseModel):
    id: str
    project_id: str | None
    job_type: str
    requires_local_gpu: bool
    status: JobStatusLiteral
    progress_pct: int
    payload: dict[str, Any]
    result: dict[str, Any] | None
    error_message: str | None
    retry_count: int
    events_url: str
    created_at: str
    updated_at: str

    @classmethod
    def from_orm_obj(cls, obj: Any) -> JobRead:
        return cls(
            id=obj.id,
            project_id=obj.project_id,
            job_type=obj.job_type,
            requires_local_gpu=bool(obj.requires_local_gpu),
            status=obj.status,
            progress_pct=obj.progress_pct,
            payload=_parse_json_dict(obj.payload_json),
            result=_parse_json_dict(obj.result_json) if obj.result_json else None,
            error_message=obj.error_message,
            retry_count=obj.retry_count,
            events_url=f"/api/v1/jobs/{obj.id}/events",
            created_at=obj.created_at,
            updated_at=obj.updated_at,
        )


class JobQueueStatusRead(BaseModel):
    running: bool
    cpu_concurrency_limit: int
    gpu_concurrency_limit: int
    active_gpu_job_id: str | None
    gpu_peak_concurrency_observed: int
    active_task_count: int
    recovered_on_startup: int
    queued_gpu: int
    queued_cpu: int
    counts_by_status: dict[str, int]
    registered_job_types: list[str]
