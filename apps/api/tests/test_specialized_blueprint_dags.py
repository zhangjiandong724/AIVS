from __future__ import annotations

import json
from pathlib import Path

from PIL import Image, ImageDraw

from app.models.domain import BibleAsset, utc_now_iso


def _make_sample_image(path: Path, bg: tuple[int, int, int], accent: tuple[int, int, int]) -> None:
    im = Image.new("RGB", (720, 1280), bg)
    d = ImageDraw.Draw(im)
    d.rectangle([120, 240, 600, 1020], fill=(bg[0] + 22, bg[1] + 24, bg[2] + 30), outline=accent, width=10)
    d.ellipse([240, 420, 480, 660], fill=accent)
    im.save(path, format="PNG")


def test_phase5_step51_all_specialized_blueprint_dags_and_axis_redteam(client, db_session, tmp_path: Path) -> None:
    # 准备本地版权合规的 B-Roll 图像与短剧角色/场景圣经锚图
    broll_path = tmp_path / "broll_工业流水线_商业影棚.png"
    _make_sample_image(broll_path, (20, 26, 36), (56, 189, 248))
    m_broll = client.post(
        "/api/v1/media/mount",
        json={"path": str(broll_path), "license_status": "owned"},
    ).json()["media"]["id"]

    drama_char_path = tmp_path / "drama_heroine_linxi.png"
    _make_sample_image(drama_char_path, (18, 16, 24), (242, 201, 76))
    m_drama_char = client.post(
        "/api/v1/media/mount",
        json={"path": str(drama_char_path), "license_status": "owned"},
    ).json()["media"]["id"]

    # =========================================================================
    # 1. 蓝图二：talking_head（Auto-Jumpcut 静音切口 + 语义 B-Roll + 金句卡）
    # =========================================================================
    p_th = client.post(
        "/api/v1/projects",
        json={
            "title": "单人影棚工业化口播精剪样片",
            "blueprint_type": "talking_head",
            "intake_source": "brief",
            "target_platform": "douyin",
            "aspect_ratio": "9:16",
            "target_duration_ms": 12000,
            "goal": "私域获客与个人IP",
            "brief_text": "验证口播自动静音切口、语义 B-Roll 与金句卡片。",
            "budget_cap_cny": 80.0,
        },
    )
    assert p_th.status_code == 201, p_th.text
    th_pid = p_th.json()["id"]

    r_th = client.post(
        f"/api/v1/projects/{th_pid}/blueprints/talking-head/run",
        json={
            "script_lines": [
                "做商业短视频最贵的不是算力，而是没有标准的反复返工。",
                "搭建工业流水线和商业影棚，前 3 秒信息密度立刻翻倍。",
                "记住：标准化系统才是单人制片公司的核心护城河。",
            ],
            "quote_cards": ["前 3 秒砍掉气口 · 密度翻倍", "工业流水线 = 核心护城河"],
        },
    )
    assert r_th.status_code == 201, r_th.text
    th_data = r_th.json()
    assert th_data["removed_silence_ms"] >= 1200, th_data
    assert th_data["silence_segments_cut"] >= 2
    assert th_data["b_roll_matched_count"] >= 1
    assert th_data["quote_cards_count"] >= 2
    th_art = th_data["artifact"]
    assert th_art["sync_verified"] is True
    assert th_art["has_b_frames"] == 0
    assert th_art["black_frame_count"] == 0
    assert th_art["sync_audio_media_id"]
    # 验证成片可流式播放（HTTP Range 206）
    r_stream = client.get(th_art["stream_url"], headers={"Range": "bytes=0-1023"})
    assert r_stream.status_code == 206

    # =========================================================================
    # 2. 蓝图三：short_drama（Series->Episode->Scene->Shot + 跨集圣经 + 180° 轴线 + 口型同步）
    # =========================================================================
    r_ser = client.post(
        "/api/v1/series",
        json={
            "title": "《暗夜专利局》黑金商战短剧",
            "blueprint_type": "short_drama",
            "world_bible": {"tone": "黑金悬疑影棚", "era": "近未来都市"},
        },
    )
    assert r_ser.status_code == 201, r_ser.text
    series_id = r_ser.json()["id"]

    # 创建系列级锁定角色与场景圣经资产（供跨集继承）
    for atype, aname, prompt in (
        ("character", "林汐（首席设计师）", "黑色高领羊绒大衣，冷艳干练短发，暗金轮廓光"),
        ("scene", "顶层黑金会议室", "落地玻璃俯瞰都市夜景，暖金台灯与黑曜石长桌"),
    ):
        db_session.add(
            BibleAsset(
                series_id=series_id,
                project_id=None,
                asset_type=atype,
                name=aname,
                canonical_prompt=prompt,
                anchor_media_ids_json=json.dumps([m_drama_char]),
                locked=1,
                created_at=utc_now_iso(),
                updated_at=utc_now_iso(),
            )
        )
    db_session.commit()

    p_ep1 = client.post(
        "/api/v1/projects",
        json={
            "series_id": series_id,
            "episode_no": 1,
            "title": "暗夜专利局 · 第 1 集：深夜对峙",
            "blueprint_type": "short_drama",
            "intake_source": "brief",
            "target_platform": "douyin",
            "aspect_ratio": "9:16",
            "target_duration_ms": 10000,
            "goal": "连载追更留存",
            "brief_text": "连续短剧第 1 集：董事会专利争夺。",
            "budget_cap_cny": 100.0,
        },
    ).json()
    p_ep2 = client.post(
        "/api/v1/projects",
        json={
            "series_id": series_id,
            "episode_no": 2,
            "title": "暗夜专利局 · 第 2 集：大屏反转",
            "blueprint_type": "short_drama",
            "intake_source": "brief",
            "target_platform": "douyin",
            "aspect_ratio": "9:16",
            "target_duration_ms": 10000,
            "goal": "连载追更留存",
            "brief_text": "连续短剧第 2 集：发布会逆袭。",
            "budget_cap_cny": 100.0,
        },
    ).json()

    # 红队负面用例：故意注入 180° 越轴（A 侧直接跳 B 侧）-> 必须 409 AXIS_180_VIOLATION 拦截！
    bad_scenes = [
        {
            "scene_no": 1,
            "title": "越轴测试场",
            "location": "会议室",
            "time_of_day": "夜",
            "shots": [
                {"shot_no": 1, "character_name": "林汐", "dialogue": "你越界了。", "screen_side": "left", "look_dir": "right", "camera_side": "A", "duration_ms": 2400},
                {"shot_no": 2, "character_name": "周沉", "dialogue": "规则我说了算。", "screen_side": "left", "look_dir": "right", "camera_side": "B", "duration_ms": 2400},
            ],
        }
    ]
    r_axis_block = client.post(
        f"/api/v1/projects/{p_ep1['id']}/blueprints/short-drama/render-episode",
        json={"scenes": bad_scenes, "auto_fix_axis": False, "reject_on_axis_violation": True},
    )
    assert r_axis_block.status_code == 409, r_axis_block.text
    assert r_axis_block.json()["error"]["detail"]["reason"] == "AXIS_180_VIOLATION"

    # 正常渲染第 1 集与第 2 集：验证跨集圣经继承、风格一致、口型能量同步与零漂移成片
    r_ep1 = client.post(f"/api/v1/projects/{p_ep1['id']}/blueprints/short-drama/render-episode", json={})
    assert r_ep1.status_code == 201, r_ep1.text
    ep1 = r_ep1.json()
    assert ep1["episode_no"] == 1
    assert ep1["inherited_bible_count"] == 2
    assert ep1["axis_report"]["passed"] is True
    assert ep1["cross_episode_style_score"] >= 80.0
    assert ep1["lip_sync_frames_analyzed"] >= 100
    assert ep1["artifact"]["sync_verified"] is True
    assert ep1["artifact"]["black_frame_count"] == 0

    r_ep2 = client.post(f"/api/v1/projects/{p_ep2['id']}/blueprints/short-drama/render-episode", json={})
    assert r_ep2.status_code == 201, r_ep2.text
    ep2 = r_ep2.json()
    assert ep2["episode_no"] == 2
    assert ep2["inherited_bible_count"] == 2
    assert ep2["inherited_asset_names"] == ep1["inherited_asset_names"]
    assert ep2["cross_episode_style_score"] >= 80.0
    assert ep2["artifact"]["sync_verified"] is True
    assert ep2["artifact"]["black_frame_count"] == 0

    # =========================================================================
    # 3. 蓝图四：viral_ab（1 套共享主体 × 3 套前 3 秒黄金钩子并发赛马矩阵）
    # =========================================================================
    p_vab = client.post(
        "/api/v1/projects",
        json={
            "title": "AURORA X1 信息流 3 钩子投流赛马矩阵",
            "blueprint_type": "viral_ab",
            "intake_source": "brief",
            "target_platform": "douyin",
            "aspect_ratio": "9:16",
            "target_duration_ms": 8000,
            "goal": "高 ROI 信息流投流",
            "brief_text": "1 套共享中后段转化主体 × 3 套黄金钩子并发批量合成。",
            "budget_cap_cny": 120.0,
        },
    ).json()

    # 红队负面用例：仅传 2 个钩子 -> 409 拒绝
    r_vab_bad = client.post(
        f"/api/v1/projects/{p_vab['id']}/blueprints/viral-ab/run",
        json={
            "hooks": [
                {"hook_code": "A", "style_label": "痛点", "headline": "测试钩子 A"},
                {"hook_code": "B", "style_label": "反差", "headline": "测试钩子 B"},
            ]
        },
    )
    assert r_vab_bad.status_code == 409, r_vab_bad.text

    # 正常并发合成 3 条赛马变体
    r_vab = client.post(
        f"/api/v1/projects/{p_vab['id']}/blueprints/viral-ab/run",
        json={"body_duration_ms": 4000, "body_media_id": m_broll},
    )
    assert r_vab.status_code == 201, r_vab.text
    vab = r_vab.json()
    assert vab["variants_count"] == 3
    assert vab["shared_body_reused"] is True
    assert vab["compute_saved_pct"] >= 30.0
    assert vab["all_sync_verified"] is True
    for var in vab["variants"]:
        assert var["sync_verified"] is True
        assert var["has_b_frames"] == 0
        assert var["black_frame_count"] == 0
        assert var["sync_audio_media_id"]

    # 4. 校验四大蓝图全景目录 API
    r_cat = client.get("/api/v1/blueprints/catalog")
    assert r_cat.status_code == 200, r_cat.text
    cat_by_id = {item["id"]: item for item in r_cat.json()}
    assert set(cat_by_id.keys()) == {"product_ad", "talking_head", "short_drama", "viral_ab"}
    assert cat_by_id["talking_head"]["verified_runs_count"] >= 1
    assert cat_by_id["short_drama"]["verified_runs_count"] >= 2
    assert cat_by_id["viral_ab"]["verified_runs_count"] >= 1
