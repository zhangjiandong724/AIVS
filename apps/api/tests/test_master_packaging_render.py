from __future__ import annotations

import math
import struct
import time
import wave
from pathlib import Path

from PIL import Image, ImageDraw

from app.core.media_probe import probe_media_file
from app.models.domain import MediaFile


def _wait_job(client, job_id: str, timeout_sec: float = 180.0) -> dict:
    deadline = time.perf_counter() + timeout_sec
    last: dict = {}
    while time.perf_counter() < deadline:
        r = client.get(f"/api/v1/jobs/{job_id}")
        assert r.status_code == 200, r.text
        last = r.json()
        if last["status"] in ("succeeded", "failed", "cancelled"):
            return last
        time.sleep(0.35)
    raise AssertionError(f"任务 {job_id} 超时：{last}")


def _make_voice_wav(path: Path, duration_s: float = 6.0) -> None:
    sr = 48000
    n = int(sr * duration_s)
    buf = bytearray()
    for i in range(n):
        t = i / sr
        cycle = t % 2.0
        if cycle < 1.5:
            env = min(1.0, cycle / 0.05) * min(1.0, (1.5 - cycle) / 0.05)
            v = (
                0.52 * math.sin(2 * math.pi * 175.0 * t)
                + 0.30 * math.sin(2 * math.pi * 510.0 * t)
                + 0.16 * math.sin(2 * math.pi * 1050.0 * t)
            ) * env * 0.44
        else:
            v = 0.0
        s = max(-32767, min(32767, int(v * 32767)))
        buf.extend(struct.pack("<hh", s, s))
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(2)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(bytes(buf))


def _make_product_still(path: Path) -> None:
    im = Image.new("RGB", (720, 1280), (18, 20, 26))
    d = ImageDraw.Draw(im)
    d.rectangle([150, 280, 570, 960], fill=(38, 42, 52), outline=(242, 201, 76), width=8)
    d.ellipse([260, 450, 460, 650], fill=(242, 201, 76))
    im.save(path, format="PNG")


def test_phase4_step42_multiaspect_packaging_and_copyright_watermark_gate(client, test_settings, tmp_path: Path) -> None:
    img_path = tmp_path / "product_hero.png"
    _make_product_still(img_path)
    m_img = client.post(
        "/api/v1/media/mount",
        json={"path": str(img_path), "license_status": "unverified"},
    ).json()["media"]["id"]

    voice_path = tmp_path / "voice_6s.wav"
    _make_voice_wav(voice_path, duration_s=6.0)
    m_voice = client.post(
        "/api/v1/media/mount",
        json={"path": str(voice_path), "license_status": "owned"},
    ).json()["media"]["id"]

    p = client.post(
        "/api/v1/projects",
        json={
            "title": "AURORA X1 多比例母版验收测试",
            "blueprint_type": "product_ad",
            "intake_source": "brief",
            "target_platform": "douyin",
            "aspect_ratio": "9:16",
            "target_duration_ms": 6000,
            "goal": "高客单转化",
            "brief_text": "多比例商业包装与版权水印硬门禁验收项目。",
            "budget_cap_cny": 150.0,
        },
    )
    assert p.status_code == 201, p.text
    pid = p.json()["id"]

    # 1. 红队负面用例 A：无任何 V1 分镜片段 -> 409 NO_TIMELINE_CLIPS
    r_empty = client.post(
        f"/api/v1/projects/{pid}/masters/render",
        json={"aspects": ["9:16"], "template_id": "obsidian_gold_luxury"},
    )
    assert r_empty.status_code == 409, r_empty.text
    assert r_empty.json()["error"]["detail"]["reason"] == "NO_TIMELINE_CLIPS"

    # 绑定未核验锚图 + 创建脚本 + Audio-Lock + 绑定关键帧 + 三轨 -14 LUFS 混音
    assert (
        client.post(
            f"/api/v1/projects/{pid}/bible-assets",
            json={
                "asset_type": "product",
                "name": "AURORA X1",
                "canonical_prompt": "黑金机身",
                "anchor_media_ids": [m_img],
                "locked": True,
            },
        ).status_code
        == 201
    )

    vid = client.post(
        f"/api/v1/projects/{pid}/plans/manual",
        json={"script_text": "黑金光刀划过机身。十五巴黄金萃取成就大师风味。"},
    ).json()["id"]

    lock_r = client.post(
        f"/api/v1/projects/{pid}/plans/{vid}/audio-lock",
        json={"source_mode": "uploaded_voice", "uploaded_audio_media_id": m_voice, "include_bgm": False},
    )
    assert lock_r.status_code == 200, lock_r.text
    for shot in lock_r.json()["shots"]:
        assert (
            client.put(
                f"/api/v1/projects/{pid}/shots/{shot['id']}/frames",
                json={"keyframe_media_id": m_img},
            ).status_code
            == 200
        )

    assert client.post(f"/api/v1/projects/{pid}/timeline/compile", json={"auto_populate_sfx": True}).status_code == 200
    mix_job = _wait_job(client, client.post(f"/api/v1/projects/{pid}/timeline/mix-master").json()["job_id"])
    assert mix_job["status"] == "succeeded", mix_job

    # 2. 红队负面用例 B：存在 unverified 素材时请求干净商用母版 -> 409 UNLICENSED_MEDIA_BLOCKED
    r_blocked = client.post(
        f"/api/v1/projects/{pid}/masters/render",
        json={"aspects": ["9:16"], "template_id": "obsidian_gold_luxury", "require_clean_master": True},
    )
    assert r_blocked.status_code == 409, r_blocked.text
    assert r_blocked.json()["error"]["detail"]["reason"] == "UNLICENSED_MEDIA_BLOCKED"

    # 允许带预览水印导出 -> 必须强制 watermark_burned=True
    r_wm = client.post(
        f"/api/v1/projects/{pid}/masters/render",
        json={"aspects": ["9:16"], "template_id": "obsidian_gold_luxury", "require_clean_master": False},
    )
    assert r_wm.status_code == 202, r_wm.text
    wm_job = _wait_job(client, r_wm.json()["job_id"])
    assert wm_job["status"] == "succeeded", wm_job
    assert wm_job["result"]["watermark_burned"] is True
    assert wm_job["result"]["artifacts"][0]["watermark_burned"] is True

    # 3. 版权核验通过后：一键渲染 9:16 / 16:9 / 1:1 三规格干净商用母版并全部通过广播三检！
    assert (
        client.patch(
            f"/api/v1/media/{m_img}/license",
            json={"license_status": "owned", "license_holder": "AIVS 品牌自持"},
        ).status_code
        == 200
    )

    r_tri = client.post(
        f"/api/v1/projects/{pid}/masters/render",
        json={
            "aspects": ["9:16", "16:9", "1:1"],
            "template_id": "obsidian_gold_luxury",
            "reframe_strategy": "blur_pillarbox",
            "codec": "h264_nvenc",
            "brand_tagline": "精工黑金 · 重新定义私享咖啡馆",
            "require_clean_master": True,
            "fps": 30,
        },
    )
    assert r_tri.status_code == 202, r_tri.text
    tri_job = _wait_job(client, r_tri.json()["job_id"], timeout_sec=180.0)
    assert tri_job["status"] == "succeeded", tri_job

    batch = tri_job["result"]
    assert batch["watermark_burned"] is False
    assert batch["all_qc_passed"] is True, f"QC_FAIL: {batch['artifacts'][0]}"
    assert len(batch["artifacts"]) == 3

    expected_dims = {"9:16": (1080, 1920), "16:9": (1920, 1080), "1:1": (1080, 1080)}
    for art in batch["artifacts"]:
        ew, eh = expected_dims[art["aspect_ratio"]]
        assert art["width"] == ew and art["height"] == eh
        assert art["black_frame_count"] == 0
        assert art["integrated_lufs"] is not None and -15.0 <= art["integrated_lufs"] <= -13.0
        assert art["true_peak_dbtp"] is not None and art["true_peak_dbtp"] <= -1.0
        assert art["watermark_burned"] is False
        assert art["sync_verified"] is True, art
        assert art["has_b_frames"] == 0, art
        assert art["pts_anomalies"] == 0, art
        assert art["av_sync_delta_ms"] <= 150, art
        assert art["qc_passed"] is True

        # 独立 FFprobe 核验物理文件
        with client.app.state.db_manager.session_factory() as db:
            mf = db.get(MediaFile, art["media_id"])
            assert mf is not None
            probe = probe_media_file(Path(mf.abs_path), "video", test_settings)
            assert probe.width == ew and probe.height == eh

    # 验证下载、open-local 与 sync_audio_media_id 声画同步伴音播控接口
    ov_r = client.get(f"/api/v1/projects/{pid}/masters")
    assert ov_r.status_code == 200
    sync_aid = ov_r.json().get("sync_audio_media_id")
    assert sync_aid is not None
    sync_play = client.post(
        f"/api/v1/projects/{pid}/timeline/audio/deck",
        json={"action": "play", "media_id": sync_aid, "position_ms": 1500, "dry_run": True},
    )
    assert sync_play.status_code == 200 and sync_play.json()["state"] == "playing"

    first_mid = batch["artifacts"][0]["media_id"]
    dl = client.get(f"/api/v1/projects/{pid}/masters/{first_mid}/download")
    assert dl.status_code == 200 and dl.headers["content-type"].startswith("video/mp4")
    op = client.post(f"/api/v1/projects/{pid}/masters/{first_mid}/open-local?dry_run=true")
    assert op.status_code == 200 and op.json()["ok"] is True
