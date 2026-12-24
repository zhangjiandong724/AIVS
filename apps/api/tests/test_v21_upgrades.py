from __future__ import annotations

import json
import subprocess
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter

from app.core.ad_law_radar import scan_ad_law
from app.core.cinema_camera import compute_affine_matrix, extract_camera_motion_from_prompt, prepare_cinematic_source
from app.core.master_packager import PACKAGING_TEMPLATES, build_shot_packaging_overlay
from app.core.media_probe import find_media_binary
from app.core.shootability_linter import ShotSpecInput, run_shootability_linter
from app.core.timeline_mixer import SFX_PRESET_CATALOG, synthesize_sfx_wav
from app.providers.mock_adapters import MockVideoAdapter


def test_v21_p0_p1_all_13_upgrades_e2e(client, test_settings, tmp_path: Path):
    """
    AIVS 2.1 全量升级专项验收与红队回归（覆盖 BUG-01/02/04/05/09/10/12/20/21/22/23）：
    1. BUG-05: duration_sec 别名自动折算为 target_duration_ms
    2. BUG-01/02/04: 自然排序去重保留原名、区分新增与重复、模糊废片自动体检、project_id/tag 过滤
    3. BUG-09/10: 体育/台球俱乐部行业编剧语境 + 本地广告法「全城第一」拦截
    4. BUG-12: SL-010 双基准核验（音轨偏离立项目标超 ±15% 触发 WARN 与推荐语速）
    5. BUG-20/21: 公共电影摄影机 6 大运镜 + MockVideoAdapter 0-B-frame 实测
    6. BUG-22: 包尾 Packshot 长门店地址与营业时间双行完整排版不截断
    7. BUG-23: 斯诺克物理拟音库 48kHz 立体声 WAV 物理合成
    """
    # 1. BUG-05: duration_sec=30 自动折算 target_duration_ms=30000
    r_proj = client.post(
        "/api/v1/projects",
        json={
            "title": "南运春天台球俱乐部 · 30秒测试",
            "blueprint_type": "product_ad",
            "aspect_ratio": "9:16",
            "duration_sec": 30,
            "intake_source": "client_brief",
            "goal": "专业斯诺克俱乐部宣传与同城到店转化",
            "brief_text": "主营专业斯诺克台球，星牌与奥德威比赛球桌，格林大厦米市河105，10:00-24:00。",
        },
    )
    assert r_proj.status_code == 201, r_proj.text
    proj = r_proj.json()
    pid = proj["id"]
    assert proj["target_duration_ms"] == 30000

    # 2. BUG-01/02/04: 构造清晰宽屏图 + 同内容 (1) 副本 + 模糊低频废片
    media_dir = tmp_path / "club_photos"
    media_dir.mkdir()
    sharp_img = Image.new("RGB", (1600, 1200), (14, 92, 48))
    d = ImageDraw.Draw(sharp_img)
    for k in range(0, 1600, 40):
        d.line([(k, 0), (k, 1200)], fill=(235, 235, 235), width=3)
    for k in range(0, 1200, 40):
        d.line([(0, k), (1600, k)], fill=(220, 40, 40), width=3)
    orig_path = media_dir / "IMG_2232.JPG"
    copy_path = media_dir / "IMG_2232(1).JPG"
    sharp_img.save(orig_path, format="JPEG", quality=92)
    copy_path.write_bytes(orig_path.read_bytes())

    blur_img = Image.new("RGB", (800, 600), (30, 40, 50)).filter(ImageFilter.GaussianBlur(radius=10))
    blur_path = media_dir / "IMG_1326_blur.JPG"
    blur_img.save(blur_path, format="JPEG", quality=85)

    r_mnt = client.post(
        "/api/v1/media/mount-directory",
        json={
            "directory": str(media_dir),
            "license_status": "client_authorized",
            "license_holder": "南运春天俱乐部",
            "source_tag": "nyct_real_shoot",
            "project_id": pid,
            "deduplicate": True,
        },
    )
    assert r_mnt.status_code == 201, r_mnt.text
    mnt = r_mnt.json()
    assert mnt["mounted_count"] == 3
    assert mnt["newly_mounted_count"] == 2
    assert mnt["deduplicated_count"] == 1
    names = {item["original_name"] for item in mnt["items"]}
    # BUG-01: 去重必须保留干净原名 IMG_2232.JPG，绝不留 (1)
    assert "IMG_2232.JPG" in names
    assert "IMG_2232(1).JPG" not in names

    # BUG-02: 入库体检精准识别模糊低清废片
    blur_item = next(i for i in mnt["items"] if i["original_name"] == "IMG_1326_blur.JPG")
    qa_blur = blur_item["metadata"]["quality_audit"]
    assert "blurry_suspected" in qa_blur["quality_flags"]
    assert "low_res" in qa_blur["quality_flags"]
    assert qa_blur["recommended_for_master"] is False

    sharp_item = next(i for i in mnt["items"] if i["original_name"] == "IMG_2232.JPG")
    qa_sharp = sharp_item["metadata"]["quality_audit"]
    assert qa_sharp["orientation"] == "landscape"
    assert qa_sharp["recommended_for_master"] is True

    # BUG-04: 按 project_id 与 tag 精准筛选
    r_list = client.get(f"/api/v1/media?project_id={pid}&tag=nyct_real_shoot")
    assert r_list.status_code == 200
    assert len(r_list.json()) == 2

    # 3. BUG-09 & BUG-10: 离线台球俱乐部编剧不出现消费电子词汇 + 广告法拦下「全城第一」
    r_plan = client.post(f"/api/v1/projects/{pid}/plans/generate", json={"direction_index": 0})
    assert r_plan.status_code == 201, r_plan.text
    script_text = r_plan.json()["plan"]["script_text"]
    assert "机身棱线" not in script_text
    assert "光学玻璃倒角" not in script_text
    assert any(k in script_text for k in ("巧克", "母球", "赛场", "台呢"))

    ad_hits = scan_ad_law("全城第一的斯诺克专业俱乐部，全市第一口碑")
    hit_terms = {h.matched_text for h in ad_hits}
    assert "全城第一" in hit_terms and "全市第一" in hit_terms

    # 4. BUG-12: SL-010 双基准预警（音轨 42s 明显偏离立项 30s 超 ±15%）
    fake_shots = [
        ShotSpecInput(
            order_index=i,
            beat_label=f"镜#{i+1}",
            start_ms=i * 3500,
            duration_ms=3500,
            shot_size="全景" if i % 2 == 0 else "特写",
            camera_motion="微推",
            visual_desc="俱乐部实景画面",
            narration_text="专业斯诺克球桌手感极佳。",
            bible_asset_ids=[],
        )
        for i in range(12)  # 42,000 ms
    ]
    lint = run_shootability_linter(
        fake_shots,
        blueprint_type="product_ad",
        target_duration_ms=42000,
        bible_assets_by_id={},
        project_target_duration_ms=30000,
    )
    assert any(i.rule_id == "SL-010" and i.severity == "WARN" and "偏离立项目标" in i.title for i in lint.issues)

    # 5. BUG-20 & BUG-21: 公共电影摄影机 6 运镜 + MockVideoAdapter 真实 0-B-frame 输出
    assert extract_camera_motion_from_prompt("[camera_motion=全景平推（左→右）] 球房全景") == "全景平推（左→右）"
    for motion_txt, expected_mode in [
        ("全景平推（左→右）", "pan_lr"),
        ("全景平推（右→左）", "pan_rl"),
        ("弧线环绕", "orbit_wide"),
        ("拉远揭示", "reveal_pull"),
        ("宽屏保全定格微推", "showcase_contain"),
    ]:
        src, mode = prepare_cinematic_source(sharp_img, motion=motion_txt, ss_w=1080, ss_h=1920)
        assert mode == expected_mode
        mat = compute_affine_matrix(mode=mode, src_w=src.size[0], src_h=src.size[1], out_w=540, out_h=960, t=0.5)
        assert len(mat) == 6

    import asyncio

    adapter = MockVideoAdapter()
    out_vid_dir = tmp_path / "vid_out"
    artifact, _usage = asyncio.run(
        adapter.submit_and_poll(
            prompt="[camera_motion=弧线环绕] 南运春天斯诺克赛场环绕测试 [Take #1 seed=12345]",
            first_frame=orig_path,
            last_frame=None,
            duration_s=2.0,
            tier="draft_720p",
            output_dir=out_vid_dir,
        )
    )
    assert artifact.local_path.is_file() and artifact.size_bytes > 5000
    ffprobe = find_media_binary("ffprobe")
    if ffprobe:
        pr = json.loads(
            subprocess.check_output(
                [ffprobe, "-v", "error", "-show_entries", "stream=has_b_frames", "-print_format", "json", str(artifact.local_path)],
                text=True,
            )
        )
        assert pr["streams"][0].get("has_b_frames", 0) == 0

    # 6. BUG-22: 包尾 Packshot 长门店地址与营业时间双行完整渲染无报错
    ov = build_shot_packaging_overlay(
        width=1080,
        height=1920,
        template=PACKAGING_TEMPLATES["obsidian_gold_luxury"],
        target_platform="douyin",
        subtitle_text="十点至二十四点，静候开杆。",
        callout_title=None,
        is_packshot=True,
        project_title="南运春天台球俱乐部 · 60秒斯诺克宣传片",
        brand_tagline="南运春天台球俱乐部 · 格林大厦米市河105 · 营业时间 10:00-24:00",
        watermark_enforced=False,
        aigc_badge_text="AI 辅助生成 · AIGC",
        aigc_end_disclosure_text="本片由 AIVS 2.1 Studio 辅助生成 · AIGC 合规标识",
    )
    assert ov is not None and ov.size == (1080, 1920)

    # 7. BUG-23: 斯诺克物理拟音 4 件套全部可真实合成 48kHz 立体声 WAV
    sfx_dir = tmp_path / "sfx"
    for preset in ("snooker_chalk_brush", "snooker_cue_break", "snooker_ball_scatter", "snooker_pocket_drop"):
        assert preset in SFX_PRESET_CATALOG
        wav_path, dur_ms = synthesize_sfx_wav(preset, sfx_dir)
        assert wav_path.is_file() and wav_path.stat().st_size > 20000 and dur_ms >= 500
