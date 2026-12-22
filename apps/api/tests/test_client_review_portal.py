from __future__ import annotations

import subprocess
import time
from pathlib import Path

from PIL import Image, ImageDraw

from app.core.media_probe import find_media_binary
from app.models.domain import PlanVersion, Project, Shot, utc_now_iso


def _make_demo_mp4(path: Path, duration_s: float = 16.0) -> Path:
    ffmpeg_bin = find_media_binary("ffmpeg")
    assert ffmpeg_bin, "需要 FFmpeg 生成测试审片视频"
    subprocess.run(
        [
            ffmpeg_bin,
            "-y",
            "-hide_banner",
            "-loglevel",
            "error",
            "-f",
            "lavfi",
            "-i",
            f"testsrc2=size=720x1280:rate=30:duration={duration_s}",
            "-f",
            "lavfi",
            "-i",
            f"sine=frequency=440:duration={duration_s}",
            "-c:v",
            "libx264",
            "-preset",
            "ultrafast",
            "-bf",
            "0",
            "-g",
            "15",
            "-pix_fmt",
            "yuv420p",
            "-c:a",
            "aac",
            "-b:a",
            "128k",
            str(path),
        ],
        check=True,
        capture_output=True,
        timeout=45,
    )
    return path


def test_phase5_step52_lightweight_frameio_pin_mapping_and_overlimit_change_order(
    client, db_session, tmp_path: Path
) -> None:
    # 1. 创建商业项目（合同约定免费修改 2 轮，报价 ¥20,000）
    p = client.post(
        "/api/v1/projects",
        json={
            "title": "AURORA X1 客户审片门户验收项目",
            "blueprint_type": "product_ad",
            "intake_source": "brief",
            "target_platform": "douyin",
            "aspect_ratio": "9:16",
            "target_duration_ms": 16000,
            "goal": "高客单转化",
            "brief_text": "验证 Phase 5 红线 #2：00:12.400 画面打点回流 Shot + 第 3 轮超次变更增补单。",
            "budget_cap_cny": 200.0,
            "max_free_revisions": 2,
        },
    )
    assert p.status_code == 201, p.text
    pid = p.json()["id"]

    # 绑定商业订单 ¥20,000（用于自动测算 15% 超次增补费 = ¥3,000）
    r_ord = client.post(
        "/api/v1/orders",
        json={
            "project_id": pid,
            "client_name": "极光咖啡品牌部",
            "quote_cny": 20000.0,
            "deposit_cny": 10000.0,
            "status": "in_production",
        },
    )
    assert r_ord.status_code == 201, r_ord.text

    # 红队 A：伪造无效 Token -> 403 REVIEW_TOKEN_INVALID
    r_fake = client.get("/api/v1/review-portal/rv_nonexistent_token_999")
    assert r_fake.status_code == 403, r_fake.text
    assert r_fake.json()["error"]["code"] == "REVIEW_TOKEN_INVALID"

    # 红队 B：项目尚未生成任何视频 -> 409 NO_REVIEWABLE_VIDEO
    r_novid = client.post(
        f"/api/v1/projects/{pid}/reviews/sessions",
        json={"client_name": "王总监", "milestone": "rough_cut"},
    )
    assert r_novid.status_code == 409, r_novid.text
    assert r_novid.json()["error"]["detail"]["reason"] == "NO_REVIEWABLE_VIDEO"

    # 2. 写入 5 个严格时间窗的原子分镜（每镜 3,200ms -> 0..16,000ms，00:12.400 落入 Shot #4 [9600..12800)）
    pv = PlanVersion(
        project_id=pid,
        version_no=1,
        direction_index=0,
        directions_json="[]",
        script_text="商业审片测试脚本。",
        ad_law_warnings_json="[]",
        created_by="human",
        created_at=utc_now_iso(),
    )
    db_session.add(pv)
    db_session.flush()
    proj_orm = db_session.get(Project, pid)
    assert proj_orm is not None
    proj_orm.active_plan_version_id = pv.id

    created_shots: list[Shot] = []
    for i in range(5):
        sh = Shot(
            plan_version_id=pv.id,
            order_index=i,
            beat_label=f"商业卖点段落 #{i + 1}",
            start_ms=i * 3200,
            duration_ms=3200,
            shot_size="特写",
            camera_motion="慢推",
            visual_desc=f"第 {i + 1} 镜机身光影展示",
            narration_text=f"第 {i + 1} 句旁白",
        )
        db_session.add(sh)
        created_shots.append(sh)
    db_session.commit()
    for sh in created_shots:
        db_session.refresh(sh)
    shot4 = created_shots[3]  # [9600..12800ms) -> 00:12.400 必须精准命中它！

    # 挂载 16s 测试视频并签发带物理动态水印的加密审片外链
    demo_mp4 = _make_demo_mp4(tmp_path / "rough_cut_16s.mp4", duration_s=16.0)
    m_vid = client.post(
        "/api/v1/media/mount",
        json={"path": str(demo_mp4), "license_status": "owned"},
    ).json()["media"]["id"]

    r_sess = client.post(
        f"/api/v1/projects/{pid}/reviews/sessions",
        json={
            "client_name": "极光品牌部 · 王总监",
            "milestone": "rough_cut",
            "media_id": m_vid,
            "expires_hours": 48,
            "burn_physical_watermark": True,
        },
    )
    assert r_sess.status_code == 201, r_sess.text
    sess = r_sess.json()
    token = sess["token"]
    assert "极光品牌部 · 王总监" in sess["watermark_text"]
    assert "审片专用" in sess["watermark_text"]
    assert sess["physical_watermark_burned"] is True
    assert sess["watermarked_media_id"] is not None

    # 3. Phase 5 红线 #2 核心验证 1：外部客户在 00:12.400 (12400ms) 处点击画面打点提交批注
    r_pub = client.get(f"/api/v1/review-portal/{token}")
    assert r_pub.status_code == 200, r_pub.text
    assert r_pub.json()["max_free_revisions"] == 2

    r_pin = client.post(
        f"/api/v1/review-portal/{token}/comments",
        json={
            "timestamp_ms": 12400,
            "coord_x_norm": 0.42,
            "coord_y_norm": 0.61,
            "author_name": "王总监",
            "comment_text": "00:12.400 处机身左上角高光略过曝，请压暗一点并放大价格标签。",
        },
    )
    assert r_pin.status_code == 201, r_pin.text
    pin = r_pin.json()
    assert pin["timecode_str"] == "00:12.400"
    assert pin["shot_id"] == shot4.id
    assert pin["shot_index"] == 4
    assert pin["coord_x_norm"] == 0.42
    assert pin["coord_y_norm"] == 0.61

    # 本地工作台实时收到并精准定位至 Shot #4
    r_local = client.get(f"/api/v1/projects/{pid}/reviews")
    assert r_local.status_code == 200, r_local.text
    local_ov = r_local.json()
    assert len(local_ov["comments"]) == 1
    assert local_ov["comments"][0]["shot_id"] == shot4.id
    assert local_ov["comments"][0]["shot_index"] == 4
    assert local_ov["comments"][0]["timecode_str"] == "00:12.400"

    # 绑定一张 1:1 商业产品方形关键帧（底部画一个金色杯子），验证重抽不裁飞杯子 + Before/After 局部精修对比！
    sq_img = tmp_path / "shot4_square_cup.png"
    im_sq = Image.new("RGB", (800, 800), (14, 16, 22))
    d_sq = ImageDraw.Draw(im_sq)
    d_sq.rectangle([280, 120, 520, 360], fill=(80, 85, 96), outline=(242, 201, 76), width=6)
    d_sq.rectangle([260, 520, 540, 740], fill=(160, 110, 48), outline=(255, 220, 120), width=8)
    im_sq.save(sq_img, format="PNG")
    m_sq = client.post("/api/v1/media/mount", json={"path": str(sq_img), "license_status": "owned"}).json()["media"]["id"]
    shot4.keyframe_media_id = m_sq
    db_session.add(shot4)
    db_session.commit()

    # Rev.2 验证：带客户原话一键局部重抽 Shot #4（含未锁 Animatic 409 红队拦截 + 锁稿后 202 产出 Before/After + 竖屏保杯子）
    r_rw_block = client.post(f"/api/v1/projects/{pid}/reviews/comments/{pin['id']}/rework-shot", json={"take_count": 2})
    assert r_rw_block.status_code == 409, r_rw_block.text
    assert r_rw_block.json()["error"]["code"] == "ANIMATIC_NOT_LOCKED"

    # 锁定 Animatic 后再次一键带客户原话派发单镜重抽
    proj_orm.stage = "ANIMATIC_REVIEW"
    proj_orm.animatic_locked = 1
    db_session.commit()

    r_rw_ok = client.post(f"/api/v1/projects/{pid}/reviews/comments/{pin['id']}/rework-shot", json={"take_count": 2})
    assert r_rw_ok.status_code == 202, r_rw_ok.text
    rw_data = r_rw_ok.json()
    assert rw_data["shot_id"] == shot4.id
    assert rw_data["shot_index"] == 4
    assert rw_data["before_preview_url"] is not None
    assert rw_data["after_preview_url"] is not None
    assert "完整保留原主体构图" in rw_data["applied_adjustments"]
    assert "00:12.400 处机身左上角高光略过曝" in rw_data["patched_prompt"]
    deadline = time.perf_counter() + 60.0
    job_status = ""
    while time.perf_counter() < deadline:
        jr = client.get(f"/api/v1/jobs/{rw_data['job_id']}").json()
        job_status = jr["status"]
        if job_status in ("succeeded", "failed", "cancelled"):
            break
        time.sleep(0.25)
    assert job_status == "succeeded"

    # 验证 1:1 方图重抽后为 9:16 竖屏（height > width，绝不被切成 16:9 横屏切掉底部杯子！）
    vf_after = client.get(f"/api/v1/projects/{pid}/video-factory").json()
    s4_vf = next(s for s in vf_after["shots"] if s["shot_id"] == shot4.id)
    assert len(s4_vf["takes"]) >= 2
    assert s4_vf["takes"][-1]["height"] > s4_vf["takes"][-1]["width"]

    # 核验工作台列表自动带上 Before/After 对比链接与新重抽视频链接，并支持一键采纳定稿
    local_after_rw = client.get(f"/api/v1/projects/{pid}/reviews").json()
    c0 = local_after_rw["comments"][0]
    assert c0["rework_job_id"] == rw_data["job_id"]
    assert c0["before_preview_url"] and c0["after_preview_url"] and c0["after_video_url"]

    r_apply = client.post(f"/api/v1/projects/{pid}/reviews/comments/{pin['id']}/apply-rework")
    assert r_apply.status_code == 200, r_apply.text
    assert r_apply.json()["resolved"] is True
    assert r_apply.json()["rework_applied"] is True

    # 4. Phase 5 红线 #2 核心验证 2：连续提交第 1/2/3 轮改稿 -> 第 3 轮触发超次变更提示与增补单！
    r_rev1 = client.post(f"/api/v1/review-portal/{token}/request-revision", json={"reason": "第 1 轮常规精修"}).json()
    assert r_rev1["revision_count"] == 1
    assert r_rev1["over_limit_alert"] is False
    assert r_rev1["change_order"] is None

    r_rev2 = client.post(f"/api/v1/review-portal/{token}/request-revision", json={"reason": "第 2 轮字幕微调"}).json()
    assert r_rev2["revision_count"] == 2
    assert r_rev2["remaining_free_revisions"] == 0
    assert r_rev2["over_limit_alert"] is False

    r_rev3 = client.post(
        f"/api/v1/review-portal/{token}/request-revision",
        json={"reason": "第 3 轮临时追加全新包装镜头"},
    ).json()
    assert r_rev3["revision_count"] == 3
    assert r_rev3["over_limit_alert"] is True
    assert r_rev3["change_order"] is not None
    assert r_rev3["change_order"]["round_no"] == 3
    assert r_rev3["change_order"]["extra_round_index"] == 1
    assert r_rev3["change_order"]["suggested_fee_cny"] == 3000.0  # 20000 * 15%

    # 5. 客户点击「确认锁定」写入 SHA-256 不可篡改里程碑凭证
    r_lock = client.post(
        f"/api/v1/review-portal/{token}/approve-lock",
        json={"approved_by": "王总监", "approval_note": "画面与配音确认通过，锁定定稿。"},
    )
    assert r_lock.status_code == 201, r_lock.text
    cert = r_lock.json()
    assert len(cert["sha256_digest"]) == 64
    assert cert["milestone"] == "rough_cut"

    # 6. 红队 C：制片方一键吊销外链 -> 外部访问立即 403 TOKEN_REVOKED 拦截！
    assert client.post(f"/api/v1/projects/{pid}/reviews/sessions/{token}/revoke").status_code == 200
    r_after_revoke = client.get(f"/api/v1/review-portal/{token}")
    assert r_after_revoke.status_code == 403
    assert r_after_revoke.json()["error"]["detail"]["reason"] == "TOKEN_REVOKED"
