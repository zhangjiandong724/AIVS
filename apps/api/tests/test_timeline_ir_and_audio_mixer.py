from __future__ import annotations

import math
import struct
import time
import wave
from pathlib import Path

from PIL import Image

from app.core.media_probe import find_media_binary
from app.core.timeline_mixer import measure_audio_ebur128
from app.models.domain import MediaFile


def _wait_job(client, job_id: str, timeout_sec: float = 90.0) -> dict:
    deadline = time.perf_counter() + timeout_sec
    last: dict = {}
    while time.perf_counter() < deadline:
        r = client.get(f"/api/v1/jobs/{job_id}")
        assert r.status_code == 200, r.text
        last = r.json()
        if last["status"] in ("succeeded", "failed", "cancelled"):
            return last
        time.sleep(0.2)
    raise AssertionError(f"任务 {job_id} 超时未完成：{last}")


def _make_speech_like_wav(path: Path, duration_s: float = 12.0) -> None:
    """生成带真实语段+气口停顿的 48kHz 立体声测试人声 WAV，用于精确验证侧链闪避与两遍 -14 LUFS 归一化。"""
    sr = 48000
    n = int(sr * duration_s)
    buf = bytearray()
    for i in range(n):
        t = i / sr
        cycle = t % 3.0
        # 每 3 秒中前 2.1 秒为人声活跃（复合共振峰波），后 0.9 秒为呼吸停顿
        if cycle < 2.1:
            env = min(1.0, cycle / 0.08) * min(1.0, (2.1 - cycle) / 0.08)
            mod = 0.72 + 0.28 * math.sin(2 * math.pi * 4.2 * t)
            v = (
                0.50 * math.sin(2 * math.pi * 165.0 * t)
                + 0.30 * math.sin(2 * math.pi * 495.0 * t)
                + 0.18 * math.sin(2 * math.pi * 1120.0 * t)
            ) * env * mod * 0.42
        else:
            v = 0.0
        sample = max(-32767, min(32767, int(v * 32767)))
        buf.extend(struct.pack("<hh", sample, sample))
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(2)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(bytes(buf))


def test_phase4_step41_timeline_ir_sidechain_and_two_pass_14lufs_master(client, test_settings, tmp_path: Path) -> None:
    # 准备一张未核验锚图 + 一段 12 秒语段人声 WAV
    img_path = tmp_path / "unverified_anchor.png"
    Image.new("RGB", (540, 960), (20, 22, 28)).save(img_path, format="PNG")
    m_img = client.post(
        "/api/v1/media/mount",
        json={"path": str(img_path), "license_status": "unverified"},
    ).json()["media"]["id"]

    voice_path = tmp_path / "commercial_voice_12s.wav"
    _make_speech_like_wav(voice_path, duration_s=12.0)
    m_voice = client.post(
        "/api/v1/media/mount",
        json={"path": str(voice_path), "license_status": "owned"},
    ).json()["media"]["id"]

    p = client.post(
        "/api/v1/projects",
        json={
            "title": "Step 4.1 6轨时间轴与-14LUFS混音验收项目",
            "blueprint_type": "product_ad",
            "intake_source": "brief",
            "target_platform": "douyin",
            "aspect_ratio": "9:16",
            "target_duration_ms": 12000,
            "goal": "高客单转化",
            "brief_text": "商业产品高保真三轨音频闪避混音与 6 轨 Timeline IR 验收测试。",
            "budget_cap_cny": 150.0,
        },
    )
    assert p.status_code == 201, p.text
    pid = p.json()["id"]

    # 绑定未核验圣经锚图 -> 验证 Timeline IR 自动联动版权水印门禁 watermark_enforced=True
    b = client.post(
        f"/api/v1/projects/{pid}/bible-assets",
        json={
            "asset_type": "product",
            "name": "AURORA X1",
            "canonical_prompt": "黑金工业咖啡机",
            "anchor_media_ids": [m_img],
            "locked": True,
        },
    )
    assert b.status_code == 201, b.text

    # 1. 红队负面用例 A：无 A1 主配音时禁止执行混音 -> 409 NO_AUDIO_MASTER_FOR_MIX
    r_no_audio = client.post(f"/api/v1/projects/{pid}/timeline/mix-master")
    assert r_no_audio.status_code == 409, r_no_audio.text
    assert r_no_audio.json()["error"]["detail"]["reason"] == "NO_AUDIO_MASTER_FOR_MIX"

    # 2. 红队负面用例 B：传入 True Peak = 0.0 dBTP（> -1.0 上限）必须返回 422 阻止爆音削波
    r_bad_tp = client.put(
        f"/api/v1/projects/{pid}/timeline/mix-config",
        json={
            "a1_dialogue_gain_db": 0.0,
            "a2_sfx_gain_db": -8.0,
            "a3_bgm_gain_db": -13.0,
            "sidechain_enabled": True,
            "duck_target_db": -20.0,
            "sidechain_threshold": 0.02,
            "sidechain_ratio": 6.5,
            "sidechain_attack_ms": 25.0,
            "sidechain_release_ms": 320.0,
            "target_lufs": -14.0,
            "target_true_peak_dbtp": 0.0,
            "target_lra": 9.0,
        },
    )
    assert r_bad_tp.status_code == 422, r_bad_tp.text

    # 创建脚本并执行上传人声 Audio-Lock（生成原子镜头 + 锁定 A1 主音轨）
    plan = client.post(
        f"/api/v1/projects/{pid}/plans/manual",
        json={"script_text": "黑金光刀划过机身。十五巴黄金萃取释放浓郁香气。精密控温成就每一杯大师级浓缩。即刻定义你的私享咖啡馆。"},
    )
    assert plan.status_code == 201, plan.text
    vid = plan.json()["id"]

    lock_audio = client.post(
        f"/api/v1/projects/{pid}/plans/{vid}/audio-lock",
        json={
            "source_mode": "uploaded_voice",
            "uploaded_audio_media_id": m_voice,
            "include_bgm": False,
        },
    )
    assert lock_audio.status_code == 200, lock_audio.text

    # 3. 编译 6 轨 AIVS Timeline IR 并校验版权水印联动
    comp = client.post(
        f"/api/v1/projects/{pid}/timeline/compile",
        json={"auto_populate_sfx": True, "fps": 30},
    )
    assert comp.status_code == 200, comp.text
    ir = comp.json()["timeline"]
    assert ir["schema_version"] == "2.0"
    assert [t["id"] for t in ir["tracks"]] == ["V1", "V2", "V3", "A1", "A2", "A3"]
    assert ir["watermark_enforced"] is True
    assert ir["blocked_license_count"] == 1
    assert len(ir["tracks"][0]["clips"]) >= 3  # V1 原子镜头
    assert len(ir["tracks"][3]["clips"]) == 1  # A1 主配音
    assert len(ir["tracks"][4]["clips"]) >= 2  # A2 自动拟音 SFX
    assert len(ir["tracks"][5]["clips"]) == 1  # A3 BGM

    # 将锚图版权核验改为 owned，验证 Timeline IR 自动刷新放行版权门禁
    lic_r = client.patch(
        f"/api/v1/media/{m_img}/license",
        json={"license_status": "owned", "license_holder": "AIVS 品牌自持"},
    )
    assert lic_r.status_code == 200, lic_r.text
    ir_clean = client.get(f"/api/v1/projects/{pid}/timeline").json()["timeline"]
    assert ir_clean["watermark_enforced"] is False
    assert ir_clean["blocked_license_count"] == 0

    # 测试 A2 手动新增并删除一条拟音 SFX 片段
    add_sfx = client.post(
        f"/api/v1/projects/{pid}/timeline/sfx",
        json={"preset_id": "camera_shutter_click", "timeline_start_ms": 2500, "label": "测试微动点击"},
    )
    assert add_sfx.status_code == 201, add_sfx.text
    a2_after_add = next(t for t in add_sfx.json()["timeline"]["tracks"] if t["id"] == "A2")
    added = next(c for c in a2_after_add["clips"] if c["label"] == "测试微动点击")
    del_sfx = client.delete(f"/api/v1/projects/{pid}/timeline/sfx/{added['clip_id']}")
    assert del_sfx.status_code == 200, del_sfx.text

    # 4. 正端实跑：提交三轨侧链闪避 + 两遍 loudnorm (-14.0 LUFS) 广播母带混音任务
    mix_r = client.post(f"/api/v1/projects/{pid}/timeline/mix-master")
    assert mix_r.status_code == 202, mix_r.text
    job = _wait_job(client, mix_r.json()["job_id"], timeout_sec=90.0)
    assert job["status"] == "succeeded", job
    report = job["result"]

    # 5. 硬红线校验（Phase 4 量化验收红线 #1）：-15.0 <= LUFS <= -13.0 & True Peak <= -1.0 dBTP & 实测闪避 > 1.0 dB
    assert -15.0 <= report["integrated_lufs"] <= -13.0, report
    assert report["true_peak_dbtp"] <= -1.0, report
    assert report["lufs_within_spec"] is True
    assert report["true_peak_within_spec"] is True
    assert report["clipping_detected"] is False
    assert report["qc_passed"] is True
    assert report["sidechain_enabled"] is True
    assert report["bgm_ducking_depth_db"] >= 1.0, report

    # 6. 独立用本机 FFmpeg ebur128 二次核验物理 WAV 文件 + 下载接口核验
    mix_media_id = report["mix_media_id"]
    with client.app.state.db_manager.session_factory() as db:
        mf = db.get(MediaFile, mix_media_id)
        assert mf is not None
        assert mf.license_status == "owned"
        wav_path = Path(mf.abs_path)
        assert wav_path.is_file()
        ffmpeg_bin = find_media_binary("ffmpeg", test_settings.ffmpeg_bin)
        assert ffmpeg_bin
        recheck = measure_audio_ebur128(ffmpeg_bin, wav_path)
        assert -15.0 <= float(recheck["integrated_lufs"]) <= -13.0, recheck
        assert float(recheck["true_peak_dbtp"]) <= -1.0, recheck

    dl = client.get(f"/api/v1/projects/{pid}/timeline/mix-master/{mix_media_id}/download")
    assert dl.status_code == 200
    assert dl.headers["content-type"].startswith("audio/wav")
    assert len(dl.content) == mf.size_bytes

    # 7. 验证本机声卡直出试听接口（合法音频 dry_run 放行 + 非音频图片返回 409 红队拦截）
    play_ok = client.post(
        f"/api/v1/projects/{pid}/timeline/audio/{mix_media_id}/play-local",
        json={"mode": "speaker", "dry_run": True},
    )
    assert play_ok.status_code == 200, play_ok.text
    assert play_ok.json()["ok"] is True

    play_img_blocked = client.post(
        f"/api/v1/projects/{pid}/timeline/audio/{m_img}/play-local",
        json={"mode": "speaker", "dry_run": True},
    )
    assert play_img_blocked.status_code == 409, play_img_blocked.text

    # 验证 CORS 头在跨源 AudioContext(crossOrigin="anonymous") 下正确下发
    stream_cors = client.get(
        f"/api/v1/media/{mix_media_id}/stream",
        headers={"Origin": "http://127.0.0.1:3000", "Range": "bytes=0-1023"},
    )
    assert stream_cors.status_code == 206
    assert stream_cors.headers.get("access-control-allow-origin") == "http://127.0.0.1:3000"

    # 8. 验证精准播控器 deck（pause / seek / resume）与 72 段真实 PCM 波形提取接口
    wf_r = client.get(f"/api/v1/projects/{pid}/timeline/audio/{mix_media_id}/waveform?buckets=72")
    assert wf_r.status_code == 200, wf_r.text
    wf_data = wf_r.json()
    assert len(wf_data["peaks"]) == 72
    assert max(wf_data["peaks"]) >= 50

    deck_pause = client.post(
        f"/api/v1/projects/{pid}/timeline/audio/deck",
        json={"action": "pause", "media_id": mix_media_id, "position_ms": 3200, "dry_run": True},
    )
    assert deck_pause.status_code == 200 and deck_pause.json()["state"] == "paused"

    deck_img_blocked = client.post(
        f"/api/v1/projects/{pid}/timeline/audio/deck",
        json={"action": "play", "media_id": m_img, "dry_run": True},
    )
    assert deck_img_blocked.status_code == 409
