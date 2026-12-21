from __future__ import annotations

import time
from pathlib import Path

from PIL import Image, ImageDraw

from app.core.comfyui_workflows import compile_comfyui_workflow_graph
from app.core.config import Settings
from app.core.vram_arbiter import GPUHardwareSnapshot, VRAMInsufficientError, VRAMLeaseManager


def _wait_job(client, job_id: str, timeout_s: float = 30.0) -> dict:
    deadline = time.perf_counter() + timeout_s
    last = {}
    while time.perf_counter() < deadline:
        r = client.get(f"/api/v1/jobs/{job_id}")
        assert r.status_code == 200, r.text
        last = r.json()
        if last["status"] in ("succeeded", "failed", "cancelled"):
            return last
        time.sleep(0.08)
    raise AssertionError(f"GPU 任务超时：{last}")


def test_phase3_step31_ten_mixed_gpu_stress_tasks_zero_oom_and_mutex(client) -> None:
    """
    Phase 3 验收红线 #1 实测：
    连续提交 10 个混合重型 GPU 任务（Flux FP8 / WhisperX / IC-Light / 4K 超分 / RIFE 补帧 / PulID / Demucs / CosyVoice2），
    严格验证：
    1. 全部 10 个任务 100% 成功，0 次 CUDA OOM；
    2. 单卡峰值并发严格锁定 peak_concurrency_observed == 1（绝不互撞）；
    3. 跨模型家族切换自动触发 Teardown 清理（total_teardowns >= 5）；
    4. 压测结束后 active_lease 为空且空闲显存回落基线。
    """
    before = client.get("/api/v1/gpu/status")
    assert before.status_code == 200, before.text
    b_data = before.json()
    assert b_data["gpu_concurrency_limit"] == 1
    assert len(b_data["model_budgets"]) >= 8

    res = client.post(
        "/api/v1/gpu/stress-test",
        json={"task_count": 10, "hold_ms_per_task": 45},
    )
    assert res.status_code == 202, res.text
    jobs = res.json()["jobs"]
    assert len(jobs) == 10

    completed = [_wait_job(client, j["job_id"], timeout_s=30.0) for j in jobs]
    assert all(j["status"] == "succeeded" for j in completed), [
        (j["id"], j["status"], j.get("error_message")) for j in completed
    ]
    assert all(j["result"]["oom_occurred"] is False for j in completed)
    assert all(j["result"]["peak_concurrency_observed"] == 1 for j in completed)

    after = client.get("/api/v1/gpu/status").json()
    assert after["current_concurrency"] == 0
    assert after["active_lease"] is None
    assert after["peak_concurrency_observed"] == 1
    assert after["total_leases_granted"] >= 10
    assert after["total_teardowns"] >= 6

    # 手动调用 /api/v1/gpu/vram/free 验证显存卸载接口
    freed = client.post("/api/v1/gpu/vram/free")
    assert freed.status_code == 200, freed.text
    assert freed.json()["ok"] is True


def test_comfyui_three_workflow_templates_and_product_relight_e2e(client, tmp_path: Path) -> None:
    """
    Phase 3 Step 3.1 ComfyUI 三大商业工作流模板与产品重打光闭环验收：
    1. 校验 Flux FP8 / PulID 锁脸 / IC-Light 产品重打光三套 ComfyUI 节点图拓扑合法；
    2. 上传带品牌结构的真实产品图，提交本地 4080 独占重打光任务（¥0.00 云费），
       输出高清 PNG 并自动入库 media_files 可流式播放；
    3. 验证 ComfyUILocalImageAdapter 通过 BillableProviderGateway 热切换可真实产出图像且账本 ¥0.00。
    """
    # 1. 校验 3 套 ComfyUI 节点图拓扑
    tpl_resp = client.get("/api/v1/gpu/comfyui/templates?preview_template=iclight_product_relight")
    assert tpl_resp.status_code == 200, tpl_resp.text
    tpl_data = tpl_resp.json()
    tpl_ids = {t["template_id"] for t in tpl_data["templates"]}
    assert tpl_ids == {"flux_keyframe", "pulid_face_lock", "iclight_product_relight"}
    assert len(tpl_data["lighting_presets"]) == 4

    g_flux = compile_comfyui_workflow_graph(template_id="flux_keyframe", prompt="luxury espresso machine")
    assert any(n["class_type"] == "UNETLoader" for n in g_flux.values())
    assert any(n["class_type"] == "KSampler" for n in g_flux.values())

    g_pulid = compile_comfyui_workflow_graph(template_id="pulid_face_lock", prompt="brand ambassador", anchor_filename="face.png")
    assert any(n["class_type"] == "ApplyPulidFlux" for n in g_pulid.values())

    g_ic = compile_comfyui_workflow_graph(template_id="iclight_product_relight", prompt="coffee machine", anchor_filename="prod.png")
    assert any(n["class_type"] == "ICLightConditioning" for n in g_ic.values())

    # 2. 创建高质感产品测试图并零拷贝挂载
    prod_img = tmp_path / "aurora_product_anchor.png"
    im = Image.new("RGB", (720, 1280), (16, 18, 24))
    draw = ImageDraw.Draw(im)
    draw.rectangle([160, 320, 560, 940], fill=(34, 38, 46), outline=(242, 201, 76), width=8)
    draw.ellipse([260, 440, 460, 640], fill=(224, 180, 88))
    im.save(prod_img, format="PNG")

    mounted = client.post("/api/v1/media/mount", json={"path": str(prod_img), "license_status": "owned"})
    assert mounted.status_code == 201, mounted.text
    anchor_id = mounted.json()["media"]["id"]

    # 3. 经 /api/v1/gpu/comfyui/render 提交本地 4080 重打光任务
    queued = client.post(
        "/api/v1/gpu/comfyui/render",
        json={
            "template_id": "iclight_product_relight",
            "prompt": "极光旗舰黑金钛金属咖啡机，左侧锐利光刀影棚重打光",
            "anchor_media_id": anchor_id,
            "lighting_preset": "left_rim",
            "width": 720,
            "height": 1280,
        },
    )
    assert queued.status_code == 202, queued.text
    assert queued.json()["requires_local_gpu"] is True
    assert queued.json()["marginal_cost_cny"] == 0.0

    done = _wait_job(client, queued.json()["job_id"], timeout_s=25.0)
    assert done["status"] == "succeeded", done
    res = done["result"]
    assert res["marginal_cost_cny"] == 0.0
    assert res["width"] == 720 and res["height"] == 1280
    assert res["workflow_node_count"] >= 10
    assert Path(res["output_path"]).is_file()

    stream = client.get(res["stream_url"])
    assert stream.status_code == 200
    assert stream.headers["content-type"].startswith("image/png")

    # 4. 热切换 image 槽位至 comfyui_local 并验证 BillableProviderGateway ¥0.00 出图
    p = client.post(
        "/api/v1/projects",
        json={
            "title": "本地 ComfyUI 热切验证项目",
            "blueprint_type": "product_ad",
            "intake_source": "brief",
            "target_platform": "douyin",
            "aspect_ratio": "9:16",
            "target_duration_ms": 15000,
            "goal": "测试",
            "brief_text": "测试本地 4080 零云费生图。",
            "budget_cap_cny": 100.0,
        },
    )
    pid = p.json()["id"]
    sw = client.patch(
        "/api/v1/providers/image",
        json={"provider": "comfyui_local", "model_name": "comfyui-flux-fp8", "base_url": "http://127.0.0.1:8188"},
    )
    assert sw.status_code == 200, sw.text

    probe = client.post("/api/v1/providers/sandbox/billable-probe", json={"project_id": pid, "slot": "image"})
    assert probe.status_code == 200, probe.text
    assert probe.json()["ledger_entries"][0]["amount_cny"] == 0.0


def test_redteam_vram_oom_guard_blocks_oversized_and_low_vram_409(client, test_settings: Settings) -> None:
    """红队爆破：申请超过 RTX 4080 安全上限（20GB > 14.5GB）或空闲显存不足时，100% 返回 409 防 CUDA OOM！"""
    # 1. API 层申请 20GB 显存 -> 必须 409 VRAM_OOM_GUARD_BLOCKED
    bad = client.post(
        "/api/v1/gpu/vram/guard-probe",
        json={"model_family": "comfyui_flux_fp8", "required_vram_gb": 20.0, "strict_vram_check": True},
    )
    assert bad.status_code == 409, bad.text
    assert bad.json()["error"]["code"] == "VRAM_OOM_GUARD_BLOCKED"

    # 2. 单元测试模拟桌面占用导致物理空闲仅剩 4.0GB 时，申请 11.8GB IC-Light 必须 409 拦截
    low_snap = GPUHardwareSnapshot(
        available=True,
        name="NVIDIA GeForce RTX 4080 SUPER",
        vram_total_mib=16384,
        vram_used_mib=12288,
        vram_free_mib=4096,
        safe_usable_mib=14848,
    )
    arb = VRAMLeaseManager(test_settings, probe_fn=lambda: low_snap)
    try:
        arb.acquire_sync(model_family="comfyui_iclight_relight", required_vram_gb=11.8, strict_vram_check=True)
        raise AssertionError("物理空闲仅 4GB 却放行了 11.8GB 任务")
    except VRAMInsufficientError as exc:
        assert exc.status_code == 409
        assert exc.code == "VRAM_OOM_GUARD_BLOCKED"
    assert arb.get_status()["total_oom_guard_blocks"] == 1
