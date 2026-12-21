from __future__ import annotations

import time
from pathlib import Path

import pytest

from app.core.media_probe import find_media_binary


def _wait_animatic(client, project_id: str, render_id: str, timeout_s: float = 55.0) -> dict:
    deadline = time.perf_counter() + timeout_s
    last = {}
    while time.perf_counter() < deadline:
        r = client.get(f"/api/v1/projects/{project_id}/animatic/{render_id}")
        assert r.status_code == 200, r.text
        last = r.json()
        if last["status"] in ("succeeded", "failed", "cancelled"):
            return last
        time.sleep(0.25)
    raise AssertionError(f"Animatic 渲染超时（>{timeout_s}s）：{last}")


def _make_60s_commercial_script() -> str:
    return (
        "【片名】极光旗舰咖啡机 60秒主推广告\n"
        "【01】清晨微光穿过窗棂，黑金暗场里一束暖金侧逆光缓缓划过极光钛金属机身棱线。\n"
        "【02】微距镜头贴近拉丝工艺与光学玻璃倒角，细节经得起四千分辨率近距离审视。\n"
        "【03】轻触旋钮，十五巴稳定高压瞬间穿透现磨咖啡粉层，绵密金黄油脂顺着导流嘴涌出。\n"
        "【04】双锅炉独立温控让萃取始终稳在九十二度，每一杯都能轻松复刻精品咖啡馆风味。\n"
        "【05】三十秒快速预热与细腻蒸汽棒，让你在家轻松打出丝绒般绵密奶泡纹理。\n"
        "【06】无论是晨间唤醒还是午后小聚，把繁复工程藏进克制线条里，用可靠品质陪伴每个清晨。\n"
        "【07】镜头拉远定格清晰品牌标志，极光咖啡机，把每次冲煮升级为旗舰级感官仪式。"
    )


def test_phase2_full_60s_commercial_ad_animatic_e2e_and_lock_gate(client) -> None:
    if not find_media_binary("ffmpeg"):
        pytest.skip("本机未检测到 ffmpeg，跳过 Animatic 渲染实测")

    # 1. 创建 60s 商业产品广告项目 + 锁定产品圣经
    p = client.post(
        "/api/v1/projects",
        json={
            "title": "极光旗舰咖啡机 Phase 2 全链路 60s 验收",
            "blueprint_type": "product_ad",
            "intake_source": "brief",
            "target_platform": "douyin",
            "aspect_ratio": "9:16",
            "target_duration_ms": 60000,
            "goal": "高客单转化",
            "brief_text": "极光旗舰咖啡机，黑金影棚微距质感，主打 15Bar 高压油脂。",
            "budget_cap_cny": 500.0,
        },
    )
    assert p.status_code == 201, p.text
    pid = p.json()["id"]

    b = client.post(
        f"/api/v1/projects/{pid}/bible-assets",
        json={
            "asset_type": "product",
            "name": "AURORA X1 主机",
            "canonical_prompt": "哑光黑曜石钛金属机身，正面激光雕刻 AURORA X1",
            "ocr_required_texts": ["AURORA X1"],
            "locked": True,
        },
    )
    assert b.status_code == 201

    # 2. 保存合规 60s 脚本并执行 Audio-Locked 音轨优先对齐（TTS + BGM）
    plan = client.post(f"/api/v1/projects/{pid}/plans/manual", json={"script_text": _make_60s_commercial_script()})
    assert plan.status_code == 201
    vid = plan.json()["id"]

    audio_res = client.post(
        f"/api/v1/projects/{pid}/plans/{vid}/audio-lock",
        json={"source_mode": "ai_tts", "include_bgm": True, "voice_id": "zh_commercial_warm_male"},
    )
    assert audio_res.status_code == 200, audio_res.text
    shots = audio_res.json()["shots"]
    assert 15 <= len(shots) <= 26
    assert audio_res.json()["alignment"]["sync_delta_ms"] == 0

    # 3. 红队硬门禁验收（红线 #5）：未点击「锁定预演」前，必须 409 硬阻断任何视频生成
    blocked = client.post(f"/api/v1/projects/{pid}/animatic/video-gate-probe")
    assert blocked.status_code == 409, blocked.text
    assert blocked.json()["error"]["code"] == "ANIMATIC_NOT_LOCKED"

    # 4. 发起 60 秒全片 Animatic 渲染（批量关键帧 + Ken Burns + NVENC + 配音/BGM 混音 + 黑帧校验）
    queued = client.post(f"/api/v1/projects/{pid}/animatic/render", json={"fps": 24})
    assert queued.status_code == 202, queued.text
    rid = queued.json()["render_id"]
    assert queued.json()["keyframes_to_generate"] == len(shots)

    rec = _wait_animatic(client, pid, rid, timeout_s=58.0)
    assert rec["status"] == "succeeded", rec
    res = rec["result"]
    assert res is not None

    # Phase 2 验收红线 #4：60 秒内渲染出可播放 MP4、声画对齐、字幕同步、无黑帧、账本精准入账
    assert res["render_elapsed_ms"] < 60_000
    assert res["black_frame_count"] == 0
    assert res["has_audio"] is True
    assert res["has_bgm"] is True
    assert res["shot_count"] == len(shots)
    assert abs(res["sync_delta_ms"]) <= 250
    assert len(res["keyframes"]) == len(shots)
    assert len(res["ledger_ids"]) == len(shots)
    assert res["total_cost_cny"] > 0

    # 验证 HTTP Range 206 可播放 MP4 与 SRT 字幕下载
    stream = client.get(res["video_stream_url"], headers={"Range": "bytes=0-2047"})
    assert stream.status_code == 206
    assert stream.headers["content-type"].startswith("video/mp4")

    srt_resp = client.get(f"/api/v1/projects/{pid}/animatic/{rid}/subtitles.srt")
    assert srt_resp.status_code == 200
    assert "-->" in srt_resp.text

    # 验证所有费用已真实落入 cost_ledger
    costs = client.get(f"/api/v1/projects/{pid}/costs").json()
    img_costs = [c for c in costs if c["adapter_type"] == "image" and c["job_id"] == rid]
    assert len(img_costs) == len(shots)
    assert round(sum(c["amount_cny"] for c in img_costs), 4) == round(res["total_cost_cny"], 4)

    # 5. 二次渲染（不重绘关键帧）验证复用关键帧零额外图像费用
    q2 = client.post(f"/api/v1/projects/{pid}/animatic/render", json={"regenerate_keyframes": False, "fps": 24})
    assert q2.status_code == 202
    assert q2.json()["keyframes_to_generate"] == 0
    assert q2.json()["estimated_cost_cny"] == 0.0
    rec2 = _wait_animatic(client, pid, q2.json()["render_id"], timeout_s=45.0)
    assert rec2["status"] == "succeeded"
    assert rec2["result"]["total_cost_cny"] == 0.0

    # 6. 沿三大工业定律合法推进状态机至 ANIMATIC_REVIEW 并由负责人签字锁定 Animatic，付费视频门禁立即放行！
    for next_stage in ("BIBLE_LOCKED", "SCRIPT_APPROVED", "AUDIO_LOCKED", "ANIMATIC_REVIEW"):
        tr = client.post(f"/api/v1/projects/{pid}/transition", json={"target_stage": next_stage})
        assert tr.status_code == 200, f"transition to {next_stage} failed: {tr.text}"

    lock_r = client.post(f"/api/v1/projects/{pid}/lock-animatic", json={"locked": True})
    assert lock_r.status_code == 200, lock_r.text
    assert lock_r.json()["animatic_locked"] is True

    allowed = client.post(f"/api/v1/projects/{pid}/animatic/video-gate-probe")
    assert allowed.status_code == 200, allowed.text
    assert allowed.json()["allowed"] is True
    print(
        f"\n[BENCHMARK 60s Animatic] shots={res['shot_count']} encoder={res['encoder']} "
        f"render_elapsed_ms={res['render_elapsed_ms']} video_ms={res['video_duration_ms']} "
        f"audio_ms={res['audio_duration_ms']} sync_delta_ms={res['sync_delta_ms']} "
        f"black_frames={res['black_frame_count']} cost_cny={res['total_cost_cny']}"
    )


def test_animatic_safe_zone_catalog_matches_spec(client) -> None:
    p = client.post(
        "/api/v1/projects",
        json={
            "title": "SafeZone 规范校验项目",
            "blueprint_type": "product_ad",
            "intake_source": "brief",
            "target_platform": "douyin",
            "aspect_ratio": "9:16",
            "target_duration_ms": 15000,
            "goal": "测试",
            "brief_text": "安全区规范校验测试简报。",
            "budget_cap_cny": 100.0,
        },
    )
    pid = p.json()["id"]
    ov = client.get(f"/api/v1/projects/{pid}/animatic")
    assert ov.status_code == 200
    zones = ov.json()["safe_zones"]
    assert set(zones.keys()) == {"douyin", "wechat_channels", "xiaohongshu", "youtube"}
    assert zones["douyin"]["top_blocked_end"] == 0.12
    assert zones["douyin"]["bottom_blocked_start"] == 0.78
    assert zones["douyin"]["right_blocked_start"] == 0.83
    assert zones["douyin"]["subtitle_y_start"] == 0.66


def test_redteam_animatic_empty_shots_409_and_budget_402(client) -> None:
    # 1. 无策划版本/无分镜提交渲染拦截 409
    p = client.post(
        "/api/v1/projects",
        json={
            "title": "红队空分镜与预算熔断测试",
            "blueprint_type": "product_ad",
            "intake_source": "brief",
            "target_platform": "douyin",
            "aspect_ratio": "9:16",
            "target_duration_ms": 15000,
            "goal": "测试",
            "brief_text": "红队测试简报。",
            "budget_cap_cny": 0.01,
        },
    )
    pid = p.json()["id"]
    no_plan = client.post(f"/api/v1/projects/{pid}/animatic/render", json={})
    assert no_plan.status_code == 409

    # 2. 加上策划与分镜后，极低预算 ¥0.01 必须触发 402 BUDGET_CIRCUIT_BREAKER 零扣费拦截
    plan = client.post(
        f"/api/v1/projects/{pid}/plans/manual",
        json={"script_text": "第一句短测试文案。第二句短测试文案。"},
    )
    vid = plan.json()["id"]
    add_s = client.post(
        f"/api/v1/projects/{pid}/plans/{vid}/shots",
        json={
            "beat_label": "镜头1",
            "duration_ms": 3000,
            "shot_size": "中景",
            "camera_motion": "微推镜头",
            "visual_desc": "产品特写镜头测试",
        },
    )
    assert add_s.status_code == 201

    blocked_402 = client.post(f"/api/v1/projects/{pid}/animatic/render", json={})
    assert blocked_402.status_code == 402, blocked_402.text
    assert blocked_402.json()["error"]["code"] == "BUDGET_CIRCUIT_BREAKER"
    assert client.get(f"/api/v1/projects/{pid}/costs").json() == []
