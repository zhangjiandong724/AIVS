from __future__ import annotations

import math
import struct
import subprocess
import time
import wave
from pathlib import Path

from PIL import Image, ImageDraw

from app.core.media_probe import find_media_binary
from app.models.domain import Shot, ShotTake, utc_now_iso


def _wait_job(client, job_id: str, timeout_sec: float = 120.0) -> dict:
    deadline = time.perf_counter() + timeout_sec
    last: dict = {}
    while time.perf_counter() < deadline:
        r = client.get(f"/api/v1/jobs/{job_id}")
        assert r.status_code == 200, r.text
        last = r.json()
        if last["status"] in ("succeeded", "failed", "cancelled"):
            return last
        time.sleep(0.3)
    raise AssertionError(f"任务 {job_id} 超时：{last}")


def _make_voice_wav(path: Path, duration_s: float = 9.0) -> None:
    sr = 48000
    n = int(sr * duration_s)
    buf = bytearray()
    for i in range(n):
        t = i / sr
        cycle = t % 3.0
        if cycle < 2.2:
            env = min(1.0, cycle / 0.05) * min(1.0, (2.2 - cycle) / 0.05)
            v = (
                0.52 * math.sin(2 * math.pi * 180.0 * t)
                + 0.28 * math.sin(2 * math.pi * 510.0 * t)
                + 0.14 * math.sin(2 * math.pi * 1020.0 * t)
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
    im = Image.new("RGB", (720, 1280), (22, 26, 36))
    d = ImageDraw.Draw(im)
    d.rectangle([120, 240, 600, 1020], fill=(48, 54, 68), outline=(242, 201, 76), width=10)
    d.ellipse([230, 420, 490, 680], fill=(242, 201, 76), outline=(255, 255, 255), width=6)
    for y in range(740, 940, 28):
        d.line([(180, y), (540, y)], fill=(230, 236, 245), width=4)
    im.save(path, format="PNG")


def _make_black_frame_video_or_still(path_mp4: Path, path_png: Path) -> Path:
    """优先使用 FFmpeg 生成真实全黑 MP4 测试镜头，无 ffmpeg 时回退纯黑 PNG。"""
    ffmpeg_bin = find_media_binary("ffmpeg")
    if ffmpeg_bin:
        proc = subprocess.run(
            [
                ffmpeg_bin,
                "-hide_banner",
                "-y",
                "-f",
                "lavfi",
                "-i",
                "color=c=black:s=720x1280:r=24:d=2.5",
                "-c:v",
                "libx264",
                "-pix_fmt",
                "yuv420p",
                str(path_mp4),
            ],
            capture_output=True,
            timeout=25,
            check=False,
        )
        if proc.returncode == 0 and path_mp4.is_file():
            return path_mp4
    Image.new("RGB", (720, 1280), (0, 0, 0)).save(path_png, format="PNG")
    return path_png


def test_phase4_step44_dual_layer_qc_redteam_black_and_safezone_rework(client, db_session, tmp_path: Path) -> None:
    product_img = tmp_path / "aurora_product.png"
    _make_product_still(product_img)
    m_product = client.post(
        "/api/v1/media/mount",
        json={"path": str(product_img), "license_status": "owned"},
    ).json()["media"]["id"]

    black_path = _make_black_frame_video_or_still(tmp_path / "black_shot.mp4", tmp_path / "black_shot.png")
    m_black = client.post(
        "/api/v1/media/mount",
        json={"path": str(black_path), "license_status": "owned"},
    ).json()["media"]["id"]

    voice_path = tmp_path / "voice_9s.wav"
    _make_voice_wav(voice_path, duration_s=9.0)
    m_voice = client.post(
        "/api/v1/media/mount",
        json={"path": str(voice_path), "license_status": "owned"},
    ).json()["media"]["id"]

    p = client.post(
        "/api/v1/projects",
        json={
            "title": "AURORA X1 Phase4 双层自动质检红队测试",
            "blueprint_type": "product_ad",
            "intake_source": "brief",
            "target_platform": "douyin",
            "aspect_ratio": "9:16",
            "target_duration_ms": 9000,
            "goal": "高客单转化",
            "brief_text": "验证 Phase 4 红线 #4：黑帧镜头 + 抖音底部遮挡区字幕 100% 精准定位与局部返工闭环。",
            "budget_cap_cny": 150.0,
        },
    )
    assert p.status_code == 201, p.text
    pid = p.json()["id"]

    # 1. 红队负面用例 A：无 V1 镜头时间轴 -> 409 NO_TIMELINE_CLIPS
    r_empty = client.post(f"/api/v1/projects/{pid}/qc/run")
    assert r_empty.status_code == 409, r_empty.text
    assert r_empty.json()["error"]["detail"]["reason"] == "NO_TIMELINE_CLIPS"

    # 2. 绑定圣经锚图 + 三句脚本（拆出 3 个原子镜）+ Audio-Lock + 锁 Animatic
    assert (
        client.post(
            f"/api/v1/projects/{pid}/bible-assets",
            json={
                "asset_type": "product",
                "name": "AURORA X1",
                "canonical_prompt": "黑金机身旗舰咖啡机",
                "anchor_media_ids": [m_product],
                "locked": True,
            },
        ).status_code
        == 201
    )

    vid = client.post(
        f"/api/v1/projects/{pid}/plans/manual",
        json={
            "script_text": "黑金光刀划过旗舰机身。十五巴黄金压力瞬间萃出浓醇油脂。立即点击下方预约旗舰首发。",
        },
    ).json()["id"]

    r_al = client.post(
        f"/api/v1/projects/{pid}/plans/{vid}/audio-lock",
        json={"source_mode": "uploaded_voice", "uploaded_audio_media_id": m_voice, "include_bgm": True},
    )
    assert r_al.status_code == 200, r_al.text
    shots = r_al.json()["shots"]
    assert len(shots) == 3, f"预期 3 个镜头，实际 {len(shots)}"

    # 按工业状态机推进至 ANIMATIC_REVIEW 并锁定动态预演（确保单镜重抽合法通过 Animatic-First 守卫）
    for stg in ("BIBLE_LOCKED", "SCRIPT_APPROVED", "AUDIO_LOCKED", "ANIMATIC_REVIEW"):
        r_tr = client.post(f"/api/v1/projects/{pid}/transition", json={"target_stage": stg})
        assert r_tr.status_code == 200, r_tr.text
    assert client.post(f"/api/v1/projects/{pid}/lock-animatic", json={"locked": True}).status_code == 200

    # 3. Phase 4 红线 #4 故障注入：
    #    - Shot #1: 正常商品锚图
    #    - Shot #2: 故意注入真实 FFmpeg 2.5s 全黑 MP4 视频作为定稿 Take！
    #    - Shot #3: 正常商品锚图，但字幕故意移入抖音底部遮挡区 y=0.88 (>= 0.78)！
    shot1, shot2, shot3 = shots[0], shots[1], shots[2]
    assert client.put(f"/api/v1/projects/{pid}/shots/{shot1['id']}/frames", json={"keyframe_media_id": m_product}).status_code == 200
    assert client.put(f"/api/v1/projects/{pid}/shots/{shot2['id']}/frames", json={"keyframe_media_id": m_product}).status_code == 200
    assert client.put(f"/api/v1/projects/{pid}/shots/{shot3['id']}/frames", json={"keyframe_media_id": m_product}).status_code == 200

    # 为第 #2 镜挂载一条真实全黑 MP4 定稿 Take，让 Timeline IR V1 真实消费全黑视频流触发 FFmpeg blackdetect！
    bad_take = ShotTake(
        shot_id=shot2["id"],
        take_no=1,
        provider="redteam_black_inject",
        model_name="black_video_injector",
        tier="draft_720p",
        seed=404,
        raw_media_id=m_black,
        is_selected=1,
        is_wasted=0,
        cost_cny=0.0,
        created_at=utc_now_iso(),
    )
    db_session.add(bad_take)
    db_session.flush()
    s2_orm = db_session.get(Shot, shot2["id"])
    assert s2_orm is not None
    s2_orm.selected_take_id = bad_take.id
    db_session.commit()

    # 编译 6 轨 Timeline IR 并完成三轨 -14 LUFS 混音
    assert client.post(f"/api/v1/projects/{pid}/timeline/compile", json={"auto_populate_sfx": True}).status_code == 200
    mix_job = _wait_job(client, client.post(f"/api/v1/projects/{pid}/timeline/mix-master").json()["job_id"])
    assert mix_job["status"] == "succeeded", mix_job

    # 将第 #3 镜字幕故意拖进抖音底部遮挡禁区（0.88 > 0.78）
    r_sub_bad = client.patch(
        f"/api/v1/projects/{pid}/qc/subtitle-position",
        json={"shot_id": shot3["id"], "safe_zone_y_norm": 0.88},
    )
    assert r_sub_bad.status_code == 200, r_sub_bad.text
    assert r_sub_bad.json()["after_y_norm"] == 0.88

    # 4. 运行双层自动 QC：验证 100% 精准定位第 #2 镜黑帧 + 第 #3 镜抖音底部遮挡！
    r_qc1 = client.post(f"/api/v1/projects/{pid}/qc/run")
    assert r_qc1.status_code == 201, r_qc1.text
    qc1 = r_qc1.json()
    assert qc1["overall_passed"] is False
    assert qc1["hard_gate_passed"] is False
    assert qc1["total_shots"] == 3
    assert qc1["passed_shots"] == 1
    assert qc1["failed_shots"] == 2
    assert qc1["audio_summary"]["passed"] is True

    black_issues = [i for i in qc1["issues"] if i["code"] == "BLACK_FRAME_DETECTED"]
    safezone_issues = [i for i in qc1["issues"] if i["code"] == "SAFE_ZONE_SUBTITLE_BLOCKED"]
    assert len(black_issues) == 1, qc1["issues"]
    assert black_issues[0]["shot_index"] == 2
    assert black_issues[0]["shot_id"] == shot2["id"]
    assert black_issues[0]["recommended_action"] == "regenerate_shot_takes"

    assert len(safezone_issues) == 1, qc1["issues"]
    assert safezone_issues[0]["shot_index"] == 3
    assert safezone_issues[0]["shot_id"] == shot3["id"]
    assert safezone_issues[0]["recommended_action"] == "fix_subtitle_safe_zone"

    # 5. 一键执行 Shot-Level 局部返工：
    #    5a) 第 #2 镜黑帧 -> 真实派发单镜重抽任务（仅重抽 shot2）
    r_rw_black = client.post(
        f"/api/v1/projects/{pid}/qc/rework",
        json={"report_id": qc1["report_id"], "issue_id": black_issues[0]["issue_id"], "dispatch_live_job": True},
    )
    assert r_rw_black.status_code == 201, r_rw_black.text
    rw_black = r_rw_black.json()
    assert rw_black["status"] == "dispatched"
    assert rw_black["shot_index"] == 2
    assert rw_black["shot_id"] == shot2["id"]
    assert rw_black["job_id"]
    rework_job = _wait_job(client, rw_black["job_id"])
    assert rework_job["status"] == "succeeded", rework_job

    #    5b) 第 #3 镜字幕遮挡 -> 一键归位至抖音黄金安全带（y=0.71）
    r_rw_sub = client.post(
        f"/api/v1/projects/{pid}/qc/rework",
        json={"report_id": qc1["report_id"], "issue_id": safezone_issues[0]["issue_id"]},
    )
    assert r_rw_sub.status_code == 201, r_rw_sub.text
    rw_sub = r_rw_sub.json()
    assert rw_sub["status"] == "completed"
    assert rw_sub["shot_index"] == 3
    assert rw_sub["after_value"] == "y=0.71"

    # 6. 选中刚才局部返工新生成的健康视频 Take（把原黑帧 Take 标废）并重新编译复检 -> 必须 100% 全绿 PASS！
    vf_after = client.get(f"/api/v1/projects/{pid}/video-factory").json()
    s2_vf = next(s for s in vf_after["shots"] if s["shot_id"] == shot2["id"])
    new_healthy_take = next(t for t in s2_vf["takes"] if t["id"] != bad_take.id)
    r_sel = client.post(f"/api/v1/projects/{pid}/shots/{shot2['id']}/takes/{new_healthy_take['id']}/select")
    assert r_sel.status_code == 200, r_sel.text
    assert client.post(f"/api/v1/projects/{pid}/timeline/compile", json={"auto_populate_sfx": True}).status_code == 200

    r_qc2 = client.post(f"/api/v1/projects/{pid}/qc/run")
    assert r_qc2.status_code == 201, r_qc2.text
    qc2 = r_qc2.json()
    assert qc2["overall_passed"] is True, qc2["issues"]
    assert qc2["hard_gate_passed"] is True
    assert qc2["critical_count"] == 0
    assert qc2["failed_shots"] == 0
    assert qc2["passed_shots"] == 3
    assert qc2["soft_vlm_score"] >= 85.0

    # 核验总览台账包含 2 次质检历史与 2 条返工记录
    r_ov = client.get(f"/api/v1/projects/{pid}/qc")
    assert r_ov.status_code == 200, r_ov.text
    ov = r_ov.json()
    assert len(ov["history"]) == 2
    assert len(ov["rework_tasks"]) == 2
