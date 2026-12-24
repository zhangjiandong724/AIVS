from __future__ import annotations

import time
from pathlib import Path

from fastapi.testclient import TestClient
from PIL import Image, ImageDraw

from app.core.comfyui_video_workflows import (
    compile_minimax_h3_video_workflow_graph,
    compile_qwen_image_21_workflow_graph,
    compile_wan_video_workflow_graph,
    snap_h3_frame_count,
)


def _make_still(path: Path, bg: tuple[int, int, int], accent: tuple[int, int, int]) -> Path:
    im = Image.new("RGB", (540, 960), bg)
    draw = ImageDraw.Draw(im)
    draw.rectangle([90, 180, 450, 740], fill=accent, outline=(242, 201, 76), width=6)
    im.save(path, format="JPEG", quality=88)
    return path


def test_comfyui_wan_i2v_and_t2v_workflow_compilation() -> None:
    """验证标准 ComfyUI-WanVideoWrapper (RTX 4080 16GB Block Swap FP8) I2V/T2V/3D 控镜工作流图拓扑合法。"""
    wf_i2v = compile_wan_video_workflow_graph(
        mode="comfyui_i2v",
        prompt="Ying Zheng grips bronze sword hilt in pouring rain",
        first_frame_filename="shot01.png",
        width=480,
        height=832,
        num_frames=65,
    )
    classes_i2v = {node["class_type"] for node in wf_i2v.values()}
    assert {
        "WanVideoBlockSwap",
        "WanVideoModelLoader",
        "LoadImage",
        "WanVideoImageToVideoEncode",
        "WanVideoSampler",
        "VHS_VideoCombine",
    }.issubset(classes_i2v)
    assert wf_i2v["1"]["inputs"]["blocks_to_swap"] == 20

    wf_t2v = compile_wan_video_workflow_graph(
        mode="comfyui_t2v",
        prompt="Epic Qin black-armored cavalry surging at dusk",
        width=480,
        height=832,
        num_frames=49,
    )
    assert "WanVideoEmptyEmbeds" in {node["class_type"] for node in wf_t2v.values()}

    # 验证本机已实测的 MiniMax H3 (8步 Turbo LoRA) + Qwen-Image 2.1 工作流编译
    assert snap_h3_frame_count(56) == 56
    assert snap_h3_frame_count(70) == 73
    wf_h3 = compile_minimax_h3_video_workflow_graph(
        mode="comfyui_i2v",
        prompt="Ying Zheng draws bronze sword in heavy rain",
        first_frame_filename="shot01.png",
        width=480,
        height=832,
        num_frames=73,
    )
    assert {"UNETLoader", "CLIPLoader", "MiniMaxH3ImageToVideo", "LoraLoaderModelOnly", "SaveVideo"}.issubset(
        {n["class_type"] for n in wf_h3.values()}
    )
    assert wf_h3["5"]["inputs"]["length"] == 73
    assert "first_frame" in wf_h3["5"]["inputs"]

    wf_qwen = compile_qwen_image_21_workflow_graph(
        prompt="Qin King portrait",
        reference_image_filename="char_yz.png",
        width=736,
        height=1280,
    )
    assert wf_qwen["7"]["inputs"]["cfg"] == 1.0
    assert "图片列表" in wf_qwen["6"]["inputs"]


def test_drama_studio_v4_full_pipeline_characters_shots_videos_and_assembly(
    client: TestClient,
    tmp_path: Path,
) -> None:
    # 隔离测试端口，防止本机运行 ComfyUI 时触发耗时真扩散渲染
    client.app.state.settings.comfyui_base_url = "http://127.0.0.1:18199"
    """
    AIVS 4.0 真·短剧全流程端到端验证：
    1. 立项《始皇帝》短剧 → Bootstrap 建出 3 角色(独立声线)、3 场景、1 核心道具、3 场开场站位与 8 个 10 字段细节分镜卡；
    2. 校验同步入库 BibleAsset 与 PlanVersion / Shot；
    3. 校验单镜导出 ComfyUI Wan2.2 I2V 工作流 JSON；
    4. 绑定独立首帧图 → 双轨生成前 3 镜视频资产（ComfyUI JSON 落盘 + 视频资产入池）→ 剪片合成多角色对白短剧成片 MP4；
    5. 红队负面校验：缺少视频资产时尝试剪片合成必须拦截失败。
    """
    p_resp = client.post(
        "/api/v1/projects",
        json={
            "title": "始皇帝",
            "blueprint_type": "short_drama",
            "intake_source": "drama_studio_v4",
            "target_platform": "douyin",
            "aspect_ratio": "9:16",
            "duration_sec": 32,
            "goal": "历史权谋爆款短剧",
            "brief_text": "秦始皇蕲年宫夜变亲政",
        },
    )
    assert p_resp.status_code == 201
    pid = p_resp.json()["id"]

    # 1. 一键建剧
    boot = client.post(f"/api/v1/projects/{pid}/drama/bootstrap", json={"premise": "秦始皇蕲年宫夜变", "episode_no": 1})
    assert boot.status_code == 201, boot.text
    ov = boot.json()
    assert ov["initialized"] is True
    st = ov["state"]
    assert len(st["characters"]) == 3
    assert len(st["scenes"]) == 3
    assert len(st["scene_breakdowns"]) == 3
    assert len(st["shots"]) == 8

    # 确认 3 位角色分配了各自不同的独立中文声线
    voices = {c["voice_id"] for c in st["characters"]}
    assert len(voices) == 3

    # 确认每镜都具备 10 字段细节提示词（三段动作 + 双 Prompt）
    for sh in st["shots"]:
        assert len(sh["action_start"]) >= 8
        assert len(sh["action_middle"]) >= 8
        assert len(sh["first_frame_prompt"]) >= 40
        assert len(sh["video_motion_prompt"]) >= 40

    # 2. 导出单镜 ComfyUI Wan2.2 工作流 JSON
    wf_resp = client.get(f"/api/v1/projects/{pid}/drama/shots/dshot_01/comfyui-workflow")
    assert wf_resp.status_code == 200
    assert "WanVideoSampler" in {n["class_type"] for n in wf_resp.json()["workflow_graph"].values()}

    # 3. 挂载 3 张不同构图首帧图并绑定到前 3 镜（且精简仅测试前 2 镜+全集验证速度）
    img_ids = []
    for idx, (bg, ac) in enumerate([((16, 18, 24), (90, 72, 34)), ((20, 14, 18), (110, 42, 42)), ((14, 22, 24), (48, 86, 78))]):
        fp = _make_still(tmp_path / f"frame_{idx}.jpg", bg, ac)
        mr = client.post("/api/v1/media/mount", json={"path": str(fp), "license_status": "owned"})
        assert mr.status_code == 201
        img_ids.append(mr.json()["media"]["id"])

    # 为全部 8 镜绑定首帧图并缩短单镜时长至 2.2s 以加速测试剪片
    for idx, sh in enumerate(st["shots"]):
        pr = client.patch(
            f"/api/v1/projects/{pid}/drama/shots/{sh['shot_id']}",
            json={
                "first_frame_media_id": img_ids[idx % len(img_ids)],
                "duration_ms": 2200,
                "generation_channel": "comfyui_i2v" if idx % 2 == 0 else "comfyui_t2v",
            },
        )
        assert pr.status_code == 200

    # 4. 红队负面用例：未生成任何视频资产时直接剪片合成 -> 后台任务应清晰报错失败
    bad_asm = client.post(f"/api/v1/projects/{pid}/drama/assemble")
    assert bad_asm.status_code == 202
    bad_jid = bad_asm.json()["job_id"]
    for _ in range(40):
        jr = client.get(f"/api/v1/jobs/{bad_jid}").json()
        if jr["status"] in ("succeeded", "failed", "cancelled"):
            assert jr["status"] == "failed"
            assert "尚未生成视频资产" in (jr.get("error_message") or "")
            break
        time.sleep(0.15)

    # 5. 双轨批量生成全部 8 镜视频资产入池
    gv = client.post(f"/api/v1/projects/{pid}/drama/generate-videos", json={"allow_local_fallback": True})
    assert gv.status_code == 202
    gv_jid = gv.json()["job_id"]
    gv_res = None
    for _ in range(200):
        jr = client.get(f"/api/v1/jobs/{gv_jid}").json()
        if jr["status"] in ("succeeded", "failed", "cancelled"):
            gv_res = jr
            break
        time.sleep(0.25)
    assert gv_res is not None and gv_res["status"] == "succeeded", f"视频资产生成失败：{gv_res}"
    assert gv_res["result"]["generated_count"] == 8

    # 5b. 全自动多角色情绪配音台：批量生成 7 条带台词分镜的持久化配音 WAV 并做响度门禁校验
    vg = client.post(f"/api/v1/projects/{pid}/drama/generate-voices", json={"overwrite_existing": True})
    assert vg.status_code == 202
    vg_jid = vg.json()["job_id"]
    vg_res = None
    for _ in range(160):
        jr = client.get(f"/api/v1/jobs/{vg_jid}").json()
        if jr["status"] in ("succeeded", "failed", "cancelled"):
            vg_res = jr
            break
        time.sleep(0.25)
    assert vg_res is not None and vg_res["status"] == "succeeded", f"自动角色配音失败：{vg_res}"
    assert vg_res["result"]["generated_count"] == 7
    for v_item in vg_res["result"]["voices"]:
        assert v_item["duration_ms"] >= 800
        assert v_item["mean_volume_db"] is None or v_item["mean_volume_db"] > -45.0
        v_stream = client.get(v_item["stream_url"])
        assert v_stream.status_code in (200, 206)

    # 6. 视频资产剪片合成多角色短剧成片 MP4
    asm = client.post(f"/api/v1/projects/{pid}/drama/assemble")
    assert asm.status_code == 202
    asm_jid = asm.json()["job_id"]
    asm_res = None
    for _ in range(240):
        jr = client.get(f"/api/v1/jobs/{asm_jid}").json()
        if jr["status"] in ("succeeded", "failed", "cancelled"):
            asm_res = jr
            break
        time.sleep(0.3)
    assert asm_res is not None and asm_res["status"] == "succeeded", f"短剧剪片合成失败：{asm_res}"
    ep = asm_res["result"]
    assert ep["shots_assembled"] == 8
    assert ep["speakers_count"] == 3  # 嬴政 + 吕不韦 + 蒙恬 3 位独立角色对白
    assert ep["has_b_frames"] == 0
    assert ep["master_audio_stream_url"]
    assert client.get(ep["master_audio_stream_url"]).status_code in (200, 206)
    # 红队防造假核验：在未连接真扩散视频引擎时，绝不允许冒充「真 AI 动态短剧」
    assert ep["is_true_video_drama"] is False
    assert ep["real_ai_video_shots"] == 0
    assert "静态故事板预演" in ep["production_tier_label"]
    stream = client.get(ep["stream_url"])
    assert stream.status_code in (200, 206)
    assert len(stream.content) > 20_000
