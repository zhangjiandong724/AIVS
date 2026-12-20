from __future__ import annotations

import subprocess
import time
import zlib
import struct
from pathlib import Path

import pytest

from app.core.media_probe import find_media_binary


def _make_multicut_video(path: Path) -> None:
    """用本机真实 FFmpeg 合成 6.0s 含 2 处 RGB24 硬切（2.0s / 4.0s）+ 1.6s-2.4s 静音气口的商业参考片。"""
    ff = find_media_binary("ffmpeg")
    if not ff:
        pytest.skip("本机未检测到 ffmpeg，跳过真视频拆解测试")
    cmd = [
        ff, "-y", "-hide_banner", "-loglevel", "error",
        "-f", "lavfi", "-i", "color=c=#e11d48:s=640x360:d=2:r=25",
        "-f", "lavfi", "-i", "color=c=#2563eb:s=640x360:d=2:r=25",
        "-f", "lavfi", "-i", "color=c=#10b981:s=640x360:d=2:r=25",
        "-f", "lavfi", "-i", "sine=f=440:d=1.6",
        "-f", "lavfi", "-i", "anullsrc=r=44100:cl=mono:d=0.8",
        "-f", "lavfi", "-i", "sine=f=660:d=3.6",
        "-filter_complex", "[0:v][1:v][2:v]concat=n=3:v=1:a=0[v];[3:a][4:a][5:a]concat=n=3:v=0:a=1[a]",
        "-map", "[v]", "-map", "[a]",
        "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest",
        str(path),
    ]
    subprocess.run(cmd, check=True)


def _make_single_take_silent_video(path: Path) -> None:
    """合成 9.0s 一镜到底（0 物理硬切、无音轨）参考视频，验证虚拟节拍标注且不伪造硬切数。"""
    ff = find_media_binary("ffmpeg")
    if not ff:
        pytest.skip("本机未检测到 ffmpeg")
    cmd = [
        ff, "-y", "-hide_banner", "-loglevel", "error",
        "-f", "lavfi", "-i", "color=c=#111827:s=640x360:d=9:r=25",
        "-an", "-c:v", "libx264", "-pix_fmt", "yuv420p",
        str(path),
    ]
    subprocess.run(cmd, check=True)


def _write_dummy_png(path: Path) -> None:
    def _chunk(tag: bytes, data: bytes) -> bytes:
        return struct.pack("!I", len(data)) + tag + data + struct.pack("!I", zlib.crc32(tag + data) & 0xFFFFFFFF)

    ihdr = struct.pack("!IIBBBBB", 4, 4, 8, 2, 0, 0, 0)
    raw = b"".join(b"\x00" + b"\x20\x22\x28" * 4 for _ in range(4))
    idat = zlib.compress(raw)
    path.write_bytes(b"\x89PNG\r\n\x1a\n" + _chunk(b"IHDR", ihdr) + _chunk(b"IDAT", idat) + _chunk(b"IEND", b""))


def _create_project(client, *, title: str = "极光咖啡机参考拆解项目", budget_cap_cny: float = 150.0) -> str:
    resp = client.post(
        "/api/v1/projects",
        json={
            "title": title,
            "blueprint_type": "product_ad",
            "intake_source": "reference_video",
            "target_platform": "douyin",
            "aspect_ratio": "9:16",
            "target_duration_ms": 30000,
            "goal": "品牌声量",
            "brief_text": "原始需求：突出钛合金机身金属拉丝质感与高压萃油微距。",
            "budget_cap_cny": budget_cap_cny,
        },
    )
    assert resp.status_code == 201, resp.text
    return resp.json()["id"]


def _wait_analysis(client, project_id: str, analysis_id: str, timeout_s: float = 15.0) -> dict:
    deadline = time.perf_counter() + timeout_s
    last = {}
    while time.perf_counter() < deadline:
        r = client.get(f"/api/v1/projects/{project_id}/reference-analysis/{analysis_id}")
        assert r.status_code == 200, r.text
        last = r.json()
        if last["status"] in ("succeeded", "failed", "cancelled"):
            return last
        time.sleep(0.15)
    raise AssertionError(f"参考片拆解超时未终态：{last}")


def test_reference_analysis_real_multicut_video_e2e(client, tmp_path: Path) -> None:
    video_path = tmp_path / "commercial_ref_3cuts.mp4"
    _make_multicut_video(video_path)

    project_id = _create_project(client)
    mount = client.post(
        "/api/v1/media/mount",
        json={"path": str(video_path), "license_status": "owned", "license_holder": "AIVS自制参考片"},
    )
    assert mount.status_code == 201, mount.text
    media_id = mount.json()["media"]["id"]

    queued = client.post(
        f"/api/v1/projects/{project_id}/reference-analysis",
        json={
            "media_id": media_id,
            "scene_threshold": 0.25,
            "custom_focus": "重点核对红切蓝等亮度硬切点与1.6秒静音气口",
            "model_tier": "balanced",
        },
    )
    assert queued.status_code == 202, queued.text
    q_data = queued.json()
    analysis_id = q_data["analysis_id"]
    assert q_data["sse_url"].endswith(f"job_id={analysis_id}")

    rec = _wait_analysis(client, project_id, analysis_id)
    assert rec["status"] == "succeeded", rec
    assert rec["progress_pct"] == 100

    res = rec["result"]
    assert res is not None
    # 1. 真实物理硬切校验：精确捕获 2.0s 和 4.0s 两处硬切，形成 3 段无断缝镜头
    assert res["hard_cut_count"] == 2
    assert res["total_beats"] == 3
    beats = res["beats"]
    assert beats[0]["start_ms"] == 0
    assert abs(beats[0]["end_ms"] - 2000) <= 120
    assert abs(beats[1]["end_ms"] - 4000) <= 120
    assert beats[-1]["end_ms"] == res["video_meta"]["duration_ms"]
    for i in range(1, len(beats)):
        assert beats[i]["start_ms"] == beats[i - 1]["end_ms"]

    # 2. 前 3 秒钩子检测
    assert res["hook"]["cuts_in_hook"] == 1
    assert res["hook"]["first_cut_ms"] is not None
    assert abs(res["hook"]["first_cut_ms"] - 2000) <= 120

    # 3. 声学 EBU R128 + 静音气口真实检测
    audio = res["audio_cadence"]
    assert audio["has_audio"] is True
    assert audio["integrated_lufs"] is not None
    assert -35.0 <= audio["integrated_lufs"] <= -5.0
    assert len(audio["silence_segments"]) >= 1
    s0 = audio["silence_segments"][0]
    assert abs(s0["start_ms"] - 1600) <= 220
    assert abs(s0["end_ms"] - 2400) <= 220

    # 4. 每镜真实中点缩略图可读且为合法 JPEG
    for idx in (1, 2, 3):
        thumb = client.get(f"/api/v1/projects/{project_id}/reference-analysis/{analysis_id}/beats/{idx}/frame")
        assert thumb.status_code == 200
        assert thumb.headers["content-type"].startswith("image/jpeg")
        assert thumb.content[:2] == b"\xff\xd8"

    # 5. 算力账本精准入账对账（误差 ¥0.00）
    costs = client.get(f"/api/v1/projects/{project_id}/costs").json()
    vision_costs = [c for c in costs if c["adapter_type"] == "vision" and c["job_id"] == analysis_id]
    assert len(vision_costs) == 1
    assert round(vision_costs[0]["amount_cny"], 4) == round(res["cost_cny"], 4)

    # 6. 列表历史可查询 + 一键幂等注入项目简报（重复点两次不重复叠加）
    hist = client.get(f"/api/v1/projects/{project_id}/reference-analysis").json()
    assert len(hist) == 1 and hist[0]["analysis_id"] == analysis_id

    ap1 = client.post(f"/api/v1/projects/{project_id}/reference-analysis/{analysis_id}/apply-to-brief")
    assert ap1.status_code == 200, ap1.text
    ap2 = client.post(f"/api/v1/projects/{project_id}/reference-analysis/{analysis_id}/apply-to-brief")
    assert ap2.status_code == 200, ap2.text
    brief_final = ap2.json()["brief_text"]
    assert "原始需求：突出钛合金机身金属拉丝质感与高压萃油微距。" in brief_final
    assert brief_final.count("--- AIVS 参考片节奏骨架（自动注入） ---") == 1


def test_reference_analysis_single_take_silent_virtual_cadence(client, tmp_path: Path) -> None:
    video_path = tmp_path / "single_take_silent.mp4"
    _make_single_take_silent_video(video_path)

    project_id = _create_project(client, title="一镜到底无声参考测试")
    mount = client.post(
        "/api/v1/media/mount",
        json={"path": str(video_path), "license_status": "owned"},
    )
    media_id = mount.json()["media"]["id"]

    q = client.post(
        f"/api/v1/projects/{project_id}/reference-analysis",
        json={"media_id": media_id},
    )
    assert q.status_code == 202, q.text
    rec = _wait_analysis(client, project_id, q.json()["analysis_id"])
    assert rec["status"] == "succeeded", rec
    res = rec["result"]
    assert res["hard_cut_count"] == 0
    assert res["audio_cadence"]["has_audio"] is False
    assert res["total_beats"] == 3
    assert all(b["cut_type"] == "virtual_cadence" for b in res["beats"])


def test_redteam_non_video_and_missing_file_rejected(client, tmp_path: Path) -> None:
    project_id = _create_project(client, title="红队非法媒体拦截测试")

    # 1. PNG 图片不允许送入视频拆解（422 INVALID_REFERENCE_MEDIA，零入账）
    png_path = tmp_path / "still.png"
    _write_dummy_png(png_path)
    m_png = client.post("/api/v1/media/mount", json={"path": str(png_path), "license_status": "owned"})
    assert m_png.status_code == 201
    bad = client.post(
        f"/api/v1/projects/{project_id}/reference-analysis",
        json={"media_id": m_png.json()["media"]["id"]},
    )
    assert bad.status_code == 422
    assert bad.json()["error"]["code"] == "INVALID_REFERENCE_MEDIA"

    # 2. 物理文件已掉盘的视频不允许入队（409 CONFLICT，零入账）
    vid_path = tmp_path / "vanished.mp4"
    _make_single_take_silent_video(vid_path)
    m_vid = client.post("/api/v1/media/mount", json={"path": str(vid_path), "license_status": "owned"})
    assert m_vid.status_code == 201
    vid_path.unlink()

    missing = client.post(
        f"/api/v1/projects/{project_id}/reference-analysis",
        json={"media_id": m_vid.json()["media"]["id"]},
    )
    assert missing.status_code == 409
    assert client.get(f"/api/v1/projects/{project_id}/costs").json() == []


def test_redteam_budget_circuit_breaker_blocks_reference_analysis(client, tmp_path: Path) -> None:
    video_path = tmp_path / "budget_block.mp4"
    _make_single_take_silent_video(video_path)

    # 将预算红线压低至 ¥0.01，9 秒视频 Vision 预估费用约 ¥0.09 必须触发 402 硬熔断
    project_id = _create_project(client, title="红队预算熔断测试", budget_cap_cny=0.01)
    m = client.post("/api/v1/media/mount", json={"path": str(video_path), "license_status": "owned"})
    media_id = m.json()["media"]["id"]

    blocked = client.post(
        f"/api/v1/projects/{project_id}/reference-analysis",
        json={"media_id": media_id},
    )
    assert blocked.status_code == 402, blocked.text
    assert blocked.json()["error"]["code"] == "BUDGET_CIRCUIT_BREAKER"
    assert client.get(f"/api/v1/projects/{project_id}/reference-analysis").json() == []
    assert client.get(f"/api/v1/projects/{project_id}/costs").json() == []


def test_redteam_cross_project_isolation_and_invalid_beat_frame(client, tmp_path: Path) -> None:
    video_path = tmp_path / "iso_ref.mp4"
    _make_multicut_video(video_path)

    proj_a = _create_project(client, title="隔离项目 A")
    proj_b = _create_project(client, title="隔离项目 B")
    m = client.post("/api/v1/media/mount", json={"path": str(video_path), "license_status": "owned"})
    q = client.post(f"/api/v1/projects/{proj_a}/reference-analysis", json={"media_id": m.json()["media"]["id"]})
    aid = q.json()["analysis_id"]
    rec = _wait_analysis(client, proj_a, aid)
    assert rec["status"] == "succeeded"

    # 跨项目 B 读取项目 A 拆解记录与帧图必须 404
    assert client.get(f"/api/v1/projects/{proj_b}/reference-analysis/{aid}").status_code == 404
    assert client.get(f"/api/v1/projects/{proj_b}/reference-analysis/{aid}/beats/1/frame").status_code == 404
    assert client.post(f"/api/v1/projects/{proj_b}/reference-analysis/{aid}/apply-to-brief").status_code == 404
    # 越界镜头索引必须 404
    assert client.get(f"/api/v1/projects/{proj_a}/reference-analysis/{aid}/beats/999/frame").status_code == 404
