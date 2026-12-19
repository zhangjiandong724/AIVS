from __future__ import annotations

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.models.domain import PlanVersion, Shot, ShotTake, utc_now_iso


def test_commercial_order_25pct_cap_circuit_breaker_and_margin_math(
    client: TestClient, db_session: Session
) -> None:
    # 1. 创建一条高客单价企业宣传片项目
    proj = client.post(
        "/api/v1/projects",
        json={
            "title": "明德制造 · 企业形象宣传片",
            "blueprint_type": "product_ad",
            "intake_source": "直接下达制作任务",
            "target_platform": "wechat_channels",
            "aspect_ratio": "16:9",
            "target_duration_ms": 90000,
            "goal": "品牌宣传",
            "brief_text": "展现智能产线与精密制造实力。",
            "budget_cap_cny": 150.0,
        },
    ).json()
    pid = proj["id"]

    # 2. 红队测试：定金 > 报价必须被 Pydantic 拦截 (422)
    r_bad_order = client.post(
        "/api/v1/orders",
        json={"project_id": pid, "client_name": "明德集团", "quote_cny": 4000.0, "deposit_cny": 5000.0},
    )
    assert r_bad_order.status_code == 422

    # 3. 创建 ¥400 商业测试单 -> 自动同步 25% 算力硬红线 = ¥100.00
    r_order = client.post(
        "/api/v1/orders",
        json={
            "project_id": pid,
            "client_name": "明德制造集团",
            "quote_cny": 400.0,
            "deposit_cny": 200.0,
            "sync_project_budget_cap": True,
        },
    )
    assert r_order.status_code == 201, r_order.text
    order = r_order.json()
    assert order["status"] == "deposit_paid"
    assert order["review_token"] is not None

    proj_after = client.get(f"/api/v1/projects/{pid}").json()
    assert proj_after["budget_cap_cny"] == 100.0

    # 4. Decimal 浮点精度校验：0.10 + 0.20 + 79.70 = 恰好 ¥80.00 -> 触发 80% 黄牌预警但未熔断
    for amt, is_retry in ((0.10, False), (0.20, False), (79.70, True)):
        r_c = client.post(
            f"/api/v1/projects/{pid}/costs",
            json={
                "stage": "SHOT_PRODUCTION",
                "adapter_type": "video",
                "provider": "kling",
                "model_name": "kling-v2-draft",
                "usage_units": 5,
                "unit_name": "seconds",
                "amount_cny": amt,
                "is_retry": is_retry,
            },
        )
        assert r_c.status_code == 201, r_c.text

    snap80 = client.get(f"/api/v1/projects/{pid}/budget").json()
    assert snap80["spent_cny"] == 80.0
    assert snap80["retry_cost_cny"] == 79.7
    assert snap80["remaining_cny"] == 20.0
    assert snap80["usage_pct"] == 80.0
    assert snap80["warning_80pct"] is True
    assert snap80["circuit_broken_100pct"] is False

    # 5. 红队爆破：再发一笔 ¥25.00（预计总耗 ¥105 > ¥100 红线）-> 必须 402 硬熔断！
    r_over = client.post(
        f"/api/v1/projects/{pid}/costs",
        json={
            "stage": "SHOT_PRODUCTION",
            "adapter_type": "video",
            "provider": "kling",
            "model_name": "kling-v2-pro",
            "usage_units": 5,
            "unit_name": "seconds",
            "amount_cny": 25.0,
        },
    )
    assert r_over.status_code == 402
    assert r_over.json()["error"]["code"] == "BUDGET_CIRCUIT_BREAKER"

    # 确认未写入脏账
    assert client.get(f"/api/v1/projects/{pid}/budget").json()["spent_cny"] == 80.0

    # 6. 写入一条废片 ShotTake，验证订单实时毛利与废片损耗对账
    now = utc_now_iso()
    pv = PlanVersion(project_id=pid, version_no=1, directions_json="[]", script_text="s", created_at=now)
    db_session.add(pv)
    db_session.flush()
    shot = Shot(
        plan_version_id=pv.id,
        order_index=0,
        beat_label="开场",
        start_ms=0,
        duration_ms=3000,
        shot_size="特写",
        camera_motion="缓推",
        visual_desc="产线机械臂",
    )
    db_session.add(shot)
    db_session.flush()
    db_session.add(
        ShotTake(
            shot_id=shot.id,
            take_no=1,
            provider="kling",
            model_name="kling-v2-draft",
            tier="draft_720p",
            cost_cny=12.5,
            is_selected=0,
            is_wasted=1,
            created_at=now,
        )
    )
    db_session.commit()

    order_now = client.get(f"/api/v1/orders/{order['id']}").json()
    fin = order_now["financials"]
    assert fin["quote_cny"] == 400.0
    assert fin["spent_cny"] == 80.0
    assert fin["wasted_take_cny"] == 12.5
    assert fin["gross_profit_cny"] == 320.0
    assert fin["gross_margin_pct"] == 80.0
    assert fin["compute_cost_ratio_pct"] == 20.0

    # 7. 负责人手动提额至 ¥150 -> 原先被熔断的 ¥25 调用立刻放行
    assert client.patch(f"/api/v1/projects/{pid}", json={"budget_cap_cny": 150.0}).status_code == 200
    r_ok = client.post(
        f"/api/v1/projects/{pid}/costs",
        json={
            "stage": "SHOT_PRODUCTION",
            "adapter_type": "video",
            "provider": "kling",
            "model_name": "kling-v2-pro",
            "usage_units": 5,
            "unit_name": "seconds",
            "amount_cny": 25.0,
        },
    )
    assert r_ok.status_code == 201
    assert client.get(f"/api/v1/projects/{pid}/budget").json()["spent_cny"] == 105.0
