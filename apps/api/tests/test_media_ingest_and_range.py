from __future__ import annotations

import subprocess
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.core.media_probe import find_media_binary


def _make_sample_video(out_path: Path, width: int = 1280, height: int = 720, duration_s: int = 2) -> Path:
    ffmpeg = find_media_binary("ffmpeg")
    assert ffmpeg is not None, "测试环境必须具备 ffmpeg"
    cmd = [
        ffmpeg,
        "-y",
        "-hide_banner",
        "-loglevel",
        "error",
        "-f",
        "lavfi",
        "-i",
        f"testsrc2=size={width}x{height}:rate=25:duration={duration_s}",
        "-f",
        "lavfi",
        "-i",
        f"sine=frequency=440:duration={duration_s}",
        "-c:v",
        "libx264",
        "-preset",
        "ultrafast",
        "-pix_fmt",
        "yuv420p",
        "-c:a",
        "aac",
        "-movflags",
        "+faststart",
        str(out_path),
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
    assert proc.returncode == 0, proc.stderr
    return out_path


def _make_sample_image(out_path: Path, width: int = 1080, height: int = 1920) -> Path:
    ffmpeg = find_media_binary("ffmpeg")
    assert ffmpeg is not None
    cmd = [
        ffmpeg,
        "-y",
        "-hide_banner",
        "-loglevel",
        "error",
        "-f",
        "lavfi",
        "-i",
        f"color=c=0x1e293b:s={width}x{height}:d=1",
        "-frames:v",
        "1",
        str(out_path),
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
    assert proc.returncode == 0, proc.stderr
    return out_path


def test_health_detects_installed_ffmpeg_and_ffprobe(client: TestClient) -> None:
    data = client.get("/api/v1/health").json()
    assert data["status"] == "ok"
    assert data["toolchain"]["ffmpeg_available"] is True
    assert data["toolchain"]["ffprobe_available"] is True


def test_zero_copy_mount_ffprobe_thumbnail_dedup_and_safe_delete(
    client: TestClient, tmp_path: Path
) -> None:
    video_path = _make_sample_video(tmp_path / "咖啡机主镜头_4k测试.mp4", width=1280, height=720, duration_s=2)
    raw_bytes = video_path.read_bytes()

    # 1. 首次零拷贝挂载
    r1 = client.post(
        "/api/v1/media/mount",
        json={
            "path": str(video_path),
            "license_status": "client_authorized",
            "license_holder": "极光咖啡品牌方",
        },
    )
    assert r1.status_code == 201, r1.text
    res1 = r1.json()
    assert res1["deduplicated"] is False
    m = res1["media"]
    assert m["storage_mode"] == "local_mount"
    assert m["width"] == 1280
    assert m["height"] == 720
    assert m["fps"] == pytest.approx(25.0, abs=0.5)
    assert m["duration_ms"] is not None and 1800 <= m["duration_ms"] <= 2300
    assert m["size_bytes"] == len(raw_bytes)
    assert m["metadata"]["probe_status"] == "ok"
    assert m["metadata"]["has_audio"] is True
    assert m["has_thumbnail"] is True

    # 2. 缩略图与原始中文文件名下载校验
    thumb = client.get(m["thumbnail_url"])
    assert thumb.status_code == 200
    assert thumb.headers["content-type"].startswith("image/jpeg")
    assert thumb.content[:2] == b"\xff\xd8"  # Valid JPEG SOI header

    dl = client.get(m["download_url"])
    assert dl.status_code == 200
    assert "filename*=UTF-8''" in dl.headers.get("content-disposition", "")
    assert dl.content == raw_bytes

    # 3. 重复挂载同一文件 -> 自动 SHA-256 去重复用
    r2 = client.post("/api/v1/media/mount", json={"path": str(video_path)})
    assert r2.status_code == 201
    assert r2.json()["deduplicated"] is True
    assert r2.json()["media"]["id"] == m["id"]

    # 4. 安全删除 local_mount 记录 -> 绝不能删除用户的外部原文件！
    r_del = client.delete(f"/api/v1/media/{m['id']}")
    assert r_del.status_code == 200
    assert r_del.json()["physical_file_deleted"] is False
    assert video_path.is_file(), "零拷贝挂载记录删除时严禁删掉用户磁盘原文件！"


def test_http_range_206_streaming_and_red_team_416(client: TestClient, tmp_path: Path) -> None:
    video_path = _make_sample_video(tmp_path / "range_seek.mp4", width=640, height=360, duration_s=2)
    raw = video_path.read_bytes()
    total = len(raw)
    assert total > 4096

    m = client.post("/api/v1/media/mount", json={"path": str(video_path)}).json()["media"]
    url = m["stream_url"]

    # 1. HEAD 请求返回 Accept-Ranges 与完整长度，无响应体
    r_head = client.head(url)
    assert r_head.status_code == 200
    assert r_head.headers["accept-ranges"] == "bytes"
    assert int(r_head.headers["content-length"]) == total
    assert r_head.headers["etag"] == f'"{m["sha256"]}"'
    assert r_head.content == b""

    # 2. 标准前段分片 bytes=0-1023
    r_p1 = client.get(url, headers={"Range": "bytes=0-1023"})
    assert r_p1.status_code == 206
    assert r_p1.headers["content-range"] == f"bytes 0-1023/{total}"
    assert int(r_p1.headers["content-length"]) == 1024
    assert r_p1.content == raw[0:1024]

    # 3. 开放尾部拖动 bytes=2048-
    r_p2 = client.get(url, headers={"Range": "bytes=2048-"})
    assert r_p2.status_code == 206
    assert r_p2.headers["content-range"] == f"bytes 2048-{total - 1}/{total}"
    assert r_p2.content == raw[2048:]

    # 4. 尾部后缀分片 bytes=-512（MP4 moov 探测必备）
    r_suf = client.get(url, headers={"Range": "bytes=-512"})
    assert r_suf.status_code == 206
    assert r_suf.headers["content-range"] == f"bytes {total - 512}-{total - 1}/{total}"
    assert r_suf.content == raw[-512:]

    # 5. 红队非法/越界 Range 攻击 -> 必须全部返回 416 Range Not Satisfiable
    for bad_range in (f"bytes={total}-", f"bytes={total + 100}-{total + 200}", "bytes=500-100", "bytes=-0", "items=0-10"):
        r_bad = client.get(url, headers={"Range": bad_range})
        assert r_bad.status_code == 416, f"Range '{bad_range}' should return 416"
        assert r_bad.headers["content-range"] == f"bytes */{total}"


def test_streaming_cas_upload_dedup_refcount_gc_and_directory_mount(
    client: TestClient, tmp_path: Path
) -> None:
    img_path = _make_sample_image(tmp_path / "产品白底锚定图.png", width=1080, height=1920)
    img_bytes = img_path.read_bytes()

    # 1. 流式上传至 CAS
    r_up1 = client.post(
        "/api/v1/media/upload",
        files={"file": ("产品白底锚定图.png", img_bytes, "image/png")},
        data={"license_status": "owned", "license_holder": "本工作室自拍"},
    )
    assert r_up1.status_code == 201, r_up1.text
    m1 = r_up1.json()["media"]
    assert r_up1.json()["deduplicated"] is False
    assert m1["storage_mode"] == "cas_copy"
    assert m1["width"] == 1080 and m1["height"] == 1920
    assert m1["has_thumbnail"] is True
    cas_file = Path(m1["abs_path"])
    assert cas_file.is_file()

    # 2. 相同文件再次上传（deduplicate=false）-> 共用同一份 CAS 物理文件，删除第 1 条不删磁盘，删第 2 条才回收！
    r_up2 = client.post(
        "/api/v1/media/upload",
        files={"file": ("副本.png", img_bytes, "image/png")},
        data={"deduplicate": "false"},
    )
    assert r_up2.status_code == 201
    m2 = r_up2.json()["media"]
    assert m2["id"] != m1["id"]
    assert m2["abs_path"] == m1["abs_path"]

    d1 = client.delete(f"/api/v1/media/{m1['id']}").json()
    assert d1["physical_file_deleted"] is False
    assert cas_file.is_file(), "仍有其他记录引用 CAS 物理文件时绝不能删除！"

    d2 = client.delete(f"/api/v1/media/{m2['id']}").json()
    assert d2["physical_file_deleted"] is True
    assert not cas_file.exists(), "引用计数归零后应自动回收 CAS 物理文件！"

    # 3. 批量目录挂载（混合合法素材 + 危险 .exe 文件自动跳过）
    batch_dir = tmp_path / "client_drop"
    batch_dir.mkdir()
    _make_sample_image(batch_dir / "hero_front.png", 800, 800)
    (batch_dir / "brief.txt").write_text("产品卖点说明", encoding="utf-8")
    (batch_dir / "virus.exe").write_bytes(b"MZ_FAKE_EXE")

    r_dir = client.post(
        "/api/v1/media/mount-directory",
        json={"directory": str(batch_dir), "license_status": "client_authorized", "license_holder": "某品牌"},
    )
    assert r_dir.status_code == 201, r_dir.text
    bd = r_dir.json()
    assert bd["mounted_count"] == 2
    assert bd["skipped_count"] == 1
    assert "virus.exe" in bd["skipped_files"]

    # 按 media_kind SQL 过滤校验
    imgs = client.get("/api/v1/media", params={"media_kind": "image"}).json()
    docs = client.get("/api/v1/media", params={"media_kind": "document"}).json()
    assert len(imgs) == 1 and imgs[0]["original_name"] == "hero_front.png"
    assert len(docs) == 1 and docs[0]["original_name"] == "brief.txt"


def test_license_update_unblocks_compliance_gate_and_red_team_ingest_rejections(
    client: TestClient, tmp_path: Path
) -> None:
    # 1. 红队拒绝用例
    bad_exe = tmp_path / "tool.exe"
    bad_exe.write_bytes(b"MZ1234")
    assert client.post("/api/v1/media/mount", json={"path": str(bad_exe)}).status_code == 415
    assert client.post("/api/v1/media/mount", json={"path": str(tmp_path / "nope.mp4")}).status_code == 404
    assert client.post("/api/v1/media/mount", json={"path": str(tmp_path)}).status_code == 400
    assert (
        client.post("/api/v1/media/upload", files={"file": ("empty.mp4", b"", "video/mp4")}).status_code == 400
    )
    assert (
        client.post("/api/v1/media/upload", files={"file": ("run.bat", b"echo hi", "text/plain")}).status_code == 415
    )

    # 2. 版权门禁全链路联动：上传 unverified 产品图 -> 绑定圣经 -> 门禁锁水印 -> PATCH 补录授权 -> 门禁绿灯！
    img = _make_sample_image(tmp_path / "bottle.png", 600, 600)
    m = client.post(
        "/api/v1/media/mount",
        json={"path": str(img), "license_status": "unverified"},
    ).json()["media"]

    proj = client.post(
        "/api/v1/projects",
        json={
            "title": "香氛联调项目",
            "blueprint_type": "product_ad",
            "intake_source": "自有素材",
            "goal": "产品销售",
            "brief_text": "验证素材授权实时联动门禁。",
        },
    ).json()
    client.post(
        f"/api/v1/projects/{proj['id']}/bible-assets",
        json={
            "asset_type": "product",
            "name": "瓶身主体",
            "canonical_prompt": "玻璃瓶",
            "anchor_media_ids": [m["id"]],
            "locked": True,
        },
    )

    assert client.get(f"/api/v1/projects/{proj['id']}/compliance-gate").json()["watermark_enforced"] is True

    # 客户签字授权后更新 license_status
    r_lic = client.patch(
        f"/api/v1/media/{m['id']}/license",
        json={
            "license_status": "client_authorized",
            "license_holder": "香氛品牌方",
            "license_expires_at": "2099-12-31T00:00:00.000Z",
        },
    )
    assert r_lic.status_code == 200
    assert r_lic.json()["license_status"] == "client_authorized"

    gate_after = client.get(f"/api/v1/projects/{proj['id']}/compliance-gate").json()
    assert gate_after["watermark_enforced"] is False
    assert gate_after["master_export_allowed"] is True
