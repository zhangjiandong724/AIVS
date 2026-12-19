from __future__ import annotations

import asyncio
import json
from decimal import Decimal
from pathlib import Path

from fastapi.testclient import TestClient
from pydantic import BaseModel, Field

from app.core.budget import BudgetReservationRegistry, get_budget_snapshot
from app.core.config import Settings
from app.core.errors import AnimaticNotLockedError, BudgetExceededError, StructuredOutputValidationError
from app.models.domain import CostLedger, Project
from app.providers.billing import BillableProviderGateway
from app.providers.mock_adapters import MockLLMAdapter
from app.providers.registry import ProviderRegistry


class CommercialHookSchema(BaseModel):
    headline: str = Field(..., min_length=2, max_length=120)
    hook_3s: str = Field(..., min_length=4, max_length=200)
    visual_cue: str = Field(..., min_length=4, max_length=200)
    compliance_safe: bool = True


def _make_project(client: TestClient, *, budget_cap_cny: float = 50.0) -> dict:
    resp = client.post(
        "/api/v1/projects",
        json={
            "title": "Step 2.1 供应商与计费测试项目",
            "blueprint_type": "product_ad",
            "intake_source": "brief",
            "target_platform": "douyin",
            "aspect_ratio": "9:16",
            "target_duration_ms": 30000,
            "goal": "brand_awareness",
            "brief_text": "极光旗舰咖啡机 3 秒黄金钩子测试",
            "budget_cap_cny": budget_cap_cny,
            "max_free_revisions": 2,
        },
    )
    assert resp.status_code == 201, resp.text
    return resp.json()


def test_all_six_adapters_billable_and_real_artifacts(client: TestClient, tmp_path: Path) -> None:
    project_data = _make_project(client, budget_cap_cny=100.0)
    pid = project_data["id"]

    db_manager = client.app.state.db_manager
    gateway: BillableProviderGateway = client.app.state.provider_gateway
    reservations: BudgetReservationRegistry = client.app.state.reservation_registry

    async def _run_all() -> None:
        with db_manager.session_factory() as db:
            # 1. LLM 强 Schema 输出 + 计费落账
            parsed, llm_rows = await gateway.invoke_llm_structured(
                db,
                project_id=pid,
                stage="SCRIPT_APPROVED",
                prompt="生成极光咖啡机广告开场",
                response_schema=CommercialHookSchema,
            )
            assert isinstance(parsed, CommercialHookSchema)
            assert len(llm_rows) == 1
            assert llm_rows[0].adapter_type == "llm"
            assert llm_rows[0].amount_cny > 0

            # 2. Image 生成真实 PNG 文件 + 计费落账
            img_art, img_rows = await gateway.invoke_image_generate(
                db,
                project_id=pid,
                stage="ANIMATIC_REVIEW",
                prompt="黑金影棚咖啡机特写",
                width=640,
                height=360,
                output_dir=tmp_path / "out_img",
            )
            assert img_art.local_path.exists()
            assert img_art.size_bytes > 0
            assert len(img_art.sha256) == 64
            assert img_rows[0].adapter_type == "image"

            # 3. TTS 生成真实 24kHz WAV 文件 + 计费落账
            tts_art, tts_rows = await gateway.invoke_tts_synthesize(
                db,
                project_id=pid,
                stage="AUDIO_LOCKED",
                text="三秒萃取，每一滴都是黄金油脂香气。",
                output_dir=tmp_path / "out_tts",
            )
            assert tts_art.local_path.exists()
            assert (tts_art.duration_ms or 0) >= 1500
            assert tts_rows[0].adapter_type == "tts"

            # 4. MusicSFX 分别验证 sfx 与 bgm 两个 adapter_type
            sfx_art, sfx_rows = await gateway.invoke_music_sfx_generate(
                db,
                project_id=pid,
                stage="POST_COMPOSE",
                prompt="金属磨豆声",
                duration_s=2.0,
                kind="sfx",
                output_dir=tmp_path / "out_sfx",
            )
            bgm_art, bgm_rows = await gateway.invoke_music_sfx_generate(
                db,
                project_id=pid,
                stage="POST_COMPOSE",
                prompt="极简商业电音",
                duration_s=5.0,
                kind="bgm",
                output_dir=tmp_path / "out_bgm",
            )
            assert sfx_art.local_path.exists() and bgm_art.local_path.exists()
            assert sfx_rows[0].adapter_type == "sfx"
            assert bgm_rows[0].adapter_type == "bgm"

            # 5. 红队：未锁定 Animatic 时调用 VideoAdapter 必须物理拦截 409 且 0 费用落账
            try:
                await gateway.invoke_video_generate(
                    db,
                    project_id=pid,
                    stage="SHOT_PRODUCTION",
                    prompt="高光旋转产品镜头",
                    duration_s=3.0,
                    output_dir=tmp_path / "out_vid",
                )
                raise AssertionError("未锁定 Animatic 却放行了视频生成")
            except AnimaticNotLockedError as exc:
                assert exc.status_code == 409
                assert exc.code == "ANIMATIC_NOT_LOCKED"

            # 锁定 Animatic 后再次调用 VideoAdapter 必须放行并输出真实 MP4
            proj = db.get(Project, pid)
            assert proj is not None
            proj.animatic_locked = 1
            db.add(proj)
            db.commit()

            vid_art, vid_rows = await gateway.invoke_video_generate(
                db,
                project_id=pid,
                stage="SHOT_PRODUCTION",
                prompt="高光旋转产品镜头",
                duration_s=2.0,
                tier="draft_720p",
                output_dir=tmp_path / "out_vid",
            )
            assert vid_art.local_path.exists()
            assert vid_art.size_bytes > 0
            assert vid_rows[0].adapter_type == "video"

            # 6. Vision 直接用刚才生成的真实 MP4 进行 FFprobe 拆解
            dna, vis_rows = await gateway.invoke_vision_analyze(
                db,
                project_id=pid,
                stage="INTAKE",
                video_path=vid_art.local_path,
                prompt="拆解镜头节奏与前3秒钩子",
            )
            assert dna.duration_ms > 0
            assert len(dna.scene_beats) >= 2
            assert vis_rows[0].adapter_type == "vision"

            # 精确核对总账本（7 笔全部精准落账且 0 在途泄露）
            assert reservations.get_total_reserved_cny() == 0.0
            all_rows = db.query(CostLedger).filter(CostLedger.project_id == pid).all()
            assert len(all_rows) == 7
            expected_sum = sum((Decimal(str(r.amount_cny)) for r in all_rows), Decimal("0.00"))
            snap = get_budget_snapshot(db, proj, reservation_registry=reservations)
            assert Decimal(str(snap.spent_cny)) == expected_sum

    asyncio.run(_run_all())


def test_redteam_concurrent_budget_reservation_blocks_overspend(client: TestClient) -> None:
    """红队爆破：3 路并发 LLM 同时抢占紧预算（红线 ¥0.03，单次估算 ¥0.02），只能放行 1 路，另外 2 路必须 402 熔断！"""
    project_data = _make_project(client, budget_cap_cny=0.03)
    pid = project_data["id"]

    db_manager = client.app.state.db_manager
    registry: ProviderRegistry = client.app.state.provider_registry
    gateway: BillableProviderGateway = client.app.state.provider_gateway
    reservations: BudgetReservationRegistry = client.app.state.reservation_registry

    # 注入 180ms 延迟的 MockLLMAdapter，制造真实并发在途窗口
    registry.override_adapter("llm", MockLLMAdapter(model_name="mock-llm-v2", simulated_delay_sec=0.18))

    observed_midflight_reserved: list[float] = []

    async def _call_once(idx: int) -> str:
        with db_manager.session_factory() as db:
            res, _rows = await gateway.invoke_llm_structured(
                db,
                project_id=pid,
                stage="SCRIPT_APPROVED",
                prompt=f"并发预算竞态压测请求 #{idx}",
                response_schema=CommercialHookSchema,
            )
            return res.headline

    async def _observe_midflight() -> None:
        await asyncio.sleep(0.05)
        observed_midflight_reserved.append(reservations.get_reserved_cny(pid))

    async def _run_race() -> list[object]:
        results = await asyncio.gather(
            _call_once(1),
            _call_once(2),
            _call_once(3),
            _observe_midflight(),
            return_exceptions=True,
        )
        return list(results[:3])

    outcomes = asyncio.run(_run_race())
    successes = [o for o in outcomes if isinstance(o, str)]
    blocked = [o for o in outcomes if isinstance(o, BudgetExceededError)]

    assert len(successes) == 1, f"应仅放行 1 路，实测：{outcomes}"
    assert len(blocked) == 2, f"其余 2 路必须触发并发预占熔断，实测：{outcomes}"
    assert any(r > 0 for r in observed_midflight_reserved), "在途期间必须观测到非零并发预占金额"
    assert all(err.status_code == 402 and err.code == "BUDGET_CIRCUIT_BREAKER" for err in blocked)
    assert any(err.detail.get("reserved_cny", 0) > 0 for err in blocked)
    assert reservations.get_reserved_cny(pid) == 0.0

    budget_resp = client.get(f"/api/v1/projects/{pid}/budget")
    assert budget_resp.status_code == 200
    bdata = budget_resp.json()
    assert bdata["reserved_cny"] == 0.0
    assert bdata["spent_cny"] <= bdata["budget_cap_cny"]


def test_redteam_schema_drift_auto_repair_and_retry_billing(client: TestClient) -> None:
    """红队爆破：验证 JSON 格式漂移自愈重试 + 重试损耗 is_retry=True 精确记账（成功与彻底失败双场景）。"""
    pid = _make_project(client, budget_cap_cny=50.0)["id"]
    db_manager = client.app.state.db_manager
    registry: ProviderRegistry = client.app.state.provider_registry
    gateway: BillableProviderGateway = client.app.state.provider_gateway
    reservations: BudgetReservationRegistry = client.app.state.reservation_registry

    good_json = json.dumps(
        {
            "headline": "极光旗舰咖啡机",
            "hook_3s": "三秒高光萃取绵密油脂",
            "visual_cue": "暗黑微距暖金逆光",
            "compliance_safe": True,
        },
        ensure_ascii=False,
    )
    registry.override_adapter(
        "llm",
        MockLLMAdapter(
            scripted_raw_responses=[
                "抱歉，这是一段完全不符合 JSON 的自然语言废话",
                f"```json\n{good_json}\n```",
            ]
        ),
    )

    async def _case_a() -> None:
        with db_manager.session_factory() as db:
            parsed, rows = await gateway.invoke_llm_structured(
                db,
                project_id=pid,
                stage="SCRIPT_APPROVED",
                prompt="测试漂移自愈",
                response_schema=CommercialHookSchema,
                max_schema_retries=2,
            )
            assert parsed.headline == "极光旗舰咖啡机"
            assert len(rows) == 2
            assert rows[0].is_retry == 0
            assert rows[1].is_retry == 1

    asyncio.run(_case_a())
    b1 = client.get(f"/api/v1/projects/{pid}/budget").json()
    assert b1["retry_cost_cny"] > 0
    assert b1["ledger_count"] == 2

    registry.override_adapter(
        "llm",
        MockLLMAdapter(scripted_raw_responses=["坏1", '{"headline": "缺必填字段"}', "坏3"]),
    )

    async def _case_b() -> None:
        with db_manager.session_factory() as db:
            try:
                await gateway.invoke_llm_structured(
                    db,
                    project_id=pid,
                    stage="SCRIPT_APPROVED",
                    prompt="测试重试耗尽",
                    response_schema=CommercialHookSchema,
                    max_schema_retries=2,
                )
                raise AssertionError("应抛出 StructuredOutputValidationError")
            except StructuredOutputValidationError as exc:
                assert exc.status_code == 502
                assert exc.code == "STRUCTURED_OUTPUT_INVALID"

    asyncio.run(_case_b())
    assert reservations.get_reserved_cny(pid) == 0.0
    b2 = client.get(f"/api/v1/projects/{pid}/budget").json()
    assert b2["ledger_count"] == 5


def test_provider_hot_swap_secret_masking_and_sandbox_endpoints(
    client: TestClient,
    test_settings: Settings,
) -> None:
    """API 端到端集成：热切换配置持久化、密钥强制脱敏、缺 Key 拦截、沙盒自动计费与预算/Animatic 门禁。"""
    ov = client.get("/api/v1/providers")
    assert ov.status_code == 200
    data = ov.json()
    assert len(data["slots"]) == 6
    assert data["total_reserved_cny"] == 0.0

    for slot in ("llm", "vision", "image", "video", "tts", "music_sfx"):
        pr = client.post(f"/api/v1/providers/{slot}/ping")
        assert pr.status_code == 200
        assert pr.json()["ok"] is True

    patch_r = client.patch(
        "/api/v1/providers/llm",
        json={
            "provider": "deepseek",
            "model_name": "deepseek-chat",
            "base_url": "https://api.deepseek.com/v1",
            "api_key": "sk-super-secret-99887766",
        },
    )
    assert patch_r.status_code == 200
    slot_data = patch_r.json()
    assert slot_data["has_api_key"] is True
    assert slot_data["api_key_masked"] == "sk-••••7766"
    assert "99887766" not in json.dumps(slot_data)

    reloaded = ProviderRegistry(test_settings)
    reloaded_llm = reloaded.describe_slot("llm")
    assert reloaded_llm["provider"] == "deepseek"
    assert reloaded_llm["api_key_masked"] == "sk-••••7766"

    client.patch("/api/v1/providers/llm", json={"clear_api_key": True})
    bad_ping = client.post("/api/v1/providers/llm/ping")
    assert bad_ping.status_code == 400
    assert bad_ping.json()["error"]["code"] == "PROVIDER_CONFIG_ERROR"

    back = client.patch("/api/v1/providers/llm", json={"provider": "mock_offline", "model_name": "mock-llm-v2"})
    assert back.status_code == 200
    assert client.post("/api/v1/providers/llm/ping").json()["ok"] is True

    pid = _make_project(client, budget_cap_cny=10.0)["id"]
    probe_llm = client.post(
        "/api/v1/providers/sandbox/billable-probe",
        json={"project_id": pid, "slot": "llm"},
    )
    assert probe_llm.status_code == 200, probe_llm.text
    assert len(probe_llm.json()["ledger_entries"]) == 1
    assert probe_llm.json()["budget"]["spent_cny"] > 0

    probe_vid = client.post(
        "/api/v1/providers/sandbox/billable-probe",
        json={"project_id": pid, "slot": "video"},
    )
    assert probe_vid.status_code == 409
    assert probe_vid.json()["error"]["code"] == "ANIMATIC_NOT_LOCKED"

    tight_pid = _make_project(client, budget_cap_cny=0.01)["id"]
    probe_over = client.post(
        "/api/v1/providers/sandbox/billable-probe",
        json={"project_id": tight_pid, "slot": "image"},
    )
    assert probe_over.status_code == 402
    assert probe_over.json()["error"]["code"] == "BUDGET_CIRCUIT_BREAKER"
