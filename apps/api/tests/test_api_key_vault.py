from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from app.core.config import Settings
from app.providers.cloud_adapters import HttpVideoRouterAdapter


def test_api_key_vault_full_lifecycle_and_mix_match(client: TestClient, test_settings: Settings) -> None:
    """验证 9 大厂商目录、脱敏保存、全栈接入、跨厂商按槽位混搭、一键切回本地保留档案及删除拦截。"""
    # 1. 初始读取：9 大预置商业厂商，0 条已保存档案，0 个云端激活槽位
    r0 = client.get("/api/v1/providers/vault")
    assert r0.status_code == 200
    ov0 = r0.json()
    assert len(ov0["vendors"]) == 9
    assert ov0["total_profiles"] == 0
    assert ov0["live_cloud_slot_count"] == 0
    vendor_ids = {v["vendor_id"] for v in ov0["vendors"]}
    assert {"aggregator_gateway", "volcengine_ark", "kling", "gemini", "deepseek"}.issubset(vendor_ids)

    # 2. 保存第 1 条：全模态聚合中继网关 Key（返回必须脱敏，绝不回传明文）
    secret_agg = "sk-token6688-secret-99887766"
    r1 = client.post(
        "/api/v1/providers/vault",
        json={
            "label": "主力聚合中继站",
            "vendor_id": "aggregator_gateway",
            "api_key": secret_agg,
            "routing_strategy": "stable",
            "notes": "1 Key 通全栈主力账号",
        },
    )
    assert r1.status_code == 200
    body1 = r1.json()
    prof_agg = body1["profile"]
    assert prof_agg["has_api_key"] is True
    assert prof_agg["api_key_masked"] == "sk-••••7766"
    assert secret_agg not in r1.text
    assert len(prof_agg["supported_slots"]) == 6

    # 确认落盘到 pytest 临时 storage 隔离目录，未污染真实工作区
    vault_file: Path = test_settings.resolved_storage_dir / "api_key_vault.json"
    assert vault_file.is_file()

    # 3. 编辑档案时不传 api_key，必须保留原密钥且更新 label/模型
    r_edit = client.post(
        "/api/v1/providers/vault",
        json={
            "profile_id": prof_agg["id"],
            "label": "主力聚合中继站（已调优）",
            "vendor_id": "aggregator_gateway",
            "default_models": {"llm": "deepseek-reasoner"},
        },
    )
    assert r_edit.status_code == 200
    prof_agg_updated = r_edit.json()["profile"]
    assert prof_agg_updated["label"] == "主力聚合中继站（已调优）"
    assert prof_agg_updated["api_key_masked"] == "sk-••••7766"
    assert prof_agg_updated["default_models"]["llm"] == "deepseek-reasoner"

    # 4. 保存第 2 条：可灵 Kling 官方视频 Key
    secret_kling = "kling-live-token-abcd1234"
    r2 = client.post(
        "/api/v1/providers/vault",
        json={
            "label": "可灵官方控镜视频",
            "vendor_id": "kling",
            "api_key": secret_kling,
            "routing_strategy": "quality",
        },
    )
    assert r2.status_code == 200
    prof_kling = r2.json()["profile"]
    assert prof_kling["api_key_masked"] == "kli••••1234"

    # 5. 一键启用聚合网关到全部 6 个槽位
    r_act1 = client.post(f"/api/v1/providers/vault/{prof_agg['id']}/activate", json={})
    assert r_act1.status_code == 200
    act1 = r_act1.json()
    assert len(act1["activated_slots"]) == 6
    assert act1["overview"]["live_cloud_slot_count"] == 6

    # 6. 再用可灵 Key 仅接管 video 槽位（验证跨厂商自由混搭）
    r_act2 = client.post(
        f"/api/v1/providers/vault/{prof_kling['id']}/activate",
        json={"slots": ["video"]},
    )
    assert r_act2.status_code == 200
    act2 = r_act2.json()
    assert act2["activated_slots"] == ["video"]

    providers_state = client.get("/api/v1/providers").json()
    slot_map = {s["slot"]: s for s in providers_state["slots"]}
    assert slot_map["llm"]["provider"] == "aggregator_gateway"
    assert slot_map["llm"]["model_name"] == "deepseek-reasoner"
    assert slot_map["video"]["provider"] == "kling"
    assert slot_map["video"]["model_name"] == "kling-4.5-preview"
    assert slot_map["video"]["api_key_masked"] == "kli••••1234"

    # 7. 一键切回全本地零成本（6 槽位回到本地/免费，但 2 条已存 Key 档案完整保留）
    r_reset = client.post("/api/v1/providers/vault/reset-local", json={})
    assert r_reset.status_code == 200
    ov_local = r_reset.json()
    assert ov_local["live_cloud_slot_count"] == 0
    assert ov_local["total_profiles"] == 2
    local_slot_map = {s["slot"]: s for s in ov_local["slots"]}
    assert local_slot_map["llm"]["provider"] == "mock_offline"
    assert local_slot_map["video"]["provider"] == "mock_offline"
    assert local_slot_map["tts"]["provider"] == "edge_tts"

    # 8. 删除档案 + 负面测试：删除不存在 ID 返回 404
    r_del = client.delete(f"/api/v1/providers/vault/{prof_kling['id']}")
    assert r_del.status_code == 200
    assert r_del.json()["remaining_count"] == 1

    r_del_404 = client.delete("/api/v1/providers/vault/key_not_exists_999")
    assert r_del_404.status_code == 404


def test_multi_vendor_video_adapter_instantiation() -> None:
    """确认火山 Seedance / 可灵 Kling / 聚合网关三类视频协议适配器可正常实例化并带齐配置。"""
    for provider, base_url, model in [
        ("seedance", "https://ark.cn-beijing.volces.com/api/v3", "seedance-2.5"),
        ("kling", "https://api.klingai.com/v1", "kling-4.5-preview"),
        ("aggregator_gateway", "https://agentai.token6688.com/v1", "veo-3-fast"),
    ]:
        adapter = HttpVideoRouterAdapter(
            provider_label=provider,
            model_name=model,
            base_url=base_url,
            api_key="test-key-1234",
        )
        assert adapter.provider_name == provider
        assert adapter.model_name == model
        assert adapter.is_mock is False
