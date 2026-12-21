from __future__ import annotations

import struct
import subprocess
import zlib
from pathlib import Path

import pytest

from app.core.media_probe import find_media_binary


def _create_project_with_bible(client, *, title: str = "60秒商业广告AudioLocked项目") -> tuple[str, str]:
    p = client.post(
        "/api/v1/projects",
        json={
            "title": title,
            "blueprint_type": "product_ad",
            "intake_source": "brief",
            "target_platform": "douyin",
            "aspect_ratio": "9:16",
            "target_duration_ms": 60000,
            "goal": "高客单转化",
            "brief_text": "极光旗舰钛金属咖啡机，主打 15Bar 黄金油脂微距与航天级拉丝工艺。",
            "budget_cap_cny": 300.0,
        },
    )
    assert p.status_code == 201, p.text
    pid = p.json()["id"]

    b = client.post(
        f"/api/v1/projects/{pid}/bible-assets",
        json={
            "asset_type": "product",
            "name": "AURORA X1 主机",
            "canonical_prompt": "哑光黑曜石钛金属机身，正面激光雕刻 AURORA X1 标志",
            "ocr_required_texts": ["AURORA X1"],
            "locked": True,
        },
    )
    assert b.status_code == 201, b.text
    return pid, b.json()["id"]


def _make_60s_script() -> str:
    # 约 252 字（4.2 字/秒 -> 约 60 秒真实配音长度），零《广告法》违禁词
    return (
        "【片名】极光旗舰咖啡机 60秒主推广告\n"
        "【01】清晨微光穿过窗棂，黑金暗场里一束暖金侧逆光缓缓划过极光钛金属机身棱线。\n"
        "【02】微距镜头贴近拉丝工艺与光学玻璃倒角，细节经得起四千分辨率近距离审视。\n"
        "【03】轻触旋钮，十五巴稳定高压瞬间穿透现磨咖啡粉层，绵密金黄油脂顺着导流嘴涌出。\n"
        "【04】双锅炉独立温控让萃取始终稳在九十二度，每一杯都能轻松复刻精品咖啡馆风味。\n"
        "【05】三十秒快速预热与细腻蒸汽棒，让你在家轻松打出丝绒般绵密奶泡纹理。\n"
        "【06】无论是晨间唤醒还是午后小聚，把繁复工程藏进克制线条里，用可靠品质陪伴每个清晨。\n"
        "【07】镜头拉远定格清晰品牌标志，极光咖啡机，把每次冲煮升级为旗舰级感官仪式。"
    )


def _write_dummy_png(path: Path) -> None:
    def _chunk(tag: bytes, data: bytes) -> bytes:
        return struct.pack("!I", len(data)) + tag + data + struct.pack("!I", zlib.crc32(tag + data) & 0xFFFFFFFF)

    ihdr = struct.pack("!IIBBBBB", 4, 4, 8, 2, 0, 0, 0)
    idat = zlib.compress(b"".join(b"\x00" + b"\x11\x12\x15" * 4 for _ in range(4)))
    path.write_bytes(b"\x89PNG\r\n\x1a\n" + _chunk(b"IHDR", ihdr) + _chunk(b"IDAT", idat) + _chunk(b"IEND", b""))


def test_audio_lock_60s_commercial_ad_precision_and_bgm_e2e(client) -> None:
    pid, _ = _create_project_with_bible(client)
    plan = client.post(f"/api/v1/projects/{pid}/plans/manual", json={"script_text": _make_60s_script()})
    assert plan.status_code == 201, plan.text
    vid = plan.json()["id"]

    res = client.post(
        f"/api/v1/projects/{pid}/plans/{vid}/audio-lock",
        json={
            "source_mode": "ai_tts",
            "voice_id": "zh_commercial_warm_male",
            "speed": 1.0,
            "include_bgm": True,
            "bgm_mood": "暗黑影棚高定电子律动",
        },
    )
    assert res.status_code == 200, res.text
    data = res.json()
    align = data["alignment"]
    shots = data["shots"]

    # 1. Phase 2 量化验收红线校验：60s 广告 15-26 镜、每镜 1500-5000ms、音画总误差 <= 150ms
    assert 50000 <= align["audio_duration_ms"] <= 66000
    assert 15 <= len(shots) <= 26
    assert all(1500 <= s["duration_ms"] <= 5000 for s in shots)
    assert abs(align["sync_delta_ms"]) <= 150
    assert align["sync_delta_ms"] == 0
    assert len(align["words"]) >= 80
    assert align["bgm"] is not None
    assert data["lint_report"]["passed"] is True

    # 2. HTTP Range 206 验证主配音与 BGM 均可流式拖动试听
    r_voice = client.get(align["audio_stream_url"], headers={"Range": "bytes=0-1023"})
    assert r_voice.status_code == 206
    r_bgm = client.get(align["bgm"]["stream_url"], headers={"Range": "bytes=0-1023"})
    assert r_bgm.status_code == 206

    # 3. 算力账本精准记录 tts + bgm 两笔费用
    ledger_types = {e["adapter_type"] for e in data["ledger_entries"]}
    assert {"tts", "bgm"}.issubset(ledger_types)

    # 4. GET /audio-lock 可持久化回读
    read_back = client.get(f"/api/v1/projects/{pid}/plans/{vid}/audio-lock")
    assert read_back.status_code == 200
    assert read_back.json()["locked"] is True
    assert read_back.json()["alignment"]["audio_duration_ms"] == align["audio_duration_ms"]


def test_audio_lock_uploaded_human_voice_track(client, tmp_path: Path) -> None:
    ff = find_media_binary("ffmpeg")
    if not ff:
        pytest.skip("未检测到 ffmpeg")

    wav_path = tmp_path / "human_voice_18s.wav"
    subprocess.run(
        [
            ff, "-y", "-hide_banner", "-loglevel", "error",
            "-f", "lavfi", "-i", "sine=f=280:d=5.5",
            "-f", "lavfi", "-i", "anullsrc=r=24000:cl=mono:d=0.6",
            "-f", "lavfi", "-i", "sine=f=320:d=5.9",
            "-f", "lavfi", "-i", "anullsrc=r=24000:cl=mono:d=0.6",
            "-f", "lavfi", "-i", "sine=f=260:d=5.4",
            "-filter_complex", "[0:a][1:a][2:a][3:a][4:a]concat=n=5:v=0:a=1[a]",
            "-map", "[a]", str(wav_path),
        ],
        check=True,
    )

    pid, _ = _create_project_with_bible(client, title="真人实拍音频对齐验证")
    mounted = client.post("/api/v1/media/mount", json={"path": str(wav_path), "license_status": "owned"})
    assert mounted.status_code == 201, mounted.text
    audio_id = mounted.json()["media"]["id"]

    plan = client.post(
        f"/api/v1/projects/{pid}/plans/manual",
        json={"script_text": "第一句真实口播开场测试。第二句产品工艺细节讲解。第三句清晰行动召唤收口。"},
    )
    vid = plan.json()["id"]

    res = client.post(
        f"/api/v1/projects/{pid}/plans/{vid}/audio-lock",
        json={
            "source_mode": "uploaded_voice",
            "uploaded_audio_media_id": audio_id,
            "include_bgm": False,
        },
    )
    assert res.status_code == 200, res.text
    data = res.json()
    assert data["alignment"]["source_mode"] == "uploaded_voice"
    assert abs(data["alignment"]["audio_duration_ms"] - 18000) <= 200
    assert data["alignment"]["sync_delta_ms"] == 0
    assert len(data["ledger_entries"]) == 0  # 真人音频零 TTS 扣费


def test_interactive_shot_editor_crud_split_merge_reorder_and_sync(client) -> None:
    pid, _ = _create_project_with_bible(client, title="交互式原子分镜编辑器测试")
    plan = client.post(
        f"/api/v1/projects/{pid}/plans/manual",
        json={"script_text": "黑金光束划过钛合金机身。十五巴压力萃出黄金油脂。定格品牌标志收口。"},
    )
    vid = plan.json()["id"]

    locked = client.post(f"/api/v1/projects/{pid}/plans/{vid}/audio-lock", json={"source_mode": "ai_tts"})
    assert locked.status_code == 200
    initial_shots = locked.json()["shots"]
    n0 = len(initial_shots)
    assert n0 >= 2

    # 1. 新增镜头
    added = client.post(
        f"/api/v1/projects/{pid}/plans/{vid}/shots",
        json={
            "beat_label": "自定义加镜",
            "duration_ms": 2600,
            "shot_size": "微距特写",
            "camera_motion": "环绕运镜",
            "visual_desc": "产品旋钮拉丝倒角慢动作反光",
            "narration_text": "细节经得起放大。",
        },
    )
    assert added.status_code == 201, added.text
    shots_after_add = added.json()["shots"]
    assert len(shots_after_add) == n0 + 1
    new_shot = shots_after_add[-1]

    # 2. 行内修改镜头并验证四方言自动重编译
    patched = client.patch(
        f"/api/v1/projects/{pid}/plans/{vid}/shots/{new_shot['id']}",
        json={"duration_ms": 3200, "visual_desc": "改写后的产品高压萃油特写画面"},
    )
    assert patched.status_code == 200, patched.text
    updated_last = patched.json()["shots"][-1]
    assert updated_last["duration_ms"] == 3200
    assert "高压萃油特写" in updated_last["model_prompts"]["flux"]

    # 3. 拆分镜头（总数 +1，且前后时长守恒 = 3200ms）
    split_res = client.post(
        f"/api/v1/projects/{pid}/plans/{vid}/shots/{updated_last['id']}/split",
        json={"split_ratio": 0.5},
    )
    assert split_res.status_code == 200, split_res.text
    shots_after_split = split_res.json()["shots"]
    assert len(shots_after_split) == n0 + 2
    assert shots_after_split[-2]["duration_ms"] + shots_after_split[-1]["duration_ms"] == 3200

    # 4. 合并相邻两镜（总数恢复 n0 + 1）
    merge_res = client.post(
        f"/api/v1/projects/{pid}/plans/{vid}/shots/merge",
        json={"shot_id_a": shots_after_split[-2]["id"], "shot_id_b": shots_after_split[-1]["id"]},
    )
    assert merge_res.status_code == 200, merge_res.text
    shots_after_merge = merge_res.json()["shots"]
    assert len(shots_after_merge) == n0 + 1

    # 5. 拖拽排序（将最后一镜拖至第一位）
    reordered_ids = [shots_after_merge[-1]["id"], *[s["id"] for s in shots_after_merge[:-1]]]
    reord = client.post(f"/api/v1/projects/{pid}/plans/{vid}/shots/reorder", json={"shot_ids": reordered_ids})
    assert reord.status_code == 200, reord.text
    shots_reord = reord.json()["shots"]
    assert shots_reord[0]["id"] == reordered_ids[0]
    assert shots_reord[0]["start_ms"] == 0
    for i in range(1, len(shots_reord)):
        assert shots_reord[i]["start_ms"] == shots_reord[i - 1]["start_ms"] + shots_reord[i - 1]["duration_ms"]

    # 6. 删除首镜并一键平滑回对齐主音轨（误差归 0ms）
    deleted = client.delete(f"/api/v1/projects/{pid}/plans/{vid}/shots/{shots_reord[0]['id']}")
    assert deleted.status_code == 200, deleted.text
    assert len(deleted.json()["shots"]) == n0

    synced = client.post(f"/api/v1/projects/{pid}/plans/{vid}/shots/sync-to-audio")
    assert synced.status_code == 200, synced.text
    assert synced.json()["sync_delta_ms"] == 0


def test_redteam_ad_law_blocks_audio_synthesis_409(client) -> None:
    pid, _ = _create_project_with_bible(client, title="红队广告法拦截配音测试")
    bad_plan = client.post(
        f"/api/v1/projects/{pid}/plans/manual",
        json={"script_text": "全网第一神器，100%根治所有问题，绝对有效！"},
    )
    vid = bad_plan.json()["id"]

    blocked = client.post(f"/api/v1/projects/{pid}/plans/{vid}/audio-lock", json={"source_mode": "ai_tts"})
    assert blocked.status_code == 409, blocked.text
    assert blocked.json()["error"]["code"] == "AD_LAW_BLOCKED"
    # 严禁扣费
    assert client.get(f"/api/v1/projects/{pid}/costs").json() == []


def test_redteam_shot_editor_rejects_illegal_mutations(client, tmp_path: Path) -> None:
    pid, _ = _create_project_with_bible(client, title="红队分镜编辑非法操作拦截")
    plan = client.post(
        f"/api/v1/projects/{pid}/plans/manual",
        json={"script_text": "镜头一测试文案。镜头二测试文案。镜头三测试文案。镜头四测试文案。"},
    )
    vid = plan.json()["id"]
    locked = client.post(f"/api/v1/projects/{pid}/plans/{vid}/audio-lock", json={"source_mode": "ai_tts"})
    shots = locked.json()["shots"]

    # 1. PNG 伪装为真人音频必须 422 INVALID_AUDIO_MEDIA
    png = tmp_path / "fake_audio.png"
    _write_dummy_png(png)
    mp = client.post("/api/v1/media/mount", json={"path": str(png), "license_status": "owned"})
    bad_audio = client.post(
        f"/api/v1/projects/{pid}/plans/{vid}/audio-lock",
        json={"source_mode": "uploaded_voice", "uploaded_audio_media_id": mp.json()["media"]["id"]},
    )
    assert bad_audio.status_code == 422
    assert bad_audio.json()["error"]["code"] == "INVALID_AUDIO_MEDIA"

    # 2. 非相邻镜头合并拦截 409
    if len(shots) >= 3:
        bad_merge = client.post(
            f"/api/v1/projects/{pid}/plans/{vid}/shots/merge",
            json={"shot_id_a": shots[0]["id"], "shot_id_b": shots[2]["id"]},
        )
        assert bad_merge.status_code == 409

    # 3. 残缺 shot_ids 重排拦截 409
    bad_reorder = client.post(
        f"/api/v1/projects/{pid}/plans/{vid}/shots/reorder",
        json={"shot_ids": [shots[0]["id"]]},
    )
    if len(shots) > 1:
        assert bad_reorder.status_code == 409

    # 4. 删到仅剩 1 镜时禁止继续删除 409
    for s in shots[1:]:
        r_del = client.delete(f"/api/v1/projects/{pid}/plans/{vid}/shots/{s['id']}")
        assert r_del.status_code == 200
    last_del = client.delete(f"/api/v1/projects/{pid}/plans/{vid}/shots/{shots[0]['id']}")
    assert last_del.status_code == 409
