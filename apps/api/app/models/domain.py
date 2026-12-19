from __future__ import annotations

from datetime import datetime, timezone
from uuid import uuid4

from sqlalchemy import (
    CheckConstraint,
    Float,
    ForeignKey,
    Index,
    Integer,
    Text,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


def utc_now_iso() -> str:
    """统一使用带毫秒的 UTC ISO-8601 时间戳（严格字典序可比较）。"""
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def new_uuid() -> str:
    return str(uuid4())


class Base(DeclarativeBase):
    """AIVS 2.0 声明式 ORM 基类。"""


class Series(Base):
    """1. 剧集/系列容器（支撑短剧连载与品牌月度商业栏目）。"""

    __tablename__ = "series"
    __table_args__ = (
        CheckConstraint(
            "blueprint_type IN ('product_ad','talking_head','short_drama','viral_ab')",
            name="ck_series_blueprint_type",
        ),
    )

    id: Mapped[str] = mapped_column(Text, primary_key=True, default=new_uuid)
    title: Mapped[str] = mapped_column(Text, nullable=False)
    blueprint_type: Mapped[str] = mapped_column(Text, nullable=False)
    world_bible_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}")
    created_at: Mapped[str] = mapped_column(Text, nullable=False, default=utc_now_iso)
    updated_at: Mapped[str] = mapped_column(Text, nullable=False, default=utc_now_iso, onupdate=utc_now_iso)


class Project(Base):
    """2. 核心制片项目（状态机强约束 + Animatic 锁定门禁 + 预算红线）。"""

    __tablename__ = "projects"
    __table_args__ = (
        CheckConstraint(
            "blueprint_type IN ('product_ad','talking_head','short_drama','viral_ab')",
            name="ck_projects_blueprint_type",
        ),
        CheckConstraint(
            "stage IN ('INTAKE','BIBLE_LOCKED','SCRIPT_APPROVED','AUDIO_LOCKED',"
            "'ANIMATIC_REVIEW','SHOT_PRODUCTION','POST_COMPOSE','QC_GATE','CLIENT_DELIVERY','ARCHIVED')",
            name="ck_projects_stage",
        ),
        CheckConstraint("target_duration_ms > 0", name="ck_projects_target_duration_pos"),
        CheckConstraint("budget_cap_cny >= 0", name="ck_projects_budget_cap_nonneg"),
        CheckConstraint("animatic_locked IN (0, 1)", name="ck_projects_animatic_locked_bool"),
        CheckConstraint("max_free_revisions >= 0", name="ck_projects_max_revisions_nonneg"),
        CheckConstraint("revision_count >= 0", name="ck_projects_revision_count_nonneg"),
        Index("idx_projects_stage_updated", "stage", "updated_at"),
        Index("idx_projects_series", "series_id"),
    )

    id: Mapped[str] = mapped_column(Text, primary_key=True, default=new_uuid)
    series_id: Mapped[str | None] = mapped_column(
        Text, ForeignKey("series.id", ondelete="SET NULL"), nullable=True
    )
    episode_no: Mapped[int | None] = mapped_column(Integer, nullable=True)
    title: Mapped[str] = mapped_column(Text, nullable=False)
    blueprint_type: Mapped[str] = mapped_column(Text, nullable=False)
    intake_source: Mapped[str] = mapped_column(Text, nullable=False)
    target_platform: Mapped[str] = mapped_column(Text, nullable=False, default="douyin")
    aspect_ratio: Mapped[str] = mapped_column(Text, nullable=False, default="9:16")
    target_duration_ms: Mapped[int] = mapped_column(Integer, nullable=False, default=60000)
    goal: Mapped[str] = mapped_column(Text, nullable=False)
    brief_text: Mapped[str] = mapped_column(Text, nullable=False)
    stage: Mapped[str] = mapped_column(Text, nullable=False, default="INTAKE")
    animatic_locked: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    budget_cap_cny: Mapped[float] = mapped_column(Float, nullable=False, default=150.0)
    max_free_revisions: Mapped[int] = mapped_column(Integer, nullable=False, default=2)
    revision_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    active_plan_version_id: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[str] = mapped_column(Text, nullable=False, default=utc_now_iso)
    updated_at: Mapped[str] = mapped_column(Text, nullable=False, default=utc_now_iso, onupdate=utc_now_iso)


class MediaFile(Base):
    """3. 本地零拷贝/CAS 媒体文件与物理版权门禁台账。"""

    __tablename__ = "media_files"
    __table_args__ = (
        CheckConstraint(
            "storage_mode IN ('cas_copy','local_mount','generated')",
            name="ck_media_storage_mode",
        ),
        CheckConstraint(
            "license_status IN ('owned','client_authorized','commercial_purchased','cc0','unverified')",
            name="ck_media_license_status",
        ),
        CheckConstraint("size_bytes >= 0", name="ck_media_size_nonneg"),
        Index("idx_media_sha256", "sha256"),
        Index("idx_media_license", "license_status"),
    )

    id: Mapped[str] = mapped_column(Text, primary_key=True, default=new_uuid)
    sha256: Mapped[str] = mapped_column(Text, nullable=False)
    original_name: Mapped[str] = mapped_column(Text, nullable=False)
    storage_mode: Mapped[str] = mapped_column(Text, nullable=False)
    abs_path: Mapped[str] = mapped_column(Text, nullable=False)
    mime_type: Mapped[str] = mapped_column(Text, nullable=False)
    size_bytes: Mapped[int] = mapped_column(Integer, nullable=False)
    duration_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    width: Mapped[int | None] = mapped_column(Integer, nullable=True)
    height: Mapped[int | None] = mapped_column(Integer, nullable=True)
    fps: Mapped[float | None] = mapped_column(Float, nullable=True)
    license_status: Mapped[str] = mapped_column(Text, nullable=False, default="unverified")
    license_holder: Mapped[str | None] = mapped_column(Text, nullable=True)
    license_expires_at: Mapped[str | None] = mapped_column(Text, nullable=True)
    metadata_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}")
    created_at: Mapped[str] = mapped_column(Text, nullable=False, default=utc_now_iso)


class BibleAsset(Base):
    """4. 视觉与声音圣经资产（产品多角度锚定/品牌VI/角色/场景/声纹/LUT）。"""

    __tablename__ = "bible_assets"
    __table_args__ = (
        CheckConstraint(
            "asset_type IN ('character','product','scene','voice','style_lut','brand_kit')",
            name="ck_bible_asset_type",
        ),
        CheckConstraint("locked IN (0, 1)", name="ck_bible_locked_bool"),
        CheckConstraint(
            "series_id IS NOT NULL OR project_id IS NOT NULL",
            name="ck_bible_owner_present",
        ),
        Index("idx_bible_project_type", "project_id", "asset_type"),
        Index("idx_bible_series_type", "series_id", "asset_type"),
    )

    id: Mapped[str] = mapped_column(Text, primary_key=True, default=new_uuid)
    series_id: Mapped[str | None] = mapped_column(
        Text, ForeignKey("series.id", ondelete="CASCADE"), nullable=True
    )
    project_id: Mapped[str | None] = mapped_column(
        Text, ForeignKey("projects.id", ondelete="CASCADE"), nullable=True
    )
    asset_type: Mapped[str] = mapped_column(Text, nullable=False)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    canonical_prompt: Mapped[str] = mapped_column(Text, nullable=False)
    anchor_media_ids_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    voice_profile_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}")
    ocr_required_texts_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    locked: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    created_at: Mapped[str] = mapped_column(Text, nullable=False, default=utc_now_iso)
    updated_at: Mapped[str] = mapped_column(Text, nullable=False, default=utc_now_iso, onupdate=utc_now_iso)


class PlanVersion(Base):
    """5. 不可变策划与脚本版本快照（支持一键回滚）。"""

    __tablename__ = "plan_versions"
    __table_args__ = (
        CheckConstraint("version_no >= 1", name="ck_plan_version_no_pos"),
        Index("idx_plan_versions_project", "project_id", "version_no"),
    )

    id: Mapped[str] = mapped_column(Text, primary_key=True, default=new_uuid)
    project_id: Mapped[str] = mapped_column(
        Text, ForeignKey("projects.id", ondelete="CASCADE"), nullable=False
    )
    version_no: Mapped[int] = mapped_column(Integer, nullable=False)
    direction_index: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    directions_json: Mapped[str] = mapped_column(Text, nullable=False)
    script_text: Mapped[str] = mapped_column(Text, nullable=False)
    ad_law_warnings_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    audio_master_media_id: Mapped[str | None] = mapped_column(
        Text, ForeignKey("media_files.id", ondelete="SET NULL"), nullable=True
    )
    whisper_alignment_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_by: Mapped[str] = mapped_column(Text, nullable=False, default="agent")
    created_at: Mapped[str] = mapped_column(Text, nullable=False, default=utc_now_iso)


class Shot(Base):
    """6. 原子镜头表（受毫秒级音频对齐与 500-10000ms 物理时长约束，可自由增删排序）。"""

    __tablename__ = "shots"
    __table_args__ = (
        CheckConstraint("order_index >= 0", name="ck_shots_order_nonneg"),
        CheckConstraint("start_ms >= 0", name="ck_shots_start_nonneg"),
        CheckConstraint("duration_ms BETWEEN 500 AND 10000", name="ck_shots_duration_range"),
        CheckConstraint("qc_status IN ('pending','passed','failed')", name="ck_shots_qc_status"),
        Index("idx_shots_plan_order", "plan_version_id", "order_index"),
    )

    id: Mapped[str] = mapped_column(Text, primary_key=True, default=new_uuid)
    plan_version_id: Mapped[str] = mapped_column(
        Text, ForeignKey("plan_versions.id", ondelete="CASCADE"), nullable=False
    )
    order_index: Mapped[int] = mapped_column(Integer, nullable=False)
    beat_label: Mapped[str] = mapped_column(Text, nullable=False)
    start_ms: Mapped[int] = mapped_column(Integer, nullable=False)
    duration_ms: Mapped[int] = mapped_column(Integer, nullable=False)
    shot_size: Mapped[str] = mapped_column(Text, nullable=False)
    camera_motion: Mapped[str] = mapped_column(Text, nullable=False)
    visual_desc: Mapped[str] = mapped_column(Text, nullable=False)
    narration_text: Mapped[str] = mapped_column(Text, nullable=False, default="")
    bible_asset_ids_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    model_prompts_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}")
    lint_warnings_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    keyframe_media_id: Mapped[str | None] = mapped_column(
        Text, ForeignKey("media_files.id", ondelete="SET NULL"), nullable=True
    )
    endframe_media_id: Mapped[str | None] = mapped_column(
        Text, ForeignKey("media_files.id", ondelete="SET NULL"), nullable=True
    )
    selected_take_id: Mapped[str | None] = mapped_column(Text, nullable=True)
    qc_status: Mapped[str] = mapped_column(Text, nullable=False, default="pending")
    qc_report_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}")


class ShotTake(Base):
    """7. 单镜头 Multi-Take 抽卡候选池（追踪废片损耗与 4080 升格链路）。"""

    __tablename__ = "shot_takes"
    __table_args__ = (
        CheckConstraint("take_no >= 1", name="ck_shot_takes_no_pos"),
        CheckConstraint("tier IN ('draft_720p','standard_1080p','hero_4k')", name="ck_shot_takes_tier"),
        CheckConstraint("cost_cny >= 0", name="ck_shot_takes_cost_nonneg"),
        CheckConstraint("is_selected IN (0, 1)", name="ck_shot_takes_selected_bool"),
        CheckConstraint("is_wasted IN (0, 1)", name="ck_shot_takes_wasted_bool"),
        Index("idx_shot_takes_shot", "shot_id", "take_no"),
    )

    id: Mapped[str] = mapped_column(Text, primary_key=True, default=new_uuid)
    shot_id: Mapped[str] = mapped_column(
        Text, ForeignKey("shots.id", ondelete="CASCADE"), nullable=False
    )
    take_no: Mapped[int] = mapped_column(Integer, nullable=False)
    provider: Mapped[str] = mapped_column(Text, nullable=False)
    model_name: Mapped[str] = mapped_column(Text, nullable=False)
    tier: Mapped[str] = mapped_column(Text, nullable=False)
    seed: Mapped[int | None] = mapped_column(Integer, nullable=True)
    raw_media_id: Mapped[str | None] = mapped_column(
        Text, ForeignKey("media_files.id", ondelete="SET NULL"), nullable=True
    )
    upscaled_media_id: Mapped[str | None] = mapped_column(
        Text, ForeignKey("media_files.id", ondelete="SET NULL"), nullable=True
    )
    consistency_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    cost_cny: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    is_selected: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    is_wasted: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    created_at: Mapped[str] = mapped_column(Text, nullable=False, default=utc_now_iso)


class Job(Base):
    """8. 持久化异步任务与 RTX 4080 显存调度队列。"""

    __tablename__ = "jobs"
    __table_args__ = (
        CheckConstraint("requires_local_gpu IN (0, 1)", name="ck_jobs_gpu_bool"),
        CheckConstraint(
            "status IN ('queued','running','succeeded','failed','cancelled')",
            name="ck_jobs_status",
        ),
        CheckConstraint("progress_pct BETWEEN 0 AND 100", name="ck_jobs_progress_range"),
        CheckConstraint("retry_count >= 0", name="ck_jobs_retry_nonneg"),
        Index("idx_jobs_status_gpu_created", "status", "requires_local_gpu", "created_at"),
        Index("idx_jobs_project", "project_id"),
    )

    id: Mapped[str] = mapped_column(Text, primary_key=True, default=new_uuid)
    project_id: Mapped[str | None] = mapped_column(
        Text, ForeignKey("projects.id", ondelete="CASCADE"), nullable=True
    )
    job_type: Mapped[str] = mapped_column(Text, nullable=False)
    requires_local_gpu: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    status: Mapped[str] = mapped_column(Text, nullable=False, default="queued")
    progress_pct: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    payload_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}")
    result_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    retry_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    created_at: Mapped[str] = mapped_column(Text, nullable=False, default=utc_now_iso)
    updated_at: Mapped[str] = mapped_column(Text, nullable=False, default=utc_now_iso, onupdate=utc_now_iso)


class CostLedger(Base):
    """9. 全自动实时算力账本（预算熔断与毛利核算唯一真实来源）。"""

    __tablename__ = "cost_ledger"
    __table_args__ = (
        CheckConstraint(
            "adapter_type IN ('llm','vision','image','video','tts','sfx','bgm','manual')",
            name="ck_cost_adapter_type",
        ),
        CheckConstraint("usage_units >= 0", name="ck_cost_usage_nonneg"),
        CheckConstraint("amount_cny >= 0", name="ck_cost_amount_nonneg"),
        CheckConstraint("is_retry IN (0, 1)", name="ck_cost_retry_bool"),
        Index("idx_cost_project_created", "project_id", "created_at"),
    )

    id: Mapped[str] = mapped_column(Text, primary_key=True, default=new_uuid)
    project_id: Mapped[str] = mapped_column(
        Text, ForeignKey("projects.id", ondelete="CASCADE"), nullable=False
    )
    job_id: Mapped[str | None] = mapped_column(
        Text, ForeignKey("jobs.id", ondelete="SET NULL"), nullable=True
    )
    stage: Mapped[str] = mapped_column(Text, nullable=False)
    adapter_type: Mapped[str] = mapped_column(Text, nullable=False)
    provider: Mapped[str] = mapped_column(Text, nullable=False)
    model_name: Mapped[str] = mapped_column(Text, nullable=False)
    usage_units: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    unit_name: Mapped[str] = mapped_column(Text, nullable=False)
    amount_cny: Mapped[float] = mapped_column(Float, nullable=False)
    is_retry: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    created_at: Mapped[str] = mapped_column(Text, nullable=False, default=utc_now_iso)


class ClientOrder(Base):
    """10. 商业客户订单与报价毛利绑定表。"""

    __tablename__ = "client_orders"
    __table_args__ = (
        CheckConstraint("quote_cny >= 0", name="ck_orders_quote_nonneg"),
        CheckConstraint("deposit_cny >= 0", name="ck_orders_deposit_nonneg"),
        CheckConstraint(
            "status IN ('pending','deposit_paid','in_production','reviewing','settled','cancelled')",
            name="ck_orders_status",
        ),
        Index("idx_orders_project", "project_id"),
    )

    id: Mapped[str] = mapped_column(Text, primary_key=True, default=new_uuid)
    project_id: Mapped[str] = mapped_column(
        Text, ForeignKey("projects.id", ondelete="CASCADE"), nullable=False
    )
    client_name: Mapped[str] = mapped_column(Text, nullable=False)
    quote_cny: Mapped[float] = mapped_column(Float, nullable=False)
    deposit_cny: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    status: Mapped[str] = mapped_column(Text, nullable=False, default="pending")
    review_token: Mapped[str | None] = mapped_column(Text, unique=True, nullable=True)
    created_at: Mapped[str] = mapped_column(Text, nullable=False, default=utc_now_iso)
    updated_at: Mapped[str] = mapped_column(Text, nullable=False, default=utc_now_iso, onupdate=utc_now_iso)


class ReviewComment(Base):
    """11. 外部客户帧级打点审片批注表（Lightweight Frame.io 数据基座）。"""

    __tablename__ = "review_comments"
    __table_args__ = (
        CheckConstraint(
            "milestone IN ('animatic','rough_cut','final_cut')",
            name="ck_reviews_milestone",
        ),
        CheckConstraint("timestamp_ms >= 0", name="ck_reviews_timestamp_nonneg"),
        CheckConstraint(
            "coord_x_norm IS NULL OR (coord_x_norm >= 0.0 AND coord_x_norm <= 1.0)",
            name="ck_reviews_x_norm",
        ),
        CheckConstraint(
            "coord_y_norm IS NULL OR (coord_y_norm >= 0.0 AND coord_y_norm <= 1.0)",
            name="ck_reviews_y_norm",
        ),
        CheckConstraint("resolved IN (0, 1)", name="ck_reviews_resolved_bool"),
        Index("idx_reviews_project_ts", "project_id", "milestone", "timestamp_ms"),
    )

    id: Mapped[str] = mapped_column(Text, primary_key=True, default=new_uuid)
    project_id: Mapped[str] = mapped_column(
        Text, ForeignKey("projects.id", ondelete="CASCADE"), nullable=False
    )
    shot_id: Mapped[str | None] = mapped_column(
        Text, ForeignKey("shots.id", ondelete="SET NULL"), nullable=True
    )
    milestone: Mapped[str] = mapped_column(Text, nullable=False)
    timestamp_ms: Mapped[int] = mapped_column(Integer, nullable=False)
    coord_x_norm: Mapped[float | None] = mapped_column(Float, nullable=True)
    coord_y_norm: Mapped[float | None] = mapped_column(Float, nullable=True)
    author_name: Mapped[str] = mapped_column(Text, nullable=False)
    comment_text: Mapped[str] = mapped_column(Text, nullable=False)
    resolved: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    created_at: Mapped[str] = mapped_column(Text, nullable=False, default=utc_now_iso)
