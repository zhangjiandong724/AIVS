from __future__ import annotations

import time


def _wait_job(client, job_id: str, timeout_s: float = 35.0) -> dict:
    deadline = time.perf_counter() + timeout_s
    last = {}
    while time.perf_counter() < deadline:
        r = client.get(f"/api/v1/jobs/{job_id}")
        assert r.status_code == 200
        last = r.json()
        if last["status"] in ("succeeded", "failed", "cancelled"):
            return last
        time.sleep(0.1)
    raise AssertionError(f"任务超时：{last}")


def test_phase3_step33_warning_80_circuit_breaker_100_and_signed_override_unlock(client) -> None:
    """
    Phase 3 Step 3.3 & 验收红线 #3 全闭环实测：
    1. 商业报价 ¥400 -> 自动默认 25% 红线 ¥100，手动压低至 ¥1.00 测试硬熔断；
    2. 80% 黄牌预警实测：实耗 ¥0.85 / 红线 ¥1.00 -> status_level == 'warning_80' & warning_80pct == True；
    3. 100% 硬熔断拦截：发起视频抽卡（¥1.20）与关键帧渲染全部返回 402 BUDGET_CIRCUIT_BREAKER，零额外扣费；
    4. 红队无理由/无签名提额被 422 拒绝；
    5. 负责人填写正式理由 + 签名提交 POST /budget/override -> 产出 SHA-256 不可篡改审计凭证，
       立刻解除熔断并放行视频抽卡（202 -> succeeded），分模态消耗之和与 spent_cny 对账误差 ¥0.00！
    """
    p = client.post(
        "/api/v1/projects",
        json={
            "title": "Step 3.3 预算熔断与签字提额闭环项目",
            "blueprint_type": "product_ad",
            "intake_source": "brief",
            "target_platform": "douyin",
            "aspect_ratio": "9:16",
            "target_duration_ms": 15000,
            "goal": "高客单转化",
            "brief_text": "预算熔断与负责人签字提额全链路测试。",
            "budget_cap_cny": 1.0,
        },
    ).json()
    pid = p["id"]

    # 绑定商业订单（不覆写当前 ¥1.00 红线，保留报价毛利对账）
    order = client.post(
        "/api/v1/orders",
        json={
            "project_id": pid,
            "client_name": "极光实业",
            "quote_cny": 400.0,
            "deposit_cny": 120.0,
            "sync_project_budget_cap": False,
        },
    )
    assert order.status_code == 201, order.text

    # 建圣经、脚本、单镜头并合法锁定 Animatic
    client.post(f"/api/v1/projects/{pid}/bible-assets", json={"asset_type": "product", "name": "Prod", "canonical_prompt": "x", "locked": True})
    vid = client.post(f"/api/v1/projects/{pid}/plans/manual", json={"script_text": "黑金微距特写。"}).json()["id"]
    shot_id = client.post(
        f"/api/v1/projects/{pid}/plans/{vid}/shots",
        json={"beat_label": "开场镜", "duration_ms": 3000, "shot_size": "微距特写", "camera_motion": "微推镜头", "visual_desc": "产品特写"},
    ).json()["shots"][0]["id"]
    for st in ("BIBLE_LOCKED", "SCRIPT_APPROVED", "AUDIO_LOCKED", "ANIMATIC_REVIEW"):
        assert client.post(f"/api/v1/projects/{pid}/transition", json={"target_stage": st}).status_code == 200
    assert client.post(f"/api/v1/projects/{pid}/lock-animatic", json={"locked": True}).status_code == 200

    # 1. 写入 ¥0.85（达到 ¥1.00 红线的 85%）-> 验证 80% 黄牌预警精准触发！
    c1 = client.post(
        f"/api/v1/projects/{pid}/costs",
        json={
            "stage": "ANIMATIC_REVIEW",
            "adapter_type": "image",
            "provider": "mock_offline",
            "model_name": "mock-image-v2",
            "usage_units": 5,
            "unit_name": "images",
            "amount_cny": 0.85,
        },
    )
    assert c1.status_code == 201, c1.text
    br1 = client.get(f"/api/v1/projects/{pid}/budget/breaker").json()
    assert br1["status_level"] == "warning_80"
    assert br1["snapshot"]["warning_80pct"] is True
    assert br1["snapshot"]["circuit_broken_100pct"] is False
    assert br1["snapshot"]["usage_pct"] == 85.0
    assert br1["default_25pct_cap_cny"] == 100.0

    # 2. 尝试发起视频抽卡（估算 ¥1.20，合计 ¥2.05 > ¥1.00）-> 100% 被 402 BUDGET_CIRCUIT_BREAKER 硬熔断！
    blocked_vid = client.post(
        f"/api/v1/projects/{pid}/shots/{shot_id}/takes/generate",
        json={"take_count": 1, "tier": "draft_720p"},
    )
    assert blocked_vid.status_code == 402, blocked_vid.text
    assert blocked_vid.json()["error"]["code"] == "BUDGET_CIRCUIT_BREAKER"

    # 再写入 ¥0.15 恰好触及 100% 熔断线
    c2 = client.post(
        f"/api/v1/projects/{pid}/costs",
        json={
            "stage": "SCRIPT_APPROVED",
            "adapter_type": "llm",
            "provider": "mock_offline",
            "model_name": "mock-llm-v2",
            "usage_units": 500,
            "unit_name": "tokens",
            "amount_cny": 0.15,
        },
    )
    assert c2.status_code == 201
    br2 = client.get(f"/api/v1/projects/{pid}/budget/breaker").json()
    assert br2["status_level"] == "circuit_broken"
    assert br2["snapshot"]["circuit_broken_100pct"] is True
    assert br2["snapshot"]["usage_pct"] == 100.0

    # 3. 红队：空理由 / 无签名提额必须被拒绝 (422)
    bad_ov = client.post(
        f"/api/v1/projects/{pid}/budget/override",
        json={"new_budget_cap_cny": 100.0, "reason": "x", "signed_by": ""},
    )
    assert bad_ov.status_code == 422

    # 4. 负责人填理由并正式签字提额至 ¥100.00 -> 写入 SHA-256 不可篡改审计凭证并立刻解除熔断！
    ok_ov = client.post(
        f"/api/v1/projects/{pid}/budget/override",
        json={
            "new_budget_cap_cny": 100.0,
            "reason": "客户确认追加 3 组咖啡机 15Bar 高速微距英雄镜头，批准放行至 25% 合同预算上限",
            "signed_by": "制片总监-张总",
        },
    )
    assert ok_ov.status_code == 200, ok_ov.text
    ov_data = ok_ov.json()
    assert len(ov_data["override"]["signature_sha256"]) == 64
    assert ov_data["override"]["signed_by"] == "制片总监-张总"
    assert ov_data["breaker"]["status_level"] == "healthy"
    assert len(ov_data["breaker"]["overrides"]) == 1

    # 5. 提额签字后立刻放行视频抽卡！
    unlocked = client.post(
        f"/api/v1/projects/{pid}/shots/{shot_id}/takes/generate",
        json={"take_count": 1, "tier": "draft_720p"},
    )
    assert unlocked.status_code == 202, unlocked.text
    done = _wait_job(client, unlocked.json()["job_id"])
    assert done["status"] == "succeeded", done

    # 6. 精确对账：分模态消耗之和 == spent_cny（误差 ¥0.00）
    br3 = client.get(f"/api/v1/projects/{pid}/budget/breaker").json()
    sum_breakdown = round(sum(x["amount_cny"] for x in br3["breakdown_by_adapter"]), 2)
    assert sum_breakdown == round(br3["snapshot"]["spent_cny"], 2)
    assert br3["order_financials"]["quote_cny"] == 400.0
    assert br3["order_financials"]["gross_profit_cny"] == round(400.0 - br3["snapshot"]["spent_cny"], 2)

    # 7. 无损红队演练接口：模拟 ¥1.00 红线必触发 402 且不破坏原项目 ¥100.00 额度
    drill = client.post(
        f"/api/v1/projects/{pid}/budget/breaker-drill",
        json={"simulated_cap_cny": 1.0, "probe_video_cost_cny": 1.2},
    )
    assert drill.status_code == 402
    assert drill.json()["error"]["code"] == "BUDGET_CIRCUIT_BREAKER"
    assert client.get(f"/api/v1/projects/{pid}/budget").json()["budget_cap_cny"] == 100.0
