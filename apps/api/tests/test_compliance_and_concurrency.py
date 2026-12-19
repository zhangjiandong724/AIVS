from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.models.domain import CostLedger, MediaFile, utc_now_iso


def test_red_team_compliance_watermark_gate_blocks_unverified_and_expired_media(
    client: TestClient, db_session: Session
) -> None:
    now = utc_now_iso()
    # 准备 3 个不同版权状态的媒体文件
    mf_ok = MediaFile(
        sha256="1" * 64,
        original_name="client_bottle_clean.png",
        storage_mode="cas_copy",
        abs_path="/storage/cas/1.png",
        mime_type="image/png",
        size_bytes=512000,
        license_status="client_authorized",
        license_holder="琥珀香氛品牌方",
        license_expires_at="2099-12-31T00:00:00.000Z",
        created_at=now,
    )
    mf_unverified = MediaFile(
        sha256="2" * 64,
        original_name="unknown_stock_bg.mp4",
        storage_mode="local_mount",
        abs_path="/storage/mounts/bg.mp4",
        mime_type="video/mp4",
        size_bytes=2048000,
        license_status="unverified",
        created_at=now,
    )
    mf_expired = MediaFile(
        sha256="3" * 64,
        original_name="expired_bgm.wav",
        storage_mode="cas_copy",
        abs_path="/storage/cas/bgm.wav",
        mime_type="audio/wav",
        size_bytes=1024000,
        license_status="commercial_purchased",
        license_holder="某曲库",
        license_expires_at="2020-01-01T00:00:00.000Z",
        created_at=now,
    )
    db_session.add_all([mf_ok, mf_unverified, mf_expired])
    db_session.commit()

    # 创建商业广告项目并推到 QC_GATE
    proj = client.post(
        "/api/v1/projects",
        json={
            "title": "琥珀香氛 · 版权门禁实测项目",
            "blueprint_type": "product_ad",
            "intake_source": "自有素材",
            "goal": "品牌宣传",
            "brief_text": "测试未核验与过期授权拦截。",
        },
    ).json()
    pid = proj["id"]

    # 绑定合法的客户授权产品锚定图并锁定
    bible = client.post(
        f"/api/v1/projects/{pid}/bible-assets",
        json={
            "asset_type": "product",
            "name": "琥珀香氛瓶身",
            "canonical_prompt": "琥珀玻璃瓶",
            "anchor_media_ids": [mf_ok.id],
            "locked": True,
        },
    ).json()

    # 此时合规门禁应为绿色通行
    g_clean = client.get(f"/api/v1/projects/{pid}/compliance-gate").json()
    assert g_clean["watermark_enforced"] is False
    assert g_clean["master_export_allowed"] is True

    # 推进至 QC_GATE
    for st in ("BIBLE_LOCKED", "SCRIPT_APPROVED", "AUDIO_LOCKED", "ANIMATIC_REVIEW"):
        assert client.post(f"/api/v1/projects/{pid}/transition", json={"target_stage": st}).status_code == 200
    assert client.post(f"/api/v1/projects/{pid}/lock-animatic", json={"locked": True}).status_code == 200
    for st in ("SHOT_PRODUCTION", "POST_COMPOSE", "QC_GATE"):
        assert client.post(f"/api/v1/projects/{pid}/transition", json={"target_stage": st}).status_code == 200

    # 场景 A：混入未核验素材 + 授权已过期素材 -> 合规门禁强制变红且拦截无水印交付！
    client.patch(
        f"/api/v1/bible-assets/{bible['id']}",
        json={"anchor_media_ids": [mf_ok.id, mf_unverified.id, mf_expired.id]},
    )
    g_blocked = client.get(f"/api/v1/projects/{pid}/compliance-gate").json()
    assert g_blocked["watermark_enforced"] is True
    assert g_blocked["master_export_allowed"] is False
    assert len(g_blocked["blocked_items"]) == 2

    # 红队爆破：尝试进入 CLIENT_DELIVERY（未开启水印交付标志）-> 409 物理拦截！
    r_block = client.post(
        f"/api/v1/projects/{pid}/transition",
        json={"target_stage": "CLIENT_DELIVERY", "allow_watermarked_delivery": False},
    )
    assert r_block.status_code == 409
    assert r_block.json()["error"]["code"] == "COMPLIANCE_WATERMARK_ENFORCED"
    assert len(r_block.json()["error"]["detail"]["blocked_media_ids"]) == 2

    # 若明确声明仅交付带预览水印样片 -> 放行
    r_wm = client.post(
        f"/api/v1/projects/{pid}/transition",
        json={"target_stage": "CLIENT_DELIVERY", "allow_watermarked_delivery": True},
    )
    assert r_wm.status_code == 200


def test_sqlite_wal_20_threads_concurrent_write_stress(client: TestClient) -> None:
    """并发压测：20 线程同时向同一 SQLite WAL 库写入算力账本，要求 0 锁死、总额零误差。"""
    proj = client.post(
        "/api/v1/projects",
        json={
            "title": "WAL 并发压测项目",
            "blueprint_type": "product_ad",
            "intake_source": "直接下达制作任务",
            "goal": "商业获客",
            "brief_text": "20 线程并发写入测试",
            "budget_cap_cny": 500.0,
        },
    ).json()
    pid = proj["id"]
    manager = client.app.state.db_manager

    def worker(idx: int) -> None:
        with manager.session_factory() as s:
            s.add(
                CostLedger(
                    project_id=pid,
                    stage="SHOT_PRODUCTION",
                    adapter_type="image",
                    provider="local_comfyui",
                    model_name="flux-fp8",
                    usage_units=1,
                    unit_name="frame",
                    amount_cny=1.25,
                    is_retry=0,
                    created_at=utc_now_iso(),
                )
            )
            s.commit()

    with ThreadPoolExecutor(max_workers=20) as pool:
        list(pool.map(worker, range(20)))

    snap = client.get(f"/api/v1/projects/{pid}/budget").json()
    assert snap["ledger_count"] == 20
    assert snap["spent_cny"] == 25.0
