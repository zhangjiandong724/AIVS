from __future__ import annotations

from fastapi.testclient import TestClient


def test_routing_strategy_and_aggregator_gateway_hotswap(client: TestClient) -> None:
    resp = client.get("/api/v1/providers")
    assert resp.status_code == 200
    slots = {item["slot"]: item for item in resp.json()["slots"]}
    assert slots["video"]["routing_strategy"] == "local_first"
    assert any(p["provider"] == "aggregator_gateway" for p in slots["video"]["presets"])
    assert any(p["provider"] == "aggregator_gateway" for p in slots["llm"]["presets"])

    # 热切至多模型聚合网关并修改渠道策略，验证密钥严格脱敏且落盘持久化
    patch = client.patch(
        "/api/v1/providers/video",
        json={
            "provider": "aggregator_gateway",
            "model_name": "seedance-2.5",
            "base_url": "https://agentai.token6688.com/v1",
            "api_key": "sk-agg-demo-secret-9988",
            "routing_strategy": "quality",
        },
    )
    assert patch.status_code == 200
    body = patch.json()
    assert body["provider"] == "aggregator_gateway"
    assert body["model_name"] == "seedance-2.5"
    assert body["routing_strategy"] == "quality"
    assert body["api_key_masked"] == "sk-••••9988"
    assert "9988" in body["api_key_masked"] and "secret" not in body["api_key_masked"]

    # 切回离线 mock 以免污染其他用例
    restore = client.patch(
        "/api/v1/providers/video",
        json={
            "provider": "mock_offline",
            "model_name": "mock-video-v2",
            "clear_api_key": True,
            "routing_strategy": "local_first",
        },
    )
    assert restore.status_code == 200
    assert restore.json()["has_api_key"] is False


def test_modality_cost_estimate_cloud_vs_local_4080(client: TestClient) -> None:
    # 本地 4080 零边际成本模型：无论批量多少均必须严格为 ¥0.00
    local_res = client.post(
        "/api/v1/providers/estimate",
        json={
            "slot": "image",
            "model_name": "comfyui-flux-fp8",
            "routing_strategy": "local_first",
            "quantity": 12,
            "resolution": "4k",
        },
    )
    assert local_res.status_code == 200
    local_data = local_res.json()
    assert local_data["is_local_free"] is True
    assert local_data["estimated_cny"] == 0.0
    assert local_data["max_cny"] == 0.0

    # 云端视频：4K + quality 策略应高于 720p + price 策略
    cheap = client.post(
        "/api/v1/providers/estimate",
        json={
            "slot": "video",
            "model_name": "seedance-2.5",
            "routing_strategy": "price",
            "duration_s": 5.0,
            "quantity": 1,
            "resolution": "720p",
        },
    ).json()
    premium = client.post(
        "/api/v1/providers/estimate",
        json={
            "slot": "video",
            "model_name": "seedance-2.5",
            "routing_strategy": "quality",
            "duration_s": 5.0,
            "quantity": 2,
            "resolution": "4k",
        },
    ).json()
    assert cheap["estimated_cny"] > 0
    assert cheap["max_cny"] >= cheap["estimated_cny"]
    assert premium["estimated_cny"] > cheap["estimated_cny"]


def test_skill_store_crud_and_red_team_builtin_protection(client: TestClient) -> None:
    # 默认内置 8 套商业影视官方 Skill
    res = client.get("/api/v1/skills")
    assert res.status_code == 200
    data = res.json()
    assert data["total"] >= 8
    assert any(s["id"] == "skill-3d-director-lock" for s in data["items"])

    # 按作用域筛选
    video_only = client.get("/api/v1/skills", params={"scope": "video"}).json()
    assert video_only["total"] >= 2
    assert all(s["scope"] == "video" for s in video_only["items"])

    # 新建自定义 Skill
    created = client.post(
        "/api/v1/skills",
        json={
            "name": "极光咖啡机专属金属拉丝配方",
            "summary": "锁定 45 度暗调冷光与浓缩液油脂微距镜头的提示词规范。",
            "scope": "video",
            "category": "商业广告",
            "recommended_model": "seedance-2.5",
            "body_markdown": "## 配方要点\n- 锁定暗黑背景与暖金高光边界。",
            "tags": ["咖啡机", "微距"],
        },
    )
    assert created.status_code == 201
    custom_id = created.json()["id"]
    assert created.json()["builtin"] is False

    # 红队负面测试：禁止删除官方内置 Skill（必须返回 403）
    forbid = client.delete("/api/v1/skills/skill-ad-law-zero-tolerance")
    assert forbid.status_code == 403
    assert forbid.json()["error"]["code"] == "BUILTIN_SKILL_PROTECTED"

    # 红队负面测试：删除不存在的 Skill（必须返回 404）
    missing = client.delete("/api/v1/skills/skill-does-not-exist")
    assert missing.status_code == 404
    assert missing.json()["error"]["code"] == "SKILL_NOT_FOUND"

    # 删除自定义 Skill 成功
    deleted = client.delete(f"/api/v1/skills/{custom_id}")
    assert deleted.status_code == 200
    assert deleted.json()["deleted"] is True
