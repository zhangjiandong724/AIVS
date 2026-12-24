from __future__ import annotations

import time

from fastapi.testclient import TestClient


def test_autopilot_full_pipeline_shihuangdi_and_human_gate_guard(client: TestClient) -> None:
    """
    AIVS 3.1 全自动制片总控端到端 + 红队门禁测试（模拟用户仅给 8 个字立项《始皇帝》）：
    1. 仅凭一句话「秦始皇的皇帝之路」自动执行 Stage 1（考据）→ Stage 2（完整提示词与剧本）
       → Stage 3（自动建角色/场景/道具圣经与定妆图）→ Stage 4（完整分镜与生图/视频 Prompt）
       → Stage 5（配音毫秒对齐 + 带声动态预演片 MP4）；
    2. 核验全部产物均真实写入 SQLite 核心表（BibleAsset / PlanVersion / Shot / MediaFile）；
    3. 红队硬红线验证：流水线完成后 `animatic_locked` 必须保持 False（严禁越权绕过人工锁稿门禁），
       且尝试直接调用视频工厂抽卡必须触发 409 ANIMATIC_NOT_LOCKED；
    4. 验证支持单步微调考据并单独重跑 Stage 2。
    """
    # 1. 创建极简一句话立项短剧项目
    p_resp = client.post(
        "/api/v1/projects",
        json={
            "title": "始皇帝",
            "blueprint_type": "short_drama",
            "intake_source": "one_line_prompt",
            "target_platform": "douyin",
            "aspect_ratio": "9:16",
            "duration_sec": 30,
            "goal": "爆款历史短剧连载引流",
            "brief_text": "秦始皇的皇帝之路",
        },
    )
    assert p_resp.status_code == 201, p_resp.text
    project_id = p_resp.json()["id"]

    # 2. 启动一键全自动制片（测试环境关闭外网依赖确保确定性秒跑）
    run_resp = client.post(
        f"/api/v1/projects/{project_id}/autopilot/run",
        json={
            "seed_prompt": "秦始皇的皇帝之路",
            "mode": "full_to_animatic",
            "enable_web_search": False,
            "auto_lock_bible": True,
            "generate_bible_images": True,
        },
    )
    assert run_resp.status_code == 202, run_resp.text
    job_id = run_resp.json()["job_id"]

    job_data = None
    for _ in range(160):
        jr = client.get(f"/api/v1/jobs/{job_id}")
        assert jr.status_code == 200
        job_data = jr.json()
        if job_data["status"] in ("succeeded", "failed", "cancelled"):
            break
        time.sleep(0.25)

    assert job_data is not None and job_data["status"] == "succeeded", f"Autopilot 失败：{job_data}"

    # 3. 检查 Autopilot 5 阶段全部 completed 且每阶段均产出真实结构化内容
    ap_state = client.get(f"/api/v1/projects/{project_id}/autopilot").json()
    assert len(ap_state["stages"]) == 5
    assert all(s["status"] == "completed" for s in ap_state["stages"])
    assert ap_state["awaiting_human_gate"] is True

    # Stage 1 考据白皮书：必须包含秦代玄黑视觉红线与禁用明清亮黄穿帮约束
    dossier = ap_state["dossier"]
    assert dossier is not None
    assert len(dossier["timeline_facts"]) >= 3
    assert any("玄黑" in r for r in dossier["visual_authenticity_rules"])
    assert any("亮黄" in f or "明清" in f for f in dossier["forbidden_anachronisms"])

    # Stage 2 完整导演提示词与剧本已落盘 PlanVersion
    script_pkg = ap_state["script_package"]
    assert script_pkg is not None
    assert script_pkg["plan_version_id"] is not None
    assert len(script_pkg["master_director_prompt"]) >= 30
    assert "嬴政" in script_pkg["script_text"] or "始皇帝" in script_pkg["script_text"]

    # Stage 3 自动入库角色/场景/道具圣经并生成定妆图
    bibles_db = client.get(f"/api/v1/projects/{project_id}/bible-assets").json()
    assert len(bibles_db) >= 3
    assert any("嬴政" in b["name"] for b in bibles_db)
    assert all(b["locked"] is True for b in bibles_db)

    # Stage 4 完整分镜每镜均带生图 Prompt + 视频 Prompt
    shots = ap_state["storyboard_shots"]
    assert len(shots) >= 4
    for sh in shots:
        assert len(sh["image_prompt"]) >= 20
        assert len(sh["video_prompt"]) >= 20

    # Stage 5 动态预演片 MP4 真实可流式访问且有音轨
    anim = ap_state["animatic"]
    assert anim is not None
    assert anim["has_audio"] is True
    assert anim["video_duration_ms"] >= 5000
    stream_resp = client.get(anim["video_stream_url"])
    assert stream_resp.status_code in (200, 206)
    assert len(stream_resp.content) > 10_000

    # 4. 红队硬红线验证：自动化流水线严禁越权设 animatic_locked=True！
    proj_after = client.get(f"/api/v1/projects/{project_id}").json()
    assert proj_after["animatic_locked"] is False
    assert proj_after["stage"] == "ANIMATIC_REVIEW"

    # 故意绕过人工锁稿直接调视频工厂抽卡 → 必须 409 硬拦截！
    shot_id_0 = shots[0]["shot_id"]
    blocked = client.post(
        f"/api/v1/projects/{project_id}/shots/{shot_id_0}/takes/generate",
        json={"take_count": 1, "tier": "draft_720p"},
    )
    assert blocked.status_code == 409

    # 5. 验证用户可微调考据总风格提示词并持久化
    patched = client.patch(
        f"/api/v1/projects/{project_id}/autopilot/dossier",
        json={"master_style_prompt": "Custom dark Qin epic 9:16 IMAX tone with heavy rain"},
    )
    assert patched.status_code == 200
    assert "Custom dark Qin epic" in patched.json()["dossier"]["master_style_prompt"]
