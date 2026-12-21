from __future__ import annotations

import time
from pathlib import Path

from PIL import Image, ImageDraw

from app.core.media_probe import probe_media_file
from app.core.upscale_4080 import resolve_4k_target_dimensions
from app.models.domain import MediaFile


def _wait_job_done(client, job_id: str, timeout_sec: float = 180.0) -> dict:
    deadline = time.perf_counter() + timeout_sec
    last: dict = {}
    while time.perf_counter() < deadline:
        r = client.get(f"/api/v1/jobs/{job_id}")
        assert r.status_code == 200, r.text
        last = r.json()
        if last["status"] in ("succeeded", "failed", "cancelled"):
            return last
        time.sleep(0.3)
    raise AssertionError(f"任务 {job_id} 超时未完成（>{timeout_sec}s）：{last}")


def _make_studio_png(path: Path, accent: tuple[int, int, int]) -> None:
    im = Image.new("RGB", (720, 1280), (14, 16, 22))
    draw = ImageDraw.Draw(im)
    draw.rectangle([140, 260, 580, 960], fill=(32, 36, 46), outline=accent, width=10)
    draw.ellipse([250, 440, 470, 660], fill=accent)
    im.save(path, format="PNG")


def _setup_project_with_shot(client, tmp_path: Path) -> tuple[str, str]:
    f1 = tmp_path / "hero_first.png"
    f2 = tmp_path / "hero_last.png"
    _make_studio_png(f1, (242, 201, 76))
    _make_studio_png(f2, (200, 164, 93))
    m1 = client.post("/api/v1/media/mount", json={"path": str(f1), "license_status": "owned"}).json()["media"]["id"]
    m2 = client.post("/api/v1/media/mount", json={"path": str(f2), "license_status": "owned"}).json()["media"]["id"]

    p = client.post(
        "/api/v1/projects",
        json={
            "title": "Step 3.4 4080 4K 升格验收测试项目",
            "blueprint_type": "product_ad",
            "intake_source": "brief",
            "target_platform": "douyin",
            "aspect_ratio": "9:16",
            "target_duration_ms": 15000,
            "goal": "高客单转化",
            "brief_text": "黑金奢品工业设计产品广告，用于测试本地 4080 4K/60fps/LUT 升格管道。",
            "budget_cap_cny": 200.0,
        },
    )
    assert p.status_code == 201, p.text
    pid = p.json()["id"]

    b = client.post(
        f"/api/v1/projects/{pid}/bible-assets",
        json={
            "asset_type": "product",
            "name": "AURORA X1",
            "canonical_prompt": "哑光黑金机身",
            "anchor_media_ids": [m1],
            "locked": True,
        },
    )
    assert b.status_code == 201, b.text

    plan = client.post(
        f"/api/v1/projects/{pid}/plans/manual",
        json={"script_text": "黑金暗场里，一束锐利光刀划过机身。十五巴压力萃出黄金油脂。"},
    )
    assert plan.status_code == 201, plan.text
    pv_id = plan.json()["id"]

    add_shot = client.post(
        f"/api/v1/projects/{pid}/plans/{pv_id}/shots",
        json={
            "beat_label": "4K 升格实测镜",
            "duration_ms": 2000,
            "shot_size": "微距特写",
            "camera_motion": "缓推",
            "visual_desc": "黑金拉丝咖啡机机身与金色流光特写",
            "narration_text": "见证黑金工业美学。",
        },
    )
    assert add_shot.status_code == 201, add_shot.text
    shot_id = add_shot.json()["shots"][0]["id"]

    framed = client.put(
        f"/api/v1/projects/{pid}/shots/{shot_id}/frames",
        json={"keyframe_media_id": m1, "endframe_media_id": m2},
    )
    assert framed.status_code == 200, framed.text
    return pid, shot_id


def test_resolve_4k_target_dimensions_matrix() -> None:
    assert resolve_4k_target_dimensions(720, 1280, "9:16") == (2160, 3840)
    assert resolve_4k_target_dimensions(1280, 720, "16:9") == (3840, 2160)
    assert resolve_4k_target_dimensions(1080, 1080, "1:1") == (2160, 2160)
    assert resolve_4k_target_dimensions(None, None, "16:9") == (3840, 2160)
    assert resolve_4k_target_dimensions(None, None, "9:16") == (2160, 3840)


def test_upscale_4080_redteam_and_e2e_4k60_ffprobe_verified(client, test_settings, tmp_path: Path) -> None:
    pid, shot_id = _setup_project_with_shot(client, tmp_path)

    # 1. 红队负面用例 A：未锁定 Animatic，直接触发 4080 升格必须被 409 硬阻断
    r_unloc = client.post(
        f"/api/v1/projects/{pid}/upscale-4080",
        json={"lut_preset": "obsidian_gold_cinema", "target_fps": 60},
    )
    assert r_unloc.status_code == 409, r_unloc.text
    assert r_unloc.json()["error"]["code"] == "ANIMATIC_NOT_LOCKED"

    # 合法推进状态机至 ANIMATIC_REVIEW 并锁定 Animatic
    for st in ("BIBLE_LOCKED", "SCRIPT_APPROVED", "AUDIO_LOCKED", "ANIMATIC_REVIEW"):
        assert client.post(f"/api/v1/projects/{pid}/transition", json={"target_stage": st}).status_code == 200
    lock_r = client.post(f"/api/v1/projects/{pid}/lock-animatic", json={"locked": True})
    assert lock_r.status_code == 200, lock_r.text

    # 2. 红队负面用例 B：锁稿后无任何 Take / 无星标定稿，触发 4080 升格必须被 409 硬阻断
    r_no_sel = client.post(
        f"/api/v1/projects/{pid}/upscale-4080",
        json={"lut_preset": "obsidian_gold_cinema", "target_fps": 60},
    )
    assert r_no_sel.status_code == 409, r_no_sel.text
    assert r_no_sel.json()["error"]["detail"]["reason"] == "NO_SELECTED_TAKE_FOR_UPSCALE"

    # 发起 2 路 720p Draft 抽卡
    gen_r = client.post(
        f"/api/v1/projects/{pid}/shots/{shot_id}/takes/generate",
        json={"take_count": 2, "tier": "draft_720p", "use_endframe": True},
    )
    assert gen_r.status_code == 202, gen_r.text
    gen_job = _wait_job_done(client, gen_r.json()["job_id"], timeout_sec=60.0)
    assert gen_job["status"] == "succeeded", gen_job

    factory = client.get(f"/api/v1/projects/{pid}/video-factory").json()
    shot_data = next(s for s in factory["shots"] if s["shot_id"] == shot_id)
    assert len(shot_data["takes"]) == 2
    take1 = shot_data["takes"][0]
    take2 = shot_data["takes"][1]

    # 红队负面用例 C：显式传入未星标定稿的 take_id 必须返回 409 TAKE_NOT_SELECTED
    r_unselected_take = client.post(
        f"/api/v1/projects/{pid}/upscale-4080",
        json={"take_ids": [take2["id"]], "lut_preset": "obsidian_gold_cinema"},
    )
    assert r_unselected_take.status_code == 409, r_unselected_take.text
    assert r_unselected_take.json()["error"]["detail"]["reason"] == "TAKE_NOT_SELECTED"

    # 星标定稿 Take #1（Take #2 自动成为废片）
    sel_r = client.post(f"/api/v1/projects/{pid}/shots/{shot_id}/takes/{take1['id']}/select")
    assert sel_r.status_code == 200, sel_r.text

    # 红队负面用例 D：对已被标记废片的 Take #2 请求升格仍须 409 硬拒绝
    r_wasted_take = client.post(
        f"/api/v1/projects/{pid}/upscale-4080",
        json={"take_ids": [take2["id"]], "lut_preset": "obsidian_gold_cinema"},
    )
    assert r_wasted_take.status_code == 409, r_wasted_take.text
    assert r_wasted_take.json()["error"]["detail"]["reason"] == "TAKE_NOT_SELECTED"

    # 记录升格前真实账本累计实耗（用于验证边际云费严格 ¥0.00）
    budget_before = client.get(f"/api/v1/projects/{pid}/budget").json()
    spent_before = float(budget_before["spent_cny"])

    # 3. 正端实跑：提交本地 RTX 4080 4K/60fps + 黑金奢品 LUT + 胶片微颗粒升格任务
    up_r = client.post(
        f"/api/v1/projects/{pid}/upscale-4080",
        json={
            "lut_preset": "obsidian_gold_cinema",
            "target_fps": 60,
            "interp_mode": "mci_optical_flow",
            "grain_strength": 4,
            "cas_strength": 0.28,
            "codec": "h264_nvenc",
        },
    )
    assert up_r.status_code == 202, up_r.text
    up_meta = up_r.json()
    assert up_meta["requires_local_gpu"] is True
    assert up_meta["marginal_cloud_cost_cny"] == 0.0
    assert up_meta["target_take_count"] == 1

    up_job = _wait_job_done(client, up_meta["job_id"], timeout_sec=180.0)
    assert up_job["status"] == "succeeded", up_job
    result = up_job["result"]
    assert result["completed_count"] == 1
    assert result["all_ffprobe_verified"] is True
    assert result["marginal_cloud_cost_cny"] == 0.0
    assert result["peak_gpu_concurrency_observed"] == 1

    item = result["items"][0]
    assert item["width"] == 2160
    assert item["height"] == 3840
    assert abs(float(item["fps"]) - 60.0) <= 0.5
    assert item["black_frame_count"] == 0
    assert item["ffprobe_verified"] is True
    assert item["teardown_executed"] is True  # 确认 rife_60fps -> esrgan_4k 切换触发了 Pre-Switch Teardown

    # 4. 独立真机 FFprobe 复核落盘文件 + 账本零增长对账
    upscaled_media_id = item["upscaled_media_id"]
    with client.app.state.db_manager.session_factory() as db:
        mf = db.get(MediaFile, upscaled_media_id)
        assert mf is not None
        assert mf.license_status == "owned"
        abs_path = Path(mf.abs_path)
        assert abs_path.is_file()
        probe = probe_media_file(abs_path, "video", test_settings)
        assert probe.width == 2160
        assert probe.height == 3840
        assert probe.fps is not None and abs(probe.fps - 60.0) <= 0.5

    budget_after = client.get(f"/api/v1/projects/{pid}/budget").json()
    assert round(float(budget_after["spent_cny"]) - spent_before, 4) == 0.0

    # 5. 验证总览接口与下载接口
    overview_r = client.get(f"/api/v1/projects/{pid}/upscale-4080")
    assert overview_r.status_code == 200, overview_r.text
    ov = overview_r.json()
    assert ov["upscaled_shots_count"] == 1
    assert ov["marginal_cloud_cost_cny"] == 0.0
    assert ov["estimated_total_cloud_savings_cny"] > 0.0
    matched = next(x for x in ov["items"] if x["shot_id"] == shot_id)
    assert matched["upscaled_media_id"] == upscaled_media_id
    assert matched["upscaled_width"] == 2160
    assert matched["upscaled_height"] == 3840
    assert matched["ffprobe_verified"] is True

    dl_r = client.get(f"/api/v1/projects/{pid}/upscale-4080/{upscaled_media_id}/download")
    assert dl_r.status_code == 200
    assert dl_r.headers["content-type"].startswith("video/mp4")
    assert len(dl_r.content) == mf.size_bytes
