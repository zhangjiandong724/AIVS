"""初始化本地商业接单联调样片（幂等执行，仅在数据库尚无项目时写入真实商业案例与可播 MP4/PNG）。"""
from __future__ import annotations

import json
import secrets
import subprocess
from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import func, select

from app.core.config import get_settings
from app.core.database import DatabaseManager
from app.core.media_ingest import mount_local_file
from app.core.media_probe import find_media_binary
from app.models.domain import BibleAsset, ClientOrder, CostLedger, Project, Series, utc_now_iso

API_ROOT = Path(__file__).resolve().parents[1]


def _ensure_sample_media(samples_dir: Path) -> tuple[Path, Path]:
    samples_dir.mkdir(parents=True, exist_ok=True)
    ffmpeg = find_media_binary("ffmpeg")
    assert ffmpeg is not None, "需要 ffmpeg 生成商业联调样片"

    video_path = samples_dir / "极光咖啡机_实拍产品主镜_1080p.mp4"
    if not video_path.is_file():
        subprocess.run(
            [
                ffmpeg,
                "-y",
                "-hide_banner",
                "-loglevel",
                "error",
                "-f",
                "lavfi",
                "-i",
                "testsrc2=size=1280x720:rate=30:duration=6",
                "-f",
                "lavfi",
                "-i",
                "sine=frequency=520:duration=6",
                "-c:v",
                "h264_nvenc",
                "-preset",
                "p2",
                "-b:v",
                "6M",
                "-pix_fmt",
                "yuv420p",
                "-c:a",
                "aac",
                "-movflags",
                "+faststart",
                str(video_path),
            ],
            check=True,
        )

    img_path = samples_dir / "AURORA_X1_产品白底锚定图.png"
    if not img_path.is_file():
        subprocess.run(
            [
                ffmpeg,
                "-y",
                "-hide_banner",
                "-loglevel",
                "error",
                "-f",
                "lavfi",
                "-i",
                "gradients=s=1080x1080:c0=0x1c1917:c1=0xd97706:x0=0:y0=0:x1=1080:y1=1080:d=1",
                "-frames:v",
                "1",
                str(img_path),
            ],
            check=True,
        )
    return video_path, img_path


def seed() -> None:
    settings = get_settings()
    settings.ensure_storage_layout()

    cfg = Config(str(API_ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(API_ROOT / "alembic"))
    cfg.set_main_option("sqlalchemy.url", settings.resolved_database_url)
    command.upgrade(cfg, "head")

    mgr = DatabaseManager(settings)
    try:
        with mgr.session_factory() as db:
            existing = db.execute(select(func.count(Project.id))).scalar_one()
            if existing > 0:
                print(f"SKIP_SEED: already has {existing} projects")
                return

            video_path, img_path = _ensure_sample_media(settings.resolved_storage_dir / "samples")
            m_video = mount_local_file(
                db,
                settings,
                str(video_path),
                license_status="client_authorized",
                license_holder="极光电器品牌方",
                license_expires_at="2028-12-31T00:00:00.000Z",
            ).media
            m_img = mount_local_file(
                db,
                settings,
                str(img_path),
                license_status="client_authorized",
                license_holder="极光电器品牌方",
                license_expires_at="2028-12-31T00:00:00.000Z",
            ).media

            now = utc_now_iso()
            series = Series(
                title="极光电器 · 2026 高端小家电商业片矩阵",
                blueprint_type="product_ad",
                world_bible_json=json.dumps(
                    {"brand_colors": ["#0C0D11", "#E5A952"], "tone": "暖琥珀拉丝金属工业质感"},
                    ensure_ascii=False,
                ),
                created_at=now,
                updated_at=now,
            )
            db.add(series)
            db.flush()

            p1 = Project(
                series_id=series.id,
                episode_no=1,
                title="极光旗舰咖啡机 AURORA X1 · 60 秒主推广告",
                blueprint_type="product_ad",
                intake_source="自有素材与实拍资料",
                target_platform="douyin",
                aspect_ratio="9:16",
                target_duration_ms=60000,
                goal="产品销售",
                brief_text="聚焦拉丝精钢磨豆结构与琥珀油脂萃取特写，全片严守产品机身零变形与 AURORA X1 铭牌零乱码。",
                stage="ANIMATIC_REVIEW",
                animatic_locked=0,
                budget_cap_cny=1500.0,
                max_free_revisions=2,
                revision_count=0,
                created_at=now,
                updated_at=now,
            )
            p2 = Project(
                title="星河智造 · 2026 企业品牌形象宣传片",
                blueprint_type="product_ad",
                intake_source="直接下达制片任务单",
                target_platform="wechat_channels",
                aspect_ratio="16:9",
                target_duration_ms=90000,
                goal="品牌宣传",
                brief_text="呈现高精度智能产线、研发中心与品牌片尾 Packshot，适配视频号横屏与展会大屏双规格。",
                stage="BIBLE_LOCKED",
                animatic_locked=0,
                budget_cap_cny=3000.0,
                max_free_revisions=2,
                revision_count=0,
                created_at=now,
                updated_at=now,
            )
            db.add_all([p1, p2])
            db.flush()

            db.add_all(
                [
                    BibleAsset(
                        project_id=p1.id,
                        asset_type="product",
                        name="AURORA X1 旗舰咖啡机主体",
                        canonical_prompt="哑光拉丝不锈钢机身，暖琥珀侧逆光勾勒萃取手柄，正面金属铭牌清晰无扭曲。",
                        anchor_media_ids_json=json.dumps([m_img.id, m_video.id]),
                        ocr_required_texts_json=json.dumps(["AURORA", "X1"], ensure_ascii=False),
                        locked=1,
                        created_at=now,
                        updated_at=now,
                    ),
                    BibleAsset(
                        project_id=p2.id,
                        asset_type="brand_kit",
                        name="星河智造企业 VI 规范",
                        canonical_prompt="深炭黑工业光影搭配科技蓝与暖钨丝灯对比，片尾定版星河智造标准白色图形与字标。",
                        anchor_media_ids_json="[]",
                        ocr_required_texts_json=json.dumps(["星河智造", "STARRIVER"], ensure_ascii=False),
                        locked=1,
                        created_at=now,
                        updated_at=now,
                    ),
                ]
            )

            db.add_all(
                [
                    ClientOrder(
                        project_id=p1.id,
                        client_name="极光电器科技有限公司",
                        quote_cny=6000.0,
                        deposit_cny=3000.0,
                        status="in_production",
                        review_token=secrets.token_urlsafe(18),
                        created_at=now,
                        updated_at=now,
                    ),
                    ClientOrder(
                        project_id=p2.id,
                        client_name="星河智能制造集团",
                        quote_cny=12000.0,
                        deposit_cny=6000.0,
                        status="deposit_paid",
                        review_token=secrets.token_urlsafe(18),
                        created_at=now,
                        updated_at=now,
                    ),
                ]
            )

            db.add_all(
                [
                    CostLedger(
                        project_id=p1.id,
                        stage="SCRIPT_APPROVED",
                        adapter_type="llm",
                        provider="gemini",
                        model_name="gemini-2.5-pro",
                        usage_units=18500,
                        unit_name="tokens",
                        amount_cny=3.80,
                        is_retry=0,
                        created_at=now,
                    ),
                    CostLedger(
                        project_id=p1.id,
                        stage="ANIMATIC_REVIEW",
                        adapter_type="image",
                        provider="local_comfyui_4080",
                        model_name="flux-fp8-iclight",
                        usage_units=22,
                        unit_name="frames",
                        amount_cny=0.00,
                        is_retry=0,
                        created_at=now,
                    ),
                    CostLedger(
                        project_id=p1.id,
                        stage="ANIMATIC_REVIEW",
                        adapter_type="tts",
                        provider="local_cosyvoice2",
                        model_name="cosyvoice2-zh",
                        usage_units=60,
                        unit_name="seconds",
                        amount_cny=0.00,
                        is_retry=0,
                        created_at=now,
                    ),
                ]
            )
            db.commit()
            print("SEED_COMMERCIAL_WORKSPACE_OK")
    finally:
        mgr.dispose()


if __name__ == "__main__":
    seed()
