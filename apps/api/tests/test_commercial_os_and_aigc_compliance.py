from __future__ import annotations

import json
import subprocess
import time
from decimal import Decimal
from pathlib import Path

from fastapi.testclient import TestClient
from PIL import Image, ImageDraw

from app.core.config import Settings
from app.core.media_probe import find_media_binary
from app.models.domain import BibleAsset, CostLedger, MediaFile, PlanVersion, Project, Shot, ShotTake, utc_now_iso


def _wait_job_done(client: TestClient, job_id: str, timeout_s: float = 90.0) -> dict:
    deadline = time.time() + timeout_s
    while time.time() < deadline:
        r = client.get(f"/api/v1/jobs/{job_id}")
        assert r.status_code == 200
        body = r.json()
        if body["status"] in ("succeeded", "failed", "cancelled"):
            return body
        time.sleep(0.2)
    raise TimeoutError(f"Job {job_id} did not finish within {timeout_s}s")


def test_step53_commercial_zero_error_reconciliation_copyright_gate_and_aigc_metadata(
    client: TestClient, test_settings: Settings, tmp_path: Path
):
    """
    Phase 5 · Step 5.3 终审验收测试：
    1. 红线四：商业 OS 大盘精确核算合同报价、实时累计消耗、废片损耗率、实时毛利，与 cost_ledger 逐笔核对误差严格 ¥0.00；
    2. 红线三：将项目内挂载素材切换为 unverified 后，干净商用母版导出强制 409 UNLICENSED_MEDIA_BLOCKED 拦截，
       预览模式导出强制烧录 PREVIEW - UNLICENSED 物理水印；
    3. AIGC 显式角标 & MP4 容器隐式元数据（CN-AIGC-2025-LABEL）可切换配置，并经独立 ffprobe 二进制核验通过。
    """
    app = client.app
    settings = test_settings

    # 1. 创建商业项目与商业订单（合同报价 ¥25,000，定金 ¥12,500）
    proj_res = client.post(
        "/api/v1/projects",
        json={
            "title": "极光旗舰商业广告 · Step 5.3 终审测试",
            "blueprint_type": "product_ad",
            "intake_source": "自有素材与实拍资料",
            "goal": "产品销售",
            "brief_text": "极光旗舰高定商业广告终审测试项目，校验财务对账、物理水印门禁与 AIGC 合规元数据。",
            "aspect_ratio": "9:16",
            "target_platform": "douyin",
            "budget_cap_cny": 6250.0,
        },
    )
    assert proj_res.status_code == 201, proj_res.text
    project_id = proj_res.json()["id"]

    order_res = client.post(
        "/api/v1/orders",
        json={
            "project_id": project_id,
            "client_name": "极光科技品牌部",
            "quote_cny": 25000.0,
            "deposit_cny": 12500.0,
        },
    )
    assert order_res.status_code == 201, order_res.text

    # 2. 注入高精度小数位 cost_ledger 流水 + ShotTake 废片记录 + 真实商业关键帧用于母版渲染
    img_path = tmp_path / "hero_product_53.png"
    img = Image.new("RGB", (540, 960), (24, 28, 36))
    draw = ImageDraw.Draw(img)
    draw.rounded_rectangle([90, 220, 450, 740], radius=28, fill=(52, 60, 76), outline=(242, 201, 76), width=4)
    draw.ellipse([190, 380, 350, 540], fill=(180, 142, 58))
    img.save(img_path, format="PNG")

    with app.state.db_manager.session_factory() as db:
        mf = MediaFile(
            sha256="a" * 64,
            original_name="hero_product_53.png",
            storage_mode="generated",
            abs_path=str(img_path.resolve()),
            mime_type="image/png",
            size_bytes=img_path.stat().st_size,
            width=540,
            height=960,
            license_status="owned",
            license_holder="极光科技自有产品图",
            created_at=utc_now_iso(),
        )
        db.add(mf)
        db.flush()
        media_id = mf.id

        bible = BibleAsset(
            project_id=project_id,
            asset_type="product",
            name="AURORA 旗舰产品主体",
            canonical_prompt="黑金工业设计咖啡机特写",
            anchor_media_ids_json=json.dumps([media_id]),
            locked=1,
            created_at=utc_now_iso(),
            updated_at=utc_now_iso(),
        )
        db.add(bible)

        pv = PlanVersion(
            project_id=project_id,
            version_no=1,
            directions_json="[]",
            script_text="极光旗舰商业广告首帧展示。",
            created_at=utc_now_iso(),
        )
        db.add(pv)
        db.flush()

        proj_obj = db.get(Project, project_id)
        assert proj_obj is not None
        proj_obj.active_plan_version_id = pv.id

        shot = Shot(
            plan_version_id=pv.id,
            order_index=0,
            beat_label="Hook 产品主视觉",
            start_ms=0,
            duration_ms=2200,
            shot_size="特写",
            camera_motion="缓慢推进",
            visual_desc="黑金机身与暖金高光微推展示",
            narration_text="三秒锁住高光，极光旗舰为高定影棚而生。",
            keyframe_media_id=media_id,
        )
        db.add(shot)
        db.flush()

        # 3 个视频 Take：1 个中选（¥4.00），2 个废片（¥4.00 + ¥4.17 = ¥8.17），总视频 Take 成本 ¥12.17
        db.add_all(
            [
                ShotTake(
                    shot_id=shot.id,
                    take_no=1,
                    provider="mock",
                    model_name="kling-v2.6",
                    tier="draft_720p",
                    cost_cny=4.00,
                    is_selected=1,
                    is_wasted=0,
                    created_at=utc_now_iso(),
                ),
                ShotTake(
                    shot_id=shot.id,
                    take_no=2,
                    provider="mock",
                    model_name="kling-v2.6",
                    tier="draft_720p",
                    cost_cny=4.00,
                    is_selected=0,
                    is_wasted=1,
                    created_at=utc_now_iso(),
                ),
                ShotTake(
                    shot_id=shot.id,
                    take_no=3,
                    provider="mock",
                    model_name="kling-v2.6",
                    tier="draft_720p",
                    cost_cny=4.17,
                    is_selected=0,
                    is_wasted=1,
                    created_at=utc_now_iso(),
                ),
            ]
        )

        # 5 笔小数位 cost_ledger 真实记账：1.23 + 4.56 + 12.89 + 0.45 + 8.17 = 27.30
        ledger_rows = [
            ("plan", "llm", "mock", "gpt-4o-mini", 1.0, "call", 1.23),
            ("animatic", "image", "mock", "flux-pro", 3.0, "image", 4.56),
            ("audio_lock", "tts", "mock", "cosyvoice-v2", 120.0, "chars", 12.89),
            ("video_factory", "video", "mock", "kling-v2.6", 2.2, "sec", 0.45),
            ("video_factory", "video", "mock", "kling-v2.6", 4.4, "sec", 8.17),
        ]
        for stg, adp, prov, mod, units, uname, amt in ledger_rows:
            db.add(
                CostLedger(
                    project_id=project_id,
                    stage=stg,
                    adapter_type=adp,
                    provider=prov,
                    model_name=mod,
                    usage_units=units,
                    unit_name=uname,
                    amount_cny=amt,
                    created_at=utc_now_iso(),
                )
            )
        db.commit()

    # =====================================================================
    # 校验一（红线四）：商业 OS 大盘 & 单项目逐笔 cost_ledger 对账误差严格 ¥0.00
    # =====================================================================
    dash_res = client.get("/api/v1/commercial/dashboard")
    assert dash_res.status_code == 200, dash_res.text
    dash = dash_res.json()

    assert dash["total_orders"] == 1
    assert dash["total_quote_cny"] == 25000.0
    assert dash["total_deposit_cny"] == 12500.0
    assert dash["total_balance_due_cny"] == 12500.0
    assert dash["total_spent_cny"] == 27.3
    assert dash["total_ledger_sum_cny"] == 27.3
    assert dash["global_reconciliation_diff_cny"] == 0.0
    assert dash["global_reconciled_zero_error"] is True
    assert dash["total_wasted_take_cny"] == 8.17
    assert dash["global_wasted_take_rate_pct"] == 67.13
    assert dash["total_gross_profit_cny"] == 24972.7
    assert dash["global_gross_margin_pct"] == 99.89

    rec_res = client.get(f"/api/v1/commercial/projects/{project_id}/reconcile")
    assert rec_res.status_code == 200, rec_res.text
    rec = rec_res.json()
    assert rec["metrics"]["reconciliation_diff_cny"] == 0.0
    assert rec["metrics"]["reconciled_zero_error"] is True
    assert rec["metrics"]["ledger_entry_count"] == 5
    manual_sum = sum((Decimal(str(x["amount_cny"])) for x in rec["ledger_items"]), Decimal("0"))
    assert float(manual_sum) == rec["metrics"]["spent_cny"]

    # 编译 6 轨 Timeline IR 为后续母版渲染就绪
    tl_res = client.post(
        f"/api/v1/projects/{project_id}/timeline/compile",
        json={"auto_populate_sfx": False, "fps": 24},
    )
    assert tl_res.status_code == 200, tl_res.text

    # =====================================================================
    # 校验二（红线三）：物理级版权水印门禁 —— unverified 拦截 409 + 强制烧录水印
    # =====================================================================
    lic_bad = client.patch(
        f"/api/v1/media/{media_id}/license",
        json={"license_status": "unverified"},
    )
    assert lic_bad.status_code == 200, lic_bad.text

    # 大盘立刻感知版权未核验拦停态
    dash_unverified = client.get("/api/v1/commercial/dashboard").json()
    assert dash_unverified["watermarked_projects"] == 1
    assert dash_unverified["projects"][0]["watermark_enforced"] is True
    assert dash_unverified["projects"][0]["blocked_license_count"] >= 1

    # 负面测试：尝试导出干净商用母版 -> 必须返回 409 UNLICENSED_MEDIA_BLOCKED！
    blocked_render = client.post(
        f"/api/v1/projects/{project_id}/masters/render",
        json={
            "aspects": ["9:16"],
            "template_id": "obsidian_gold_luxury",
            "reframe_strategy": "smart_crop",
            "codec": "h264_nvenc",
            "require_clean_master": True,
            "fps": 24,
        },
    )
    assert blocked_render.status_code == 409, blocked_render.text
    err_body = blocked_render.json()
    assert err_body["error"]["detail"]["reason"] == "UNLICENSED_MEDIA_BLOCKED"

    # 切换为带水印预览模式（require_clean_master=False）-> 放行渲染但物理烧录 PREVIEW - UNLICENSED 水印
    wm_render = client.post(
        f"/api/v1/projects/{project_id}/masters/render",
        json={
            "aspects": ["9:16"],
            "template_id": "obsidian_gold_luxury",
            "reframe_strategy": "smart_crop",
            "codec": "h264_nvenc",
            "require_clean_master": False,
            "fps": 24,
        },
    )
    assert wm_render.status_code == 202, wm_render.text
    assert wm_render.json()["watermark_enforced"] is True
    wm_job = _wait_job_done(client, wm_render.json()["job_id"])
    assert wm_job["status"] == "succeeded", wm_job
    assert wm_job["result"]["watermark_burned"] is True
    assert wm_job["result"]["artifacts"][0]["watermark_burned"] is True

    # =====================================================================
    # 校验三：恢复版权核验 + AIGC 显式角标 & MP4 隐式元数据（独立 FFprobe 二进制校验）
    # =====================================================================
    lic_ok = client.patch(
        f"/api/v1/media/{media_id}/license",
        json={"license_status": "owned", "license_holder": "极光科技已核验"},
    )
    assert lic_ok.status_code == 200, lic_ok.text

    aigc_put = client.put(
        f"/api/v1/commercial/projects/{project_id}/aigc-compliance",
        json={
            "explicit_badge_enabled": True,
            "badge_text": "AI 辅助生成 · AIGC 商业合规",
            "end_card_disclosure_enabled": True,
            "implicit_metadata_enabled": True,
            "provider_label": "AIVS 2.0 Studio",
        },
    )
    assert aigc_put.status_code == 200, aigc_put.text
    assert aigc_put.json()["badge_text"] == "AI 辅助生成 · AIGC 商业合规"

    clean_render = client.post(
        f"/api/v1/projects/{project_id}/masters/render",
        json={
            "aspects": ["9:16"],
            "template_id": "obsidian_gold_luxury",
            "reframe_strategy": "smart_crop",
            "codec": "h264_nvenc",
            "require_clean_master": True,
            "fps": 24,
        },
    )
    assert clean_render.status_code == 202, clean_render.text
    clean_job = _wait_job_done(client, clean_render.json()["job_id"])
    assert clean_job["status"] == "succeeded", clean_job
    art = clean_job["result"]["artifacts"][0]
    assert art["watermark_burned"] is False
    assert art["aigc_explicit_badge_burned"] is True
    assert art["aigc_implicit_metadata_verified"] is True
    assert "AIGC_CONTENT_DISCLOSURE" in (art["aigc_metadata_tag_excerpt"] or "")

    # 独立直接用本机 ffprobe 读取 MP4 二进制容器 format_tags，拒绝伪造！
    with app.state.db_manager.session_factory() as db:
        mf_out = db.get(MediaFile, art["media_id"])
        assert mf_out is not None
        mp4_path = Path(mf_out.abs_path)
        assert mp4_path.is_file()

    ffprobe_bin = find_media_binary("ffprobe", settings.ffprobe_bin)
    assert ffprobe_bin is not None
    raw_tags_out = subprocess.check_output(
        [
            ffprobe_bin,
            "-v",
            "error",
            "-show_entries",
            "format_tags",
            "-print_format",
            "json",
            str(mp4_path),
        ],
        text=True,
        encoding="utf-8",
    )
    tags = (json.loads(raw_tags_out).get("format") or {}).get("tags") or {}
    lowered = {k.lower(): str(v) for k, v in tags.items()}
    assert "AIGC_CONTENT_DISCLOSURE" in lowered.get("comment", "")
    assert "CN-AIGC-2025-LABEL" in lowered.get("comment", "")
    assert lowered.get("artist") == "AIVS 2.0 Studio"

    # 验证关闭开关可持久化保存
    aigc_off = client.put(
        f"/api/v1/commercial/projects/{project_id}/aigc-compliance",
        json={
            "explicit_badge_enabled": False,
            "end_card_disclosure_enabled": False,
            "implicit_metadata_enabled": False,
        },
    )
    assert aigc_off.status_code == 200
    aigc_get = client.get(f"/api/v1/commercial/projects/{project_id}/aigc-compliance")
    assert aigc_get.status_code == 200
    assert aigc_get.json()["explicit_badge_enabled"] is False
    assert aigc_get.json()["implicit_metadata_enabled"] is False
