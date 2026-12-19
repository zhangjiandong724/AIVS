from __future__ import annotations

from fastapi.testclient import TestClient


def _create_product_ad_project(client: TestClient, series_id: str | None = None) -> dict:
    resp = client.post(
        "/api/v1/projects",
        json={
            "title": "极光旗舰咖啡机 · 60秒商业产品大片",
            "blueprint_type": "product_ad",
            "intake_source": "自有素材",
            "target_platform": "douyin",
            "aspect_ratio": "9:16",
            "target_duration_ms": 60000,
            "goal": "产品销售",
            "brief_text": "突出精钢磨豆结构与油脂萃取质感，严禁Logo文字变形。",
            "series_id": series_id,
            "budget_cap_cny": 750.0,
            "max_free_revisions": 2,
        },
    )
    assert resp.status_code == 201, resp.text
    return resp.json()


def test_red_team_asset_first_and_animatic_first_guards(client: TestClient) -> None:
    proj = _create_product_ad_project(client)
    pid = proj["id"]

    # 1. 红队攻击：尝试跳步直接从 INTAKE 进 SHOT_PRODUCTION -> 必须 409 拒绝
    r_skip = client.post(f"/api/v1/projects/{pid}/transition", json={"target_stage": "SHOT_PRODUCTION"})
    assert r_skip.status_code == 409
    assert r_skip.json()["error"]["code"] == "ILLEGAL_STATE_TRANSITION"

    # 2. 红队攻击：在 INTAKE 提前调用 lock-animatic -> 必须 409 拒绝
    r_early_lock = client.post(f"/api/v1/projects/{pid}/lock-animatic", json={"locked": True})
    assert r_early_lock.status_code == 409
    assert r_early_lock.json()["error"]["code"] == "ANIMATIC_STAGE_REQUIRED"

    # 3. 红队攻击（定律 1 Asset-First）：无产品/品牌圣经资产直接进 BIBLE_LOCKED -> 409 拦截
    r_no_bible = client.post(f"/api/v1/projects/{pid}/transition", json={"target_stage": "BIBLE_LOCKED"})
    assert r_no_bible.status_code == 409
    assert r_no_bible.json()["error"]["code"] == "ASSET_BIBLE_INCOMPLETE"

    # 创建产品圣经但未锁定（locked=False）-> 仍然拦截！
    r_asset = client.post(
        f"/api/v1/projects/{pid}/bible-assets",
        json={
            "asset_type": "product",
            "name": "AURORA X1 旗舰咖啡机主体",
            "canonical_prompt": "哑光拉丝不锈钢机身，正面金属铭牌清晰呈现 AURORA X1",
            "ocr_required_texts": ["AURORA", "X1"],
            "locked": False,
        },
    )
    assert r_asset.status_code == 201
    aid = r_asset.json()["id"]

    r_unlocked = client.post(f"/api/v1/projects/{pid}/transition", json={"target_stage": "BIBLE_LOCKED"})
    assert r_unlocked.status_code == 409
    assert r_unlocked.json()["error"]["code"] == "ASSET_BIBLE_INCOMPLETE"

    # 锁定该产品圣经 -> 顺利进入 BIBLE_LOCKED
    r_lock_asset = client.patch(f"/api/v1/bible-assets/{aid}", json={"locked": True})
    assert r_lock_asset.status_code == 200
    assert r_lock_asset.json()["locked"] is True

    for stage in ("BIBLE_LOCKED", "SCRIPT_APPROVED", "AUDIO_LOCKED", "ANIMATIC_REVIEW"):
        r = client.post(f"/api/v1/projects/{pid}/transition", json={"target_stage": stage})
        assert r.status_code == 200, r.text
        assert r.json()["current_stage"] == stage

    # 4. 红队攻击（定律 3 Animatic-First）：预演未锁直接进 SHOT_PRODUCTION -> 409 硬阻断
    r_unlocked_shot = client.post(f"/api/v1/projects/{pid}/transition", json={"target_stage": "SHOT_PRODUCTION"})
    assert r_unlocked_shot.status_code == 409
    assert r_unlocked_shot.json()["error"]["code"] == "ANIMATIC_NOT_LOCKED"

    # 锁定预演后模拟客户第 1 轮退回改稿 -> 自动解锁 animatic 且 revision_count + 1
    assert client.post(f"/api/v1/projects/{pid}/lock-animatic", json={"locked": True}).status_code == 200
    r_rev1 = client.post(f"/api/v1/projects/{pid}/transition", json={"target_stage": "SCRIPT_APPROVED"})
    assert r_rev1.status_code == 200
    assert r_rev1.json()["revision_incremented"] is True
    assert r_rev1.json()["project"]["revision_count"] == 1
    assert r_rev1.json()["project"]["animatic_locked"] is False
    assert r_rev1.json()["project"]["over_free_revisions"] is False

    # 再次走回 ANIMATIC_REVIEW 并锁定 -> 顺利通关直至 CLIENT_DELIVERY
    for stage in ("AUDIO_LOCKED", "ANIMATIC_REVIEW"):
        assert client.post(f"/api/v1/projects/{pid}/transition", json={"target_stage": stage}).status_code == 200
    assert client.post(f"/api/v1/projects/{pid}/lock-animatic", json={"locked": True}).status_code == 200

    for stage in ("SHOT_PRODUCTION", "POST_COMPOSE", "QC_GATE", "CLIENT_DELIVERY"):
        r = client.post(f"/api/v1/projects/{pid}/transition", json={"target_stage": stage})
        assert r.status_code == 200, r.text
        assert r.json()["current_stage"] == stage


def test_corporate_film_can_satisfy_asset_first_via_inherited_series_brand_kit(client: TestClient) -> None:
    """企业宣传片往往无单一实物 SKU，但继承集团品牌级 brand_kit 圣经即可合法锁圣经。"""
    s_resp = client.post(
        "/api/v1/series",
        json={
            "title": "星河科技 · 2026 企业品牌宣传系列",
            "blueprint_type": "product_ad",
            "world_bible": {"brand_colors": ["#0B1020", "#3B82F6"], "forbidden_colors": ["#FF0000"]},
        },
    )
    assert s_resp.status_code == 201
    sid = s_resp.json()["id"]

    # 在系列层创建并锁定 brand_kit 圣经
    b_resp = client.post(
        f"/api/v1/series/{sid}/bible-assets",
        json={
            "asset_type": "brand_kit",
            "name": "星河科技企业 VI 视觉规范",
            "canonical_prompt": "深空蓝科技感建筑光影，片尾统一呈现星河科技标准白字 Logo",
            "ocr_required_texts": ["星河科技", "STARRIVER TECH"],
            "locked": True,
        },
    )
    assert b_resp.status_code == 201

    proj = _create_product_ad_project(client, series_id=sid)
    pid = proj["id"]

    # 查询项目圣经资产应自动继承系列级 brand_kit
    listed = client.get(f"/api/v1/projects/{pid}/bible-assets").json()
    assert len(listed) == 1
    assert listed[0]["asset_type"] == "brand_kit"

    # 顺利通过 BIBLE_LOCKED 守卫
    r_ok = client.post(f"/api/v1/projects/{pid}/transition", json={"target_stage": "BIBLE_LOCKED"})
    assert r_ok.status_code == 200
    assert r_ok.json()["current_stage"] == "BIBLE_LOCKED"
