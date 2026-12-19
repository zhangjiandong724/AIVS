from __future__ import annotations

from pathlib import Path

import pytest
from alembic import command
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.database import DatabaseManager
from app.models.domain import (
    BibleAsset,
    CostLedger,
    MediaFile,
    PlanVersion,
    Project,
    ReviewComment,
    Shot,
    utc_now_iso,
)
from tests.conftest import make_alembic_config

EXPECTED_11_TABLES = sorted(
    [
        "series",
        "projects",
        "media_files",
        "bible_assets",
        "plan_versions",
        "shots",
        "shot_takes",
        "jobs",
        "cost_ledger",
        "client_orders",
        "review_comments",
    ]
)


def test_alembic_upgrade_downgrade_roundtrip_and_wal(tmp_path: Path) -> None:
    storage = tmp_path / "rt_storage"
    db_url = f"sqlite:///{(storage / 'roundtrip.db').as_posix()}"
    settings = Settings(storage_dir=storage, database_url=db_url)
    settings.ensure_storage_layout()
    cfg = make_alembic_config(db_url)

    # 1. Upgrade to head
    command.upgrade(cfg, "head")
    mgr = DatabaseManager(settings)
    try:
        info = mgr.inspect_sqlite_pragmas()
        assert info["journal_mode"] == "wal"
        assert info["foreign_keys"] is True
        assert info["busy_timeout_ms"] == 5000
        assert info["alembic_revision"] == "20261219_0001"
        assert info["domain_table_count"] == 11
        assert info["domain_tables"] == EXPECTED_11_TABLES
    finally:
        mgr.dispose()

    # 2. Downgrade cleanly to base
    command.downgrade(cfg, "base")
    mgr = DatabaseManager(settings)
    try:
        info_down = mgr.inspect_sqlite_pragmas()
        assert info_down["domain_table_count"] == 0
    finally:
        mgr.dispose()

    # 3. Re-upgrade cleanly to head
    command.upgrade(cfg, "head")
    mgr = DatabaseManager(settings)
    try:
        info_up = mgr.inspect_sqlite_pragmas()
        assert info_up["domain_table_count"] == 11
        assert info_up["alembic_revision"] == "20261219_0001"
    finally:
        mgr.dispose()


def test_red_team_db_check_constraints_and_cascade(db_session: Session) -> None:
    now = utc_now_iso()

    # NEG-1: Reject illegal blueprint_type directly at SQLite layer
    with pytest.raises(IntegrityError):
        db_session.execute(
            text(
                "INSERT INTO projects (id,title,blueprint_type,intake_source,goal,brief_text,created_at,updated_at) "
                "VALUES ('bad-p','测试','invalid_bp','idea','sale','brief',:n,:n)"
            ),
            {"n": now},
        )
        db_session.commit()
    db_session.rollback()

    # Create valid project + plan version
    proj = Project(
        title="高端精华液商业广告",
        blueprint_type="product_ad",
        intake_source="自有素材",
        goal="品牌宣传",
        brief_text="60秒高精产品大片",
        created_at=now,
        updated_at=now,
    )
    db_session.add(proj)
    db_session.flush()

    pv = PlanVersion(
        project_id=proj.id,
        version_no=1,
        directions_json="[]",
        script_text="测试脚本",
        created_at=now,
    )
    db_session.add(pv)
    db_session.flush()

    # NEG-2: Reject V1-style 18000ms monster shot
    with pytest.raises(IntegrityError):
        db_session.add(
            Shot(
                plan_version_id=pv.id,
                order_index=0,
                beat_label="开场",
                start_ms=0,
                duration_ms=18000,
                shot_size="特写",
                camera_motion="缓推",
                visual_desc="过长单镜",
            )
        )
        db_session.commit()
    db_session.rollback()

    # Re-create project cleanly for remaining negative checks
    proj = Project(
        title="高端精华液商业广告",
        blueprint_type="product_ad",
        intake_source="自有素材",
        goal="品牌宣传",
        brief_text="60秒高精产品大片",
        created_at=now,
        updated_at=now,
    )
    db_session.add(proj)
    db_session.commit()

    # NEG-3: Reject orphan bible_asset with neither project_id nor series_id
    with pytest.raises(IntegrityError):
        db_session.add(
            BibleAsset(
                asset_type="product",
                name="孤儿资产",
                canonical_prompt="测试",
                created_at=now,
                updated_at=now,
            )
        )
        db_session.commit()
    db_session.rollback()

    # NEG-4: Reject invalid media license_status
    with pytest.raises(IntegrityError):
        db_session.add(
            MediaFile(
                sha256="a" * 64,
                original_name="x.mp4",
                storage_mode="cas_copy",
                abs_path="/tmp/x.mp4",
                mime_type="video/mp4",
                size_bytes=1024,
                license_status="pirated",
                created_at=now,
            )
        )
        db_session.commit()
    db_session.rollback()

    # NEG-5: Reject out-of-range review coordinate (> 1.0)
    with pytest.raises(IntegrityError):
        db_session.add(
            ReviewComment(
                project_id=proj.id,
                milestone="animatic",
                timestamp_ms=4200,
                coord_x_norm=1.5,
                coord_y_norm=0.5,
                author_name="张总",
                comment_text="越界坐标测试",
                created_at=now,
            )
        )
        db_session.commit()
    db_session.rollback()

    # Positive CASCADE check: deleting project cascades bible_assets & cost_ledger
    asset = BibleAsset(
        project_id=proj.id,
        asset_type="product",
        name="金瓶精华主视觉",
        canonical_prompt="琥珀玻璃瓶身",
        created_at=now,
        updated_at=now,
    )
    cost = CostLedger(
        project_id=proj.id,
        stage="INTAKE",
        adapter_type="llm",
        provider="gemini",
        model_name="gemini-2.5-pro",
        usage_units=1200,
        unit_name="tokens",
        amount_cny=0.18,
        created_at=now,
    )
    db_session.add_all([asset, cost])
    db_session.commit()
    asset_id, cost_id = asset.id, cost.id

    db_session.delete(proj)
    db_session.commit()
    db_session.expire_all()

    assert db_session.get(BibleAsset, asset_id) is None
    assert db_session.get(CostLedger, cost_id) is None
    assert db_session.execute(text("SELECT COUNT(*) FROM bible_assets")).scalar_one() == 0
    assert db_session.execute(text("SELECT COUNT(*) FROM cost_ledger")).scalar_one() == 0
