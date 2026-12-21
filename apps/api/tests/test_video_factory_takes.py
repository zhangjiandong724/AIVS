from __future__ import annotations

import time
from pathlib import Path

from PIL import Image, ImageDraw


def _wait_job(client, job_id: str, timeout_s: float = 45.0) -> dict:
    deadline = time.perf_counter() + timeout_s
    last = {}
    while time.perf_counter() < deadline:
        r = client.get(f"/api/v1/jobs/{job_id}")
        assert r.status_code == 200, r.text
        last = r.json()
        if last["status"] in ("succeeded", "failed", "cancelled"):
            return last
        time.sleep(0.15)
    raise AssertionError(f"视频抽卡任务超时：{last}")


def _make_studio_png(path: Path, accent: tuple[int, int, int]) -> None:
    im = Image.new("RGB", (540, 960), (14, 16, 22))
    draw = ImageDraw.Draw(im)
    draw.rectangle([110, 220, 430, 740], fill=(34, 38, 48), outline=accent, width=8)
    draw.ellipse([190, 340, 350, 500], fill=accent)
    im.save(path, format="PNG")


def test_phase3_step32_multi_take_first_last_frame_blind_pick_and_waste_accounting(client, tmp_path: Path) -> None:
    """
    Phase 3 Step 3.2 全闭环实测：
    1. 未锁 Animatic 前调 /takes/generate 必须 409 ANIMATIC_NOT_LOCKED 硬阻断；
    2. 合法走完状态机并锁稿后，绑定真实首帧 + 尾帧（First-Last Frame）；
    3. 发起 N=3 并发 Multi-Take 抽卡（draft_720p），3 路全部输出可播放 HTTP 206 MP4 且精准入账 cost_ledger；
    4. 星标定稿 Take #2 -> 其余 Take #1 & #3 自动标为 is_wasted=True，废片率精确等于 66.67% 且金额对账误差 ¥0.00！
    """
    f1 = tmp_path / "first_hero.png"
    f2 = tmp_path / "last_packshot.png"
    _make_studio_png(f1, (242, 201, 76))
    _make_studio_png(f2, (96, 165, 250))

    m1 = client.post("/api/v1/media/mount", json={"path": str(f1), "license_status": "owned"}).json()["media"]["id"]
    m2 = client.post("/api/v1/media/mount", json={"path": str(f2), "license_status": "owned"}).json()["media"]["id"]

    p = client.post(
        "/api/v1/projects",
        json={
            "title": "Step 3.2 多路由视频抽卡测试",
            "blueprint_type": "product_ad",
            "intake_source": "brief",
            "target_platform": "douyin",
            "aspect_ratio": "9:16",
            "target_duration_ms": 15000,
            "goal": "高客单转化",
            "brief_text": "极光旗舰咖啡机首尾帧受控抽卡测试。",
            "budget_cap_cny": 100.0,
        },
    ).json()
    pid = p["id"]

    b = client.post(
        f"/api/v1/projects/{pid}/bible-assets",
        json={"asset_type": "product", "name": "AURORA X1", "canonical_prompt": "哑光黑金机身", "anchor_media_ids": [m1], "locked": True},
    )
    assert b.status_code == 201

    plan = client.post(
        f"/api/v1/projects/{pid}/plans/manual",
        json={"script_text": "黑金暗场里，一束锐利光刀划过机身。十五巴压力萃出黄金油脂。"},
    ).json()
    vid = plan["id"]

    s_res = client.post(
        f"/api/v1/projects/{pid}/plans/{vid}/shots",
        json={
            "beat_label": "3秒黄金钩子",
            "duration_ms": 2500,
            "shot_size": "微距特写",
            "camera_motion": "微推镜头",
            "visual_desc": "黑金咖啡机锐利光刀切入特写",
        },
    )
    assert s_res.status_code == 201
    shot_id = s_res.json()["shots"][0]["id"]

    # 1. 红队门禁：未锁 Animatic 严禁抽卡 -> 409 ANIMATIC_NOT_LOCKED
    blocked = client.post(
        f"/api/v1/projects/{pid}/shots/{shot_id}/takes/generate",
        json={"take_count": 3, "tier": "draft_720p"},
    )
    assert blocked.status_code == 409, blocked.text
    assert blocked.json()["error"]["code"] == "ANIMATIC_NOT_LOCKED"

    # 2. 合法推进至 ANIMATIC_REVIEW 并由负责人签字锁定预演
    for st in ("BIBLE_LOCKED", "SCRIPT_APPROVED", "AUDIO_LOCKED", "ANIMATIC_REVIEW"):
        assert client.post(f"/api/v1/projects/{pid}/transition", json={"target_stage": st}).status_code == 200
    assert client.post(f"/api/v1/projects/{pid}/lock-animatic", json={"locked": True}).status_code == 200

    # 3. 绑定首帧 + 尾帧（First-Last Frame）
    framed = client.put(
        f"/api/v1/projects/{pid}/shots/{shot_id}/frames",
        json={"keyframe_media_id": m1, "endframe_media_id": m2},
    )
    assert framed.status_code == 200, framed.text
    shot_ov = framed.json()["shots"][0]
    assert shot_ov["keyframe_media_id"] == m1
    assert shot_ov["endframe_media_id"] == m2

    # 4. 发起 N=3 并发 Multi-Take 抽卡
    queued = client.post(
        f"/api/v1/projects/{pid}/shots/{shot_id}/takes/generate",
        json={"take_count": 3, "tier": "draft_720p", "use_endframe": True},
    )
    assert queued.status_code == 202, queued.text
    job = _wait_job(client, queued.json()["job_id"], timeout_s=45.0)
    assert job["status"] == "succeeded", job
    assert job["result"]["take_count"] == 3
    assert job["result"]["has_first_frame"] is True
    assert job["result"]["has_last_frame"] is True

    # 验证 3 路 Take MP4 均支持 HTTP Range 206 流式播放
    ov1 = client.get(f"/api/v1/projects/{pid}/video-factory").json()
    takes = ov1["shots"][0]["takes"]
    assert len(takes) == 3
    for tk in takes:
        assert tk["has_first_frame"] is True
        assert tk["has_last_frame"] is True
        r206 = client.get(tk["raw_stream_url"], headers={"Range": "bytes=0-1023"})
        assert r206.status_code == 206

    # 5. 盲选星标定稿 Take #2 -> 其余 2 路自动标记 is_wasted=True
    winner_id = takes[1]["id"]
    sel = client.post(f"/api/v1/projects/{pid}/shots/{shot_id}/takes/{winner_id}/select")
    assert sel.status_code == 200, sel.text
    ov2 = sel.json()
    ws = ov2["waste_summary"]
    assert ws["selected_shots_count"] == 1
    assert ws["total_takes"] == 3
    assert ws["selected_takes_count"] == 1
    assert ws["wasted_takes_count"] == 2
    assert abs(ws["waste_rate_pct"] - 66.67) <= 0.1

    # 对账 cost_ledger 精确误差 ¥0.00
    costs = client.get(f"/api/v1/projects/{pid}/costs").json()
    vid_costs = [c for c in costs if c["adapter_type"] == "video"]
    assert len(vid_costs) == 3
    assert round(sum(c["amount_cny"] for c in vid_costs), 4) == round(ws["total_video_cost_cny"], 4)


def test_redteam_video_factory_budget_circuit_breaker_402(client) -> None:
    """Phase 3 红线 #3 红队爆破：预算红线 ¥1.00 时发起 3 路抽卡必须 402 BUDGET_CIRCUIT_BREAKER 硬熔断且 ¥0 扣费！"""
    p = client.post(
        "/api/v1/projects",
        json={
            "title": "红队视频预算熔断项目",
            "blueprint_type": "product_ad",
            "intake_source": "brief",
            "target_platform": "douyin",
            "aspect_ratio": "9:16",
            "target_duration_ms": 15000,
            "goal": "测试",
            "brief_text": "预算 ¥1.00 熔断红队测试。",
            "budget_cap_cny": 1.0,
        },
    ).json()
    pid = p["id"]
    client.post(f"/api/v1/projects/{pid}/bible-assets", json={"asset_type": "product", "name": "Prod", "canonical_prompt": "x", "locked": True})
    vid = client.post(f"/api/v1/projects/{pid}/plans/manual", json={"script_text": "测试脚本。"}).json()["id"]
    shot_id = client.post(
        f"/api/v1/projects/{pid}/plans/{vid}/shots",
        json={"beat_label": "S1", "duration_ms": 3000, "shot_size": "特写", "camera_motion": "微推镜头", "visual_desc": "产品特写"},
    ).json()["shots"][0]["id"]

    for st in ("BIBLE_LOCKED", "SCRIPT_APPROVED", "AUDIO_LOCKED", "ANIMATIC_REVIEW"):
        client.post(f"/api/v1/projects/{pid}/transition", json={"target_stage": st})
    client.post(f"/api/v1/projects/{pid}/lock-animatic", json={"locked": True})

    # 单路 3s draft_720p 估算 ¥1.20，3 路合计 ¥3.60 > ¥1.00 -> 必须 402 熔断且零落账！
    over = client.post(
        f"/api/v1/projects/{pid}/shots/{shot_id}/takes/generate",
        json={"take_count": 3, "tier": "draft_720p"},
    )
    assert over.status_code == 402, over.text
    assert over.json()["error"]["code"] == "BUDGET_CIRCUIT_BREAKER"
    assert client.get(f"/api/v1/projects/{pid}/costs").json() == []
