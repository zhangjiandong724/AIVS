from __future__ import annotations

from app.core.shootability_linter import ShotSpecInput, auto_fix_shots, run_shootability_linter


def _create_ad_project(
    client,
    *,
    title: str = "极光咖啡机 60s 商业大片",
    blueprint_type: str = "product_ad",
    target_duration_ms: int = 60000,
    budget_cap_cny: float = 200.0,
) -> str:
    resp = client.post(
        "/api/v1/projects",
        json={
            "title": title,
            "blueprint_type": blueprint_type,
            "intake_source": "brief",
            "target_platform": "douyin",
            "aspect_ratio": "9:16",
            "target_duration_ms": target_duration_ms,
            "goal": "高客单转化",
            "brief_text": "极光旗舰钛金属咖啡机，主打 15Bar 黄金油脂微距与航天级拉丝工艺质感。",
            "budget_cap_cny": budget_cap_cny,
        },
    )
    assert resp.status_code == 201, resp.text
    return resp.json()["id"]


def _add_locked_product_bible(client, project_id: str) -> str:
    r = client.post(
        f"/api/v1/projects/{project_id}/bible-assets",
        json={
            "asset_type": "product",
            "name": "AURORA X1 钛金主机",
            "canonical_prompt": "哑光黑曜石钛金属机身，正面激光雕刻 AURORA X1 标识，暖金环状指示灯",
            "ocr_required_texts": ["AURORA X1"],
            "locked": True,
        },
    )
    assert r.status_code == 201, r.text
    return r.json()["id"]


def test_strategist_gap_questions_le3_and_three_cost_tiers(client) -> None:
    pid = _create_ad_project(client)
    # 绑定一笔商业订单验证毛利测算
    order = client.post(
        "/api/v1/orders",
        json={
            "project_id": pid,
            "client_name": "极光家电科技",
            "quote_cny": 12000.0,
            "deposit_cny": 4000.0,
            "sync_project_budget_cap": True,
        },
    )
    assert order.status_code == 201, order.text

    res = client.post(f"/api/v1/projects/{pid}/plans/strategize", json={"extra_notes": "重点强调高端质感"})
    assert res.status_code == 200, res.text
    data = res.json()
    diag = data["diagnosis"]
    assert len(diag["gap_questions"]) <= 3
    assert len(diag["cost_tiers"]) == 3
    assert diag["cost_tiers"][0]["estimated_cost_cny"] < diag["cost_tiers"][1]["estimated_cost_cny"] < diag["cost_tiers"][2]["estimated_cost_cny"]
    assert diag["cost_tiers"][0]["estimated_margin_pct"] is not None
    assert diag["cost_tiers"][0]["estimated_margin_pct"] > 90.0
    assert len(data["ledger_entries"]) >= 1
    assert data["ledger_entries"][0]["adapter_type"] == "llm"


def test_screenwriter_three_differentiated_directions_immutable_versions_and_rollback(client) -> None:
    pid = _create_ad_project(client)
    _add_locked_product_bible(client, pid)

    v1 = client.post(f"/api/v1/projects/{pid}/plans/generate", json={"direction_index": 0})
    assert v1.status_code == 201, v1.text
    p1 = v1.json()["plan"]
    assert p1["version_no"] == 1
    assert len(p1["directions"]) == 3
    assert len({d["style_tag"] for d in p1["directions"]}) == 3

    v2 = client.post(f"/api/v1/projects/{pid}/plans/generate", json={"direction_index": 1})
    assert v2.status_code == 201, v2.text
    p2 = v2.json()["plan"]
    assert p2["version_no"] == 2
    assert p2["script_text"] != p1["script_text"]

    v3 = client.post(f"/api/v1/projects/{pid}/plans/generate", json={"direction_index": 2})
    assert v3.status_code == 201, v3.text
    p3 = v3.json()["plan"]
    assert p3["version_no"] == 3
    assert len({p1["script_text"], p2["script_text"], p3["script_text"]}) == 3

    # 列表包含全部 3 个不可变历史版本且当前激活为 v3
    listed = client.get(f"/api/v1/projects/{pid}/plans").json()
    assert [x["version_no"] for x in listed] == [3, 2, 1]
    assert listed[0]["is_active"] is True

    # 一键回滚至 v1，历史版本 v2/v3 完好无损
    rb = client.post(f"/api/v1/projects/{pid}/plans/{p1['id']}/rollback")
    assert rb.status_code == 200, rb.text
    assert rb.json()["version_no"] == 1
    assert rb.json()["is_active"] is True

    proj = client.get(f"/api/v1/projects/{pid}").json()
    assert proj["active_plan_version_id"] == p1["id"]
    assert len(client.get(f"/api/v1/projects/{pid}/plans").json()) == 3


def test_redteam_ad_law_radar_blocks_and_sanitizes_to_new_immutable_version(client) -> None:
    pid = _create_ad_project(client)
    bad_script = "本品荣获全网第一销量，国家级权威认证，100%根治失眠疲劳，绝对有效立竿见影！"

    saved = client.post(f"/api/v1/projects/{pid}/plans/manual", json={"script_text": bad_script})
    assert saved.status_code == 201, saved.text
    plan_bad = saved.json()
    matched = {w["matched_text"] for w in plan_bad["ad_law_warnings"]}
    assert "全网第一" in matched
    assert "国家级" in matched
    assert any("根治" in m for m in matched)
    assert "绝对有效" in matched
    assert plan_bad["ad_law_error_count"] >= 4

    # 一键合规清洗必须派生新不可变版本，且清洗后告警归零
    san = client.post(f"/api/v1/projects/{pid}/plans/{plan_bad['id']}/sanitize-ad-law")
    assert san.status_code == 200, san.text
    san_data = san.json()
    assert san_data["replaced_count"] >= 4
    assert san_data["warnings_after_count"] == 0
    assert san_data["plan"]["version_no"] == plan_bad["version_no"] + 1
    assert "全网第一" not in san_data["plan"]["script_text"]
    assert "根治" not in san_data["plan"]["script_text"]


def test_redteam_shootability_linter_all_10_rules_and_autofix(client) -> None:
    pid = _create_ad_project(client, title="红队 10 规则全爆破项目", target_duration_ms=15000)
    prod_id = _add_locked_product_bible(client, pid)

    # 1. 通过 REST lint-preview 爆破测试路线总纲点名的经典违规脚本（命中 SL-001/004/005/008/009/010）
    preview = client.post(
        f"/api/v1/projects/{pid}/plans/lint-preview",
        json={
            "script_text": "全网第一，100%根治！",
            "target_duration_ms": 18000,
            "apply_auto_fix": True,
            "shots": [
                {
                    "beat_label": "违规超长高败率镜",
                    "duration_ms": 15000,
                    "shot_size": "中景",
                    "camera_motion": "一镜到底",
                    "visual_desc": "15秒一镜到底五人同时打麻将，桌旁展示产品包装，特写手指穿针引线",
                    "narration_text": "本品全网第一，100%根治，绝对有效！",
                    "bible_asset_ids": [],
                    "model_prompts": {},
                }
            ],
        },
    )
    assert preview.status_code == 200, preview.text
    pdata = preview.json()
    hit_rules = {iss["rule_id"] for iss in pdata["lint_report_before"]["issues"]}
    for must_hit in ("SL-001", "SL-004", "SL-005", "SL-008", "SL-009", "SL-010"):
        assert must_hit in hit_rules, f"未命中必检规则 {must_hit}，实际命中：{hit_rules}"

    # 验证一键自动修复后全部 ERROR 归零、总时长精确 18000ms、自动绑定产品圣经与 4 模型方言
    after = pdata["lint_report_after"]
    assert after is not None
    assert after["passed"] is True
    assert after["error_count"] == 0
    assert after["duration_delta_ms"] == 0
    for s in pdata["fixed_shots"]:
        assert 1500 <= s["duration_ms"] <= 5000
        assert prod_id in s["bible_asset_ids"]
        assert set(s["model_prompts"].keys()) >= {"flux", "kling", "seedance", "veo"}

    # 2. 补充直测剩余规则：SL-002(过短镜)、SL-003(机关枪语速)、SL-006(短剧缺角色圣经)、SL-007(连三同景别)
    drama_bible = {
        "char_1": {"id": "char_1", "asset_type": "character", "name": "林晚", "canonical_prompt": "短发女主", "ocr_required_texts": []}
    }
    bad_drama_shots = [
        ShotSpecInput(
            beat_label="短镜1",
            duration_ms=800,
            shot_size="中景",
            camera_motion="固定",
            visual_desc="女主推门而入看着窗外雨幕",
            narration_text="今天这场雨下得非常大而且我们必须在三分钟内赶到现场",
            bible_asset_ids=[],
        ),
        ShotSpecInput(
            beat_label="连镜2",
            duration_ms=3000,
            shot_size="中景",
            camera_motion="微推",
            visual_desc="主角抬头对视",
            narration_text="你来了。",
            bible_asset_ids=[],
        ),
        ShotSpecInput(
            beat_label="连镜3",
            duration_ms=3000,
            shot_size="中景",
            camera_motion="横移",
            visual_desc="她缓缓放下雨伞",
            narration_text="是的，我来了。",
            bible_asset_ids=[],
        ),
    ]
    drama_rep = run_shootability_linter(
        bad_drama_shots,
        blueprint_type="short_drama",
        target_duration_ms=6800,
        bible_assets_by_id=drama_bible,
    )
    drama_hits = {iss.rule_id for iss in drama_rep.issues}
    for extra_rule in ("SL-002", "SL-003", "SL-006", "SL-007"):
        assert extra_rule in drama_hits, f"未命中规则 {extra_rule}，实际命中：{drama_hits}"

    fixed_drama, _ = auto_fix_shots(
        bad_drama_shots,
        blueprint_type="short_drama",
        target_duration_ms=7500,
        bible_assets_by_id=drama_bible,
    )
    rep_after_drama = run_shootability_linter(
        fixed_drama,
        blueprint_type="short_drama",
        target_duration_ms=7500,
        bible_assets_by_id=drama_bible,
    )
    assert rep_after_drama.passed is True
    assert rep_after_drama.error_count == 0


def test_visual_director_compile_60s_ad_and_budget_402_guard(client) -> None:
    pid = _create_ad_project(client, title="60秒端到端编译验证", target_duration_ms=60000)
    _add_locked_product_bible(client, pid)

    gen = client.post(f"/api/v1/projects/{pid}/plans/generate", json={"direction_index": 0})
    assert gen.status_code == 201
    vid = gen.json()["plan"]["id"]

    comp = client.post(f"/api/v1/projects/{pid}/plans/{vid}/compile-shots", json={"auto_fix": True})
    assert comp.status_code == 200, comp.text
    cdata = comp.json()
    shots = cdata["shots"]
    # 对齐 Phase 2 量化验收红线：60s 商业广告 15-26 个原子镜头，每镜 1500-5000ms，总误差 <= 150ms
    assert 15 <= len(shots) <= 26
    assert all(1500 <= s["duration_ms"] <= 5000 for s in shots)
    assert abs(sum(s["duration_ms"] for s in shots) - 60000) <= 150
    assert cdata["lint_report"]["passed"] is True
    assert all(set(s["model_prompts"].keys()) >= {"flux", "kling", "seedance", "veo"} for s in shots)

    # 预算红线 402 熔断验证：预算设为 ¥0.0001 后调用编剧必须直接拦截 402
    broke_pid = _create_ad_project(client, title="零预算熔断验证", budget_cap_cny=0.0001)
    blocked = client.post(f"/api/v1/projects/{broke_pid}/plans/generate", json={"direction_index": 0})
    assert blocked.status_code == 402, blocked.text
    assert blocked.json()["error"]["code"] == "BUDGET_CIRCUIT_BREAKER"
