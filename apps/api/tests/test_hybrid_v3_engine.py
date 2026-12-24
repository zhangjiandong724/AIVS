from __future__ import annotations

import subprocess
import time
from pathlib import Path

from fastapi.testclient import TestClient
from PIL import Image, ImageDraw

from app.core.config import Settings
from app.core.media_probe import find_media_binary
from app.providers.cloud_adapters import GeminiVisionAdapter, OpenAICompatVisionAdapter
from app.providers.registry import ProviderRegistry


def _make_sample_image(path: Path, color: tuple[int, int, int], accent: tuple[int, int, int]) -> Path:
    im = Image.new("RGB", (720, 1280), color)
    draw = ImageDraw.Draw(im)
    draw.rectangle([120, 260, 600, 920], fill=accent, outline=(242, 201, 76), width=8)
    im.save(path, format="JPEG", quality=88)
    return path


def _make_sample_video(path: Path, ffmpeg_bin: str, duration_s: float = 5.0) -> Path:
    cmd = [
        ffmpeg_bin,
        "-y",
        "-hide_banner",
        "-loglevel",
        "error",
        "-f",
        "lavfi",
        "-i",
        f"testsrc2=size=640x360:rate=30:duration={duration_s:.1f}",
        "-c:v",
        "libx264",
        "-preset",
        "ultrafast",
        "-pix_fmt",
        "yuv420p",
        str(path),
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, check=False, timeout=30)
    assert proc.returncode == 0 and path.is_file(), f"生成测试原片失败: {proc.stderr}"
    return path


def test_aggregator_vision_router_dispatch(test_settings: Settings) -> None:
    """确认聚合站/百炼/火山方舟均正确路由至 OpenAICompatVisionAdapter，而 Gemini 保留原生驱动。"""
    reg = ProviderRegistry(test_settings)
    for prov in ("aggregator_gateway", "qwen", "volcengine_ark", "openai_compat"):
        reg.update_slot_config(
            "vision",
            provider=prov,
            model_name="gemini-2.5-flash",
            base_url="https://agentai.token6688.com/v1",
            api_key="sk-test-agg-123456",
        )
        adapter = reg.build_adapter("vision")
        assert isinstance(adapter, OpenAICompatVisionAdapter)
        assert adapter.provider_name == prov

    reg.update_slot_config(
        "vision",
        provider="gemini",
        model_name="gemini-2.5-flash",
        base_url="https://generativelanguage.googleapis.com/v1beta",
        api_key="AIzaTest1234567890",
    )
    assert isinstance(reg.build_adapter("vision"), GeminiVisionAdapter)


def test_hybrid_v3_end_to_end_index_plan_patch_and_produce(
    client: TestClient,
    test_settings: Settings,
    tmp_path: Path,
) -> None:
    """
    AIVS 3.0 端到端全链路实测（实拍图 + 真实原片视频 + 创意提示词 → 视觉索引 → 四源分镜 → 负面拦截 → 四源真实出片）：
    """
    # 1. 创建项目
    proj_resp = client.post(
        "/api/v1/projects",
        json={
            "title": "AIVS 3.0 多模态创意混剪实测项目",
            "blueprint_type": "product_ad",
            "intake_source": "hybrid_v3_studio",
            "aspect_ratio": "9:16",
            "target_duration_ms": 20000,
            "target_platform": "douyin",
            "goal": "品牌种草与到店转化",
            "brief_text": "高端黑金台球俱乐部 20 秒创意广告：结合实拍原片、人物实拍图与 AI 创意微距特效转场。",
        },
    )
    assert proj_resp.status_code == 201
    project_id = proj_resp.json()["id"]

    # 2. 准备并挂载 2 张真实图片 + 1 段真实 5 秒 MP4 原片视频
    img1 = _make_sample_image(tmp_path / "selby_hero.jpg", (18, 22, 30), (35, 95, 72))
    img2 = _make_sample_image(tmp_path / "club_packshot_logo.jpg", (14, 15, 20), (140, 108, 42))
    vid1 = _make_sample_video(tmp_path / "club_live_action.mp4", find_media_binary("ffmpeg") or "ffmpeg", duration_s=5.0)

    mounted_ids: list[str] = []
    for p in (img1, img2, vid1):
        mr = client.post(
            "/api/v1/media/mount",
            json={"path": str(p), "license_status": "client_authorized"},
        )
        assert mr.status_code == 201, mr.text
        mounted_ids.append(mr.json()["media"]["id"])
    img1_id, img2_id, vid1_id = mounted_ids

    # 3. 执行第一层：多模态素材视觉索引（图片 + 原片视频高光时间码）
    idx_resp = client.post(
        f"/api/v1/projects/{project_id}/hybrid/index-media",
        json={
            "media_ids": mounted_ids,
            "creative_context": "高端斯诺克台球俱乐部创意宣传片",
            "force_reindex": True,
        },
    )
    assert idx_resp.status_code == 200, idx_resp.text
    idx_body = idx_resp.json()
    assert idx_body["indexed_count"] == 3
    assert idx_body["image_count"] == 2
    assert idx_body["video_count"] == 1
    vid_idx = next(x for x in idx_body["items"] if x["media_id"] == vid1_id)
    assert len(vid_idx["highlight_segments"]) >= 1
    assert vid_idx["highlight_segments"][0]["end_ms"] > vid_idx["highlight_segments"][0]["start_ms"]

    # 4. 执行第二层：创意提示词 + 素材库 → 导演大脑生成四源混剪分镜
    plan_resp = client.post(
        f"/api/v1/projects/{project_id}/hybrid/plan",
        json={
            "creative_prompt": "黑金暗调电影感：开场用原片高光抓停，中段穿插 AI 微距母球碎裂粒子特效，最后门头稳健收尾。",
            "media_ids": mounted_ids,
            "mix_style": "balanced_hybrid",
            "target_duration_sec": 20,
        },
    )
    assert plan_resp.status_code == 201, plan_resp.text
    plan_body = plan_resp.json()
    shots = plan_body["shots"]
    assert len(shots) >= 4
    modes_used = {s["source_mode"] for s in shots}
    assert "real_video_clip" in modes_used
    assert "ai_creative_t2v" in modes_used

    # 5. 红队负面用例：故意把 real_video_clip 绑定到一张图片 → 必须 409 硬拦截！
    shot0_id = shots[0]["shot_id"]
    bad_patch = client.patch(
        f"/api/v1/projects/{project_id}/hybrid/shots/{shot0_id}",
        json={"source_mode": "real_video_clip", "source_media_id": img1_id},
    )
    assert bad_patch.status_code == 409

    # 6. 正向单镜切换：精确配置前 3 镜分别覆盖 原片实剪 / AI 创意生成 / 4080 电影虚摄
    s0, s1, s2 = shots[0]["shot_id"], shots[1]["shot_id"], shots[2]["shot_id"]
    assert (
        client.patch(
            f"/api/v1/projects/{project_id}/hybrid/shots/{s0}",
            json={"source_mode": "real_video_clip", "source_media_id": vid1_id, "trim_in_ms": 500, "trim_out_ms": 3500},
        ).status_code
        == 200
    )
    assert (
        client.patch(
            f"/api/v1/projects/{project_id}/hybrid/shots/{s1}",
            json={"source_mode": "ai_creative_t2v", "ai_generation_prompt": "Cinematic macro snooker ball golden sparks"},
        ).status_code
        == 200
    )
    assert (
        client.patch(
            f"/api/v1/projects/{project_id}/hybrid/shots/{s2}",
            json={"source_mode": "photo_cinema_motion", "source_media_id": img2_id},
        ).status_code
        == 200
    )

    # 7. 执行第三层：四源混合镜头物理生产并验证生成真实可播 MP4 且自动定稿
    prod_resp = client.post(
        f"/api/v1/projects/{project_id}/hybrid/produce",
        json={"shot_ids": [s0, s1, s2], "prefer_t2i_plus_motion": True, "auto_lock_animatic": True},
    )
    assert prod_resp.status_code == 202, prod_resp.text
    job_id = prod_resp.json()["job_id"]

    job_data = None
    for _ in range(90):
        jr = client.get(f"/api/v1/jobs/{job_id}")
        assert jr.status_code == 200
        job_data = jr.json()
        if job_data["status"] in ("succeeded", "failed", "cancelled"):
            break
        time.sleep(0.25)

    assert job_data is not None and job_data["status"] == "succeeded", f"混合生产任务失败: {job_data}"
    result = job_data["result"]
    assert result["produced_count"] == 3
    produced_modes = [x["actual_engine"] for x in result["items"]]
    assert "real_video_clip" in produced_modes
    assert "photo_cinema_motion" in produced_modes

    # 验证总览接口已透出 3 镜定稿视频流 URL
    ov_after = client.get(f"/api/v1/projects/{project_id}/hybrid").json()
    shot_map = {s["shot_id"]: s for s in ov_after["shots"]}
    for sid in (s0, s1, s2):
        assert shot_map[sid]["selected_take_id"] is not None
        assert shot_map[sid]["selected_take_stream_url"] is not None
        sr = client.get(shot_map[sid]["selected_take_stream_url"])
        assert sr.status_code in (200, 206)
        assert len(sr.content) > 4096
