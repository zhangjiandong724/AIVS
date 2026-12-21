from __future__ import annotations

import json
import math
import struct
import wave
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

import opentimelineio as otio
from PIL import Image, ImageDraw


def _make_voice_wav(path: Path, duration_s: float = 6.5) -> None:
    sr = 48000
    n = int(sr * duration_s)
    buf = bytearray()
    for i in range(n):
        t = i / sr
        cycle = t % 2.1
        if cycle < 1.6:
            env = min(1.0, cycle / 0.05) * min(1.0, (1.6 - cycle) / 0.05)
            v = (
                0.50 * math.sin(2 * math.pi * 185.0 * t)
                + 0.28 * math.sin(2 * math.pi * 520.0 * t)
                + 0.14 * math.sin(2 * math.pi * 1080.0 * t)
            ) * env * 0.42
        else:
            v = 0.0
        s = max(-32767, min(32767, int(v * 32767)))
        buf.extend(struct.pack("<hh", s, s))
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(2)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(bytes(buf))


def _make_product_still(path: Path) -> None:
    im = Image.new("RGB", (720, 1280), (16, 18, 24))
    d = ImageDraw.Draw(im)
    d.rectangle([140, 260, 580, 980], fill=(34, 38, 48), outline=(242, 201, 76), width=8)
    d.ellipse([260, 440, 460, 640], fill=(242, 201, 76))
    im.save(path, format="PNG")


def test_phase4_step43_jianying_and_otio_fcpxml_dual_export_with_redteam(client, tmp_path: Path) -> None:
    img_path = tmp_path / "product_hero.png"
    _make_product_still(img_path)
    m_img = client.post(
        "/api/v1/media/mount",
        json={"path": str(img_path), "license_status": "unverified"},
    ).json()["media"]["id"]

    voice_path = tmp_path / "voice_65s.wav"
    _make_voice_wav(voice_path, duration_s=6.5)
    m_voice = client.post(
        "/api/v1/media/mount",
        json={"path": str(voice_path), "license_status": "owned"},
    ).json()["media"]["id"]

    p = client.post(
        "/api/v1/projects",
        json={
            "title": "AURORA X1 双轨逃生舱测试",
            "blueprint_type": "product_ad",
            "intake_source": "brief",
            "target_platform": "douyin",
            "aspect_ratio": "9:16",
            "target_duration_ms": 6500,
            "goal": "高客单转化",
            "brief_text": "验证剪映专业版草稿与 OpenTimelineIO / FCPXML 双轨导出及版权红队门禁。",
            "budget_cap_cny": 120.0,
        },
    )
    assert p.status_code == 201, p.text
    pid = p.json()["id"]

    # 1. 红队负面用例 A：空项目无 V1 镜头 -> 剪映与 OTIO 均返回 409 NO_TIMELINE_CLIPS
    r_jy_empty = client.post(
        f"/api/v1/projects/{pid}/exports/jianying",
        json={"install_to_local_jianying": False, "copy_media_into_draft": False},
    )
    assert r_jy_empty.status_code == 409, r_jy_empty.text
    assert r_jy_empty.json()["error"]["detail"]["reason"] == "NO_TIMELINE_CLIPS"

    r_otio_empty = client.post(
        f"/api/v1/projects/{pid}/exports/otio",
        json={"copy_media_into_bundle": False},
    )
    assert r_otio_empty.status_code == 409, r_otio_empty.text
    assert r_otio_empty.json()["error"]["detail"]["reason"] == "NO_TIMELINE_CLIPS"

    # 2. 绑定未核验锚图 + 创建脚本 + Audio-Lock + 关键帧 + 编译 6 轨 Timeline IR（含 SFX 与 BGM）
    assert (
        client.post(
            f"/api/v1/projects/{pid}/bible-assets",
            json={
                "asset_type": "product",
                "name": "AURORA X1",
                "canonical_prompt": "黑金机身咖啡机",
                "anchor_media_ids": [m_img],
                "locked": True,
            },
        ).status_code
        == 201
    )

    vid = client.post(
        f"/api/v1/projects/{pid}/plans/manual",
        json={"script_text": "黑金光刀划过机身。十五巴黄金萃取释放大师醇香。立刻预约旗舰首发。"},
    ).json()["id"]

    r_al = client.post(
        f"/api/v1/projects/{pid}/plans/{vid}/audio-lock",
        json={"source_mode": "uploaded_voice", "uploaded_audio_media_id": m_voice, "include_bgm": True},
    )
    assert r_al.status_code == 200, r_al.text
    shots = r_al.json()["shots"]
    assert len(shots) >= 2

    for sh in shots:
        assert (
            client.put(
                f"/api/v1/projects/{pid}/shots/{sh['id']}/frames",
                json={"keyframe_media_id": m_img},
            ).status_code
            == 200
        )

    r_comp = client.post(
        f"/api/v1/projects/{pid}/timeline/compile",
        json={"auto_populate_sfx": True},
    )
    assert r_comp.status_code == 200, r_comp.text

    # 3. 红队负面用例 B：存在 unverified 素材时，require_clean_export=True 必须 409 硬拦截！
    r_jy_blocked = client.post(
        f"/api/v1/projects/{pid}/exports/jianying",
        json={
            "install_to_local_jianying": False,
            "copy_media_into_draft": False,
            "require_clean_export": True,
        },
    )
    assert r_jy_blocked.status_code == 409, r_jy_blocked.text
    assert r_jy_blocked.json()["error"]["detail"]["reason"] == "UNLICENSED_MEDIA_BLOCKED"

    r_otio_blocked = client.post(
        f"/api/v1/projects/{pid}/exports/otio",
        json={"copy_media_into_bundle": False, "require_clean_export": True},
    )
    assert r_otio_blocked.status_code == 409, r_otio_blocked.text
    assert r_otio_blocked.json()["error"]["detail"]["reason"] == "UNLICENSED_MEDIA_BLOCKED"

    # 4. 红队负面用例 C：允许预览模式导出 -> 剪映顶层强制注入 PREVIEW - UNLICENSED 水印轨，OTIO/FCPXML 标记未核验
    r_jy_wm = client.post(
        f"/api/v1/projects/{pid}/exports/jianying",
        json={
            "draft_name": "RedTeam_Unlicensed_Preview",
            "install_to_local_jianying": False,
            "copy_media_into_draft": False,
            "require_clean_export": False,
        },
    )
    assert r_jy_wm.status_code == 201, r_jy_wm.text
    jy_wm = r_jy_wm.json()
    assert jy_wm["watermark_enforced"] is True
    assert jy_wm["verification"]["verified"] is True
    assert jy_wm["verification"]["watermark_track_injected"] is True
    assert jy_wm["verification"]["compliance_tag"] == "UNLICENSED_PREVIEW_ONLY"

    wm_content = json.loads((Path(jy_wm["output_dir"]) / "draft_content.json").read_text(encoding="utf-8"))
    assert wm_content["aivs_compliance"]["compliance_tag"] == "UNLICENSED_PREVIEW_ONLY"
    assert any("PREVIEW - UNLICENSED" in t["content"] for t in wm_content["materials"]["texts"])

    r_otio_wm = client.post(
        f"/api/v1/projects/{pid}/exports/otio",
        json={
            "bundle_name": "RedTeam_OTIO_Unlicensed",
            "copy_media_into_bundle": False,
            "require_clean_export": False,
        },
    )
    assert r_otio_wm.status_code == 201, r_otio_wm.text
    otio_wm = r_otio_wm.json()
    assert otio_wm["watermark_enforced"] is True
    assert otio_wm["verification"]["verified"] is True
    assert otio_wm["verification"]["compliance_tag"] == "UNLICENSED_PREVIEW_ONLY"
    wm_fcpxml_files = list(Path(otio_wm["output_dir"]).glob("*.fcpxml"))
    assert len(wm_fcpxml_files) == 1
    wm_fcpxml_text = wm_fcpxml_files[0].read_text(encoding="utf-8")
    assert "PREVIEW - UNLICENSED" in wm_fcpxml_text
    assert 'id="ts_wm"' in wm_fcpxml_text

    # 5. 将素材版权核验为 owned -> 正向全链路导出干净商用剪映草稿 & OTIO/FCPXML
    r_lic = client.patch(f"/api/v1/media/{m_img}/license", json={"license_status": "owned"})
    assert r_lic.status_code == 200, r_lic.text

    r_jy_clean = client.post(
        f"/api/v1/projects/{pid}/exports/jianying",
        json={
            "draft_name": "AURORA_Clean_Jianying",
            "copy_media_into_draft": True,
            "install_to_local_jianying": False,
            "require_clean_export": True,
        },
    )
    assert r_jy_clean.status_code == 201, r_jy_clean.text
    jy_clean = r_jy_clean.json()
    assert jy_clean["watermark_enforced"] is False
    ver_jy = jy_clean["verification"]
    assert ver_jy["verified"] is True
    assert ver_jy["within_one_frame"] is True
    assert ver_jy["max_track_drift_ms"] == 0.0
    assert ver_jy["dangling_material_refs"] == 0
    assert ver_jy["missing_media_files"] == 0
    assert ver_jy["watermark_track_injected"] is False
    assert ver_jy["compliance_tag"] == "COMMERCIAL_CLEAN"
    assert ver_jy["video_clips_count"] == len(shots)
    assert ver_jy["audio_clips_count"] >= 2
    assert ver_jy["subtitle_clips_count"] >= 2

    # 深度解析 draft_content.json & draft_meta_info.json & ZIP 下载
    jy_dir = Path(jy_clean["output_dir"])
    dc = json.loads((jy_dir / "draft_content.json").read_text(encoding="utf-8"))
    dm = json.loads((jy_dir / "draft_meta_info.json").read_text(encoding="utf-8"))
    assert dc["version"] == 360000
    assert dc["fps"] == 30
    assert dm["draft_id"] == dc["id"]
    assert dc["duration"] == dm["tm_duration"]
    assert len(dc["materials"]["videos"]) == len(shots)
    assert len(dc["materials"]["audios"]) >= 2
    assert (jy_dir / "Resources").is_dir()

    r_dl_jy = client.get(jy_clean["download_url"])
    assert r_dl_jy.status_code == 200
    assert "zip" in r_dl_jy.headers["content-type"]
    with zipfile.ZipFile(jy_clean["zip_path"], "r") as zf:
        names = zf.namelist()
        assert any(n.endswith("draft_content.json") for n in names)
        assert any(n.endswith("draft_meta_info.json") for n in names)
        assert any(n.endswith(".srt") for n in names)

    # 6. 干净商用 OTIO + FCPXML v1.9 导出与官方 otiotool 真机校验
    r_otio_clean = client.post(
        f"/api/v1/projects/{pid}/exports/otio",
        json={
            "bundle_name": "AURORA_Clean_OTIO",
            "copy_media_into_bundle": True,
            "require_clean_export": True,
        },
    )
    assert r_otio_clean.status_code == 201, r_otio_clean.text
    otio_clean = r_otio_clean.json()
    assert otio_clean["watermark_enforced"] is False
    ver_ot = otio_clean["verification"]
    assert ver_ot["verified"] is True
    assert ver_ot["within_one_frame"] is True
    assert ver_ot["max_track_drift_ms"] < ver_ot["frame_duration_ms"]
    assert ver_ot["dangling_material_refs"] == 0
    assert ver_ot["missing_media_files"] == 0
    assert ver_ot["compliance_tag"] == "COMMERCIAL_CLEAN"
    assert len(ver_ot["cli_output_excerpt"]) > 0

    otio_dir = Path(otio_clean["output_dir"])
    otio_file = next(otio_dir.glob("*.otio"))
    fcpxml_file = next(otio_dir.glob("*.fcpxml"))
    srt_file = next(otio_dir.glob("*.srt"))
    manifest = json.loads((otio_dir / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["compliance_tag"] == "COMMERCIAL_CLEAN"
    assert srt_file.read_text(encoding="utf-8").strip() != ""

    # 使用官方 OpenTimelineIO SDK 独立回读核验轨道、Gap 与 Marker
    tl = otio.adapters.read_from_file(str(otio_file))
    assert isinstance(tl, otio.schema.Timeline)
    assert len(tl.video_tracks()) == 1
    assert len(tl.audio_tracks()) >= 2
    assert len(tl.video_tracks()[0].markers) == ver_ot["subtitle_clips_count"]

    # 使用 ElementTree 解析 FCPXML v1.9 并核验 text-style-def 完备性
    xml_root = ET.fromstring(fcpxml_file.read_text(encoding="utf-8"))
    assert xml_root.tag == "fcpxml"
    assert xml_root.attrib["version"] == "1.9"
    assert len(xml_root.findall(".//spine/asset-clip")) == len(shots)
    assert len(xml_root.findall(".//title/text-style-def")) == ver_ot["subtitle_clips_count"]

    # 7. 校验 open-folder dry_run 与台账总览 API
    r_open = client.post(f"/api/v1/projects/{pid}/exports/{otio_clean['export_id']}/open-folder?dry_run=true")
    assert r_open.status_code == 200, r_open.text
    assert r_open.json()["ok"] is True

    r_ov = client.get(f"/api/v1/projects/{pid}/exports")
    assert r_ov.status_code == 200, r_ov.text
    ov = r_ov.json()
    assert ov["watermark_enforced"] is False
    assert ov["environment"]["otiotool_available"] is True
    assert len(ov["exports"]) == 4
