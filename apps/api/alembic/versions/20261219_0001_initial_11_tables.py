"""Initial AIVS 2.0 11-table industrial schema.

Revision ID: 20261219_0001
Revises:
Create Date: 2026-12-19 06:45:00
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa

revision = "20261219_0001"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    # 1. series
    op.create_table(
        "series",
        sa.Column("id", sa.Text(), primary_key=True),
        sa.Column("title", sa.Text(), nullable=False),
        sa.Column("blueprint_type", sa.Text(), nullable=False),
        sa.Column("world_bible_json", sa.Text(), nullable=False, server_default="{}"),
        sa.Column("created_at", sa.Text(), nullable=False),
        sa.Column("updated_at", sa.Text(), nullable=False),
        sa.CheckConstraint(
            "blueprint_type IN ('product_ad','talking_head','short_drama','viral_ab')",
            name="ck_series_blueprint_type",
        ),
    )

    # 2. projects
    op.create_table(
        "projects",
        sa.Column("id", sa.Text(), primary_key=True),
        sa.Column("series_id", sa.Text(), sa.ForeignKey("series.id", ondelete="SET NULL"), nullable=True),
        sa.Column("episode_no", sa.Integer(), nullable=True),
        sa.Column("title", sa.Text(), nullable=False),
        sa.Column("blueprint_type", sa.Text(), nullable=False),
        sa.Column("intake_source", sa.Text(), nullable=False),
        sa.Column("target_platform", sa.Text(), nullable=False, server_default="douyin"),
        sa.Column("aspect_ratio", sa.Text(), nullable=False, server_default="9:16"),
        sa.Column("target_duration_ms", sa.Integer(), nullable=False, server_default="60000"),
        sa.Column("goal", sa.Text(), nullable=False),
        sa.Column("brief_text", sa.Text(), nullable=False),
        sa.Column("stage", sa.Text(), nullable=False, server_default="INTAKE"),
        sa.Column("animatic_locked", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("budget_cap_cny", sa.Float(), nullable=False, server_default="150.0"),
        sa.Column("max_free_revisions", sa.Integer(), nullable=False, server_default="2"),
        sa.Column("revision_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("active_plan_version_id", sa.Text(), nullable=True),
        sa.Column("created_at", sa.Text(), nullable=False),
        sa.Column("updated_at", sa.Text(), nullable=False),
        sa.CheckConstraint(
            "blueprint_type IN ('product_ad','talking_head','short_drama','viral_ab')",
            name="ck_projects_blueprint_type",
        ),
        sa.CheckConstraint(
            "stage IN ('INTAKE','BIBLE_LOCKED','SCRIPT_APPROVED','AUDIO_LOCKED',"
            "'ANIMATIC_REVIEW','SHOT_PRODUCTION','POST_COMPOSE','QC_GATE','CLIENT_DELIVERY','ARCHIVED')",
            name="ck_projects_stage",
        ),
        sa.CheckConstraint("target_duration_ms > 0", name="ck_projects_target_duration_pos"),
        sa.CheckConstraint("budget_cap_cny >= 0", name="ck_projects_budget_cap_nonneg"),
        sa.CheckConstraint("animatic_locked IN (0, 1)", name="ck_projects_animatic_locked_bool"),
        sa.CheckConstraint("max_free_revisions >= 0", name="ck_projects_max_revisions_nonneg"),
        sa.CheckConstraint("revision_count >= 0", name="ck_projects_revision_count_nonneg"),
    )
    op.create_index("idx_projects_stage_updated", "projects", ["stage", "updated_at"])
    op.create_index("idx_projects_series", "projects", ["series_id"])

    # 3. media_files
    op.create_table(
        "media_files",
        sa.Column("id", sa.Text(), primary_key=True),
        sa.Column("sha256", sa.Text(), nullable=False),
        sa.Column("original_name", sa.Text(), nullable=False),
        sa.Column("storage_mode", sa.Text(), nullable=False),
        sa.Column("abs_path", sa.Text(), nullable=False),
        sa.Column("mime_type", sa.Text(), nullable=False),
        sa.Column("size_bytes", sa.Integer(), nullable=False),
        sa.Column("duration_ms", sa.Integer(), nullable=True),
        sa.Column("width", sa.Integer(), nullable=True),
        sa.Column("height", sa.Integer(), nullable=True),
        sa.Column("fps", sa.Float(), nullable=True),
        sa.Column("license_status", sa.Text(), nullable=False, server_default="unverified"),
        sa.Column("license_holder", sa.Text(), nullable=True),
        sa.Column("license_expires_at", sa.Text(), nullable=True),
        sa.Column("metadata_json", sa.Text(), nullable=False, server_default="{}"),
        sa.Column("created_at", sa.Text(), nullable=False),
        sa.CheckConstraint(
            "storage_mode IN ('cas_copy','local_mount','generated')",
            name="ck_media_storage_mode",
        ),
        sa.CheckConstraint(
            "license_status IN ('owned','client_authorized','commercial_purchased','cc0','unverified')",
            name="ck_media_license_status",
        ),
        sa.CheckConstraint("size_bytes >= 0", name="ck_media_size_nonneg"),
    )
    op.create_index("idx_media_sha256", "media_files", ["sha256"])
    op.create_index("idx_media_license", "media_files", ["license_status"])

    # 4. bible_assets
    op.create_table(
        "bible_assets",
        sa.Column("id", sa.Text(), primary_key=True),
        sa.Column("series_id", sa.Text(), sa.ForeignKey("series.id", ondelete="CASCADE"), nullable=True),
        sa.Column("project_id", sa.Text(), sa.ForeignKey("projects.id", ondelete="CASCADE"), nullable=True),
        sa.Column("asset_type", sa.Text(), nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("canonical_prompt", sa.Text(), nullable=False),
        sa.Column("anchor_media_ids_json", sa.Text(), nullable=False, server_default="[]"),
        sa.Column("voice_profile_json", sa.Text(), nullable=False, server_default="{}"),
        sa.Column("ocr_required_texts_json", sa.Text(), nullable=False, server_default="[]"),
        sa.Column("locked", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("created_at", sa.Text(), nullable=False),
        sa.Column("updated_at", sa.Text(), nullable=False),
        sa.CheckConstraint(
            "asset_type IN ('character','product','scene','voice','style_lut','brand_kit')",
            name="ck_bible_asset_type",
        ),
        sa.CheckConstraint("locked IN (0, 1)", name="ck_bible_locked_bool"),
        sa.CheckConstraint(
            "series_id IS NOT NULL OR project_id IS NOT NULL",
            name="ck_bible_owner_present",
        ),
    )
    op.create_index("idx_bible_project_type", "bible_assets", ["project_id", "asset_type"])
    op.create_index("idx_bible_series_type", "bible_assets", ["series_id", "asset_type"])

    # 5. plan_versions
    op.create_table(
        "plan_versions",
        sa.Column("id", sa.Text(), primary_key=True),
        sa.Column("project_id", sa.Text(), sa.ForeignKey("projects.id", ondelete="CASCADE"), nullable=False),
        sa.Column("version_no", sa.Integer(), nullable=False),
        sa.Column("direction_index", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("directions_json", sa.Text(), nullable=False),
        sa.Column("script_text", sa.Text(), nullable=False),
        sa.Column("ad_law_warnings_json", sa.Text(), nullable=False, server_default="[]"),
        sa.Column("audio_master_media_id", sa.Text(), sa.ForeignKey("media_files.id", ondelete="SET NULL"), nullable=True),
        sa.Column("whisper_alignment_json", sa.Text(), nullable=True),
        sa.Column("created_by", sa.Text(), nullable=False, server_default="agent"),
        sa.Column("created_at", sa.Text(), nullable=False),
        sa.CheckConstraint("version_no >= 1", name="ck_plan_version_no_pos"),
    )
    op.create_index("idx_plan_versions_project", "plan_versions", ["project_id", "version_no"])

    # 6. shots
    op.create_table(
        "shots",
        sa.Column("id", sa.Text(), primary_key=True),
        sa.Column("plan_version_id", sa.Text(), sa.ForeignKey("plan_versions.id", ondelete="CASCADE"), nullable=False),
        sa.Column("order_index", sa.Integer(), nullable=False),
        sa.Column("beat_label", sa.Text(), nullable=False),
        sa.Column("start_ms", sa.Integer(), nullable=False),
        sa.Column("duration_ms", sa.Integer(), nullable=False),
        sa.Column("shot_size", sa.Text(), nullable=False),
        sa.Column("camera_motion", sa.Text(), nullable=False),
        sa.Column("visual_desc", sa.Text(), nullable=False),
        sa.Column("narration_text", sa.Text(), nullable=False, server_default=""),
        sa.Column("bible_asset_ids_json", sa.Text(), nullable=False, server_default="[]"),
        sa.Column("model_prompts_json", sa.Text(), nullable=False, server_default="{}"),
        sa.Column("lint_warnings_json", sa.Text(), nullable=False, server_default="[]"),
        sa.Column("keyframe_media_id", sa.Text(), sa.ForeignKey("media_files.id", ondelete="SET NULL"), nullable=True),
        sa.Column("endframe_media_id", sa.Text(), sa.ForeignKey("media_files.id", ondelete="SET NULL"), nullable=True),
        sa.Column("selected_take_id", sa.Text(), nullable=True),
        sa.Column("qc_status", sa.Text(), nullable=False, server_default="pending"),
        sa.Column("qc_report_json", sa.Text(), nullable=False, server_default="{}"),
        sa.CheckConstraint("order_index >= 0", name="ck_shots_order_nonneg"),
        sa.CheckConstraint("start_ms >= 0", name="ck_shots_start_nonneg"),
        sa.CheckConstraint("duration_ms BETWEEN 500 AND 10000", name="ck_shots_duration_range"),
        sa.CheckConstraint("qc_status IN ('pending','passed','failed')", name="ck_shots_qc_status"),
    )
    op.create_index("idx_shots_plan_order", "shots", ["plan_version_id", "order_index"])

    # 7. shot_takes
    op.create_table(
        "shot_takes",
        sa.Column("id", sa.Text(), primary_key=True),
        sa.Column("shot_id", sa.Text(), sa.ForeignKey("shots.id", ondelete="CASCADE"), nullable=False),
        sa.Column("take_no", sa.Integer(), nullable=False),
        sa.Column("provider", sa.Text(), nullable=False),
        sa.Column("model_name", sa.Text(), nullable=False),
        sa.Column("tier", sa.Text(), nullable=False),
        sa.Column("seed", sa.Integer(), nullable=True),
        sa.Column("raw_media_id", sa.Text(), sa.ForeignKey("media_files.id", ondelete="SET NULL"), nullable=True),
        sa.Column("upscaled_media_id", sa.Text(), sa.ForeignKey("media_files.id", ondelete="SET NULL"), nullable=True),
        sa.Column("consistency_score", sa.Float(), nullable=True),
        sa.Column("cost_cny", sa.Float(), nullable=False, server_default="0.0"),
        sa.Column("is_selected", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("is_wasted", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("created_at", sa.Text(), nullable=False),
        sa.CheckConstraint("take_no >= 1", name="ck_shot_takes_no_pos"),
        sa.CheckConstraint("tier IN ('draft_720p','standard_1080p','hero_4k')", name="ck_shot_takes_tier"),
        sa.CheckConstraint("cost_cny >= 0", name="ck_shot_takes_cost_nonneg"),
        sa.CheckConstraint("is_selected IN (0, 1)", name="ck_shot_takes_selected_bool"),
        sa.CheckConstraint("is_wasted IN (0, 1)", name="ck_shot_takes_wasted_bool"),
    )
    op.create_index("idx_shot_takes_shot", "shot_takes", ["shot_id", "take_no"])

    # 8. jobs
    op.create_table(
        "jobs",
        sa.Column("id", sa.Text(), primary_key=True),
        sa.Column("project_id", sa.Text(), sa.ForeignKey("projects.id", ondelete="CASCADE"), nullable=True),
        sa.Column("job_type", sa.Text(), nullable=False),
        sa.Column("requires_local_gpu", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("status", sa.Text(), nullable=False, server_default="queued"),
        sa.Column("progress_pct", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("payload_json", sa.Text(), nullable=False, server_default="{}"),
        sa.Column("result_json", sa.Text(), nullable=True),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("retry_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("created_at", sa.Text(), nullable=False),
        sa.Column("updated_at", sa.Text(), nullable=False),
        sa.CheckConstraint("requires_local_gpu IN (0, 1)", name="ck_jobs_gpu_bool"),
        sa.CheckConstraint(
            "status IN ('queued','running','succeeded','failed','cancelled')",
            name="ck_jobs_status",
        ),
        sa.CheckConstraint("progress_pct BETWEEN 0 AND 100", name="ck_jobs_progress_range"),
        sa.CheckConstraint("retry_count >= 0", name="ck_jobs_retry_nonneg"),
    )
    op.create_index("idx_jobs_status_gpu_created", "jobs", ["status", "requires_local_gpu", "created_at"])
    op.create_index("idx_jobs_project", "jobs", ["project_id"])

    # 9. cost_ledger
    op.create_table(
        "cost_ledger",
        sa.Column("id", sa.Text(), primary_key=True),
        sa.Column("project_id", sa.Text(), sa.ForeignKey("projects.id", ondelete="CASCADE"), nullable=False),
        sa.Column("job_id", sa.Text(), sa.ForeignKey("jobs.id", ondelete="SET NULL"), nullable=True),
        sa.Column("stage", sa.Text(), nullable=False),
        sa.Column("adapter_type", sa.Text(), nullable=False),
        sa.Column("provider", sa.Text(), nullable=False),
        sa.Column("model_name", sa.Text(), nullable=False),
        sa.Column("usage_units", sa.Float(), nullable=False, server_default="0.0"),
        sa.Column("unit_name", sa.Text(), nullable=False),
        sa.Column("amount_cny", sa.Float(), nullable=False),
        sa.Column("is_retry", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("created_at", sa.Text(), nullable=False),
        sa.CheckConstraint(
            "adapter_type IN ('llm','vision','image','video','tts','sfx','bgm','manual')",
            name="ck_cost_adapter_type",
        ),
        sa.CheckConstraint("usage_units >= 0", name="ck_cost_usage_nonneg"),
        sa.CheckConstraint("amount_cny >= 0", name="ck_cost_amount_nonneg"),
        sa.CheckConstraint("is_retry IN (0, 1)", name="ck_cost_retry_bool"),
    )
    op.create_index("idx_cost_project_created", "cost_ledger", ["project_id", "created_at"])

    # 10. client_orders
    op.create_table(
        "client_orders",
        sa.Column("id", sa.Text(), primary_key=True),
        sa.Column("project_id", sa.Text(), sa.ForeignKey("projects.id", ondelete="CASCADE"), nullable=False),
        sa.Column("client_name", sa.Text(), nullable=False),
        sa.Column("quote_cny", sa.Float(), nullable=False),
        sa.Column("deposit_cny", sa.Float(), nullable=False, server_default="0.0"),
        sa.Column("status", sa.Text(), nullable=False, server_default="pending"),
        sa.Column("review_token", sa.Text(), unique=True, nullable=True),
        sa.Column("created_at", sa.Text(), nullable=False),
        sa.Column("updated_at", sa.Text(), nullable=False),
        sa.CheckConstraint("quote_cny >= 0", name="ck_orders_quote_nonneg"),
        sa.CheckConstraint("deposit_cny >= 0", name="ck_orders_deposit_nonneg"),
        sa.CheckConstraint(
            "status IN ('pending','deposit_paid','in_production','reviewing','settled','cancelled')",
            name="ck_orders_status",
        ),
    )
    op.create_index("idx_orders_project", "client_orders", ["project_id"])

    # 11. review_comments
    op.create_table(
        "review_comments",
        sa.Column("id", sa.Text(), primary_key=True),
        sa.Column("project_id", sa.Text(), sa.ForeignKey("projects.id", ondelete="CASCADE"), nullable=False),
        sa.Column("shot_id", sa.Text(), sa.ForeignKey("shots.id", ondelete="SET NULL"), nullable=True),
        sa.Column("milestone", sa.Text(), nullable=False),
        sa.Column("timestamp_ms", sa.Integer(), nullable=False),
        sa.Column("coord_x_norm", sa.Float(), nullable=True),
        sa.Column("coord_y_norm", sa.Float(), nullable=True),
        sa.Column("author_name", sa.Text(), nullable=False),
        sa.Column("comment_text", sa.Text(), nullable=False),
        sa.Column("resolved", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("created_at", sa.Text(), nullable=False),
        sa.CheckConstraint(
            "milestone IN ('animatic','rough_cut','final_cut')",
            name="ck_reviews_milestone",
        ),
        sa.CheckConstraint("timestamp_ms >= 0", name="ck_reviews_timestamp_nonneg"),
        sa.CheckConstraint(
            "coord_x_norm IS NULL OR (coord_x_norm >= 0.0 AND coord_x_norm <= 1.0)",
            name="ck_reviews_x_norm",
        ),
        sa.CheckConstraint(
            "coord_y_norm IS NULL OR (coord_y_norm >= 0.0 AND coord_y_norm <= 1.0)",
            name="ck_reviews_y_norm",
        ),
        sa.CheckConstraint("resolved IN (0, 1)", name="ck_reviews_resolved_bool"),
    )
    op.create_index("idx_reviews_project_ts", "review_comments", ["project_id", "milestone", "timestamp_ms"])


def downgrade() -> None:
    op.drop_table("review_comments")
    op.drop_table("client_orders")
    op.drop_table("cost_ledger")
    op.drop_table("jobs")
    op.drop_table("shot_takes")
    op.drop_table("shots")
    op.drop_table("plan_versions")
    op.drop_table("bible_assets")
    op.drop_table("media_files")
    op.drop_table("projects")
    op.drop_table("series")
