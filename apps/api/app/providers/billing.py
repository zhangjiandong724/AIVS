from __future__ import annotations

import functools
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any, Literal, TypeVar

from sqlalchemy.orm import Session

from app.core.budget import (
    BudgetReservationRegistry,
    get_reservation_registry,
    round_cny,
)
from app.core.errors import AnimaticNotLockedError, NotFoundError
from app.models.domain import CostLedger, Project, utc_now_iso
from app.providers.base import (
    GeneratedMediaArtifact,
    ModelTier,
    TModel,
    UsageCost,
    VideoStructureDNA,
    VoiceProfile,
)
from app.providers.registry import ProviderRegistry
from app.schemas.domain import AdapterType

R = TypeVar("R")


def _record_usage_entries(
    db: Session,
    *,
    project_id: str,
    stage: str,
    usages: list[UsageCost],
    job_id: str | None = None,
) -> list[CostLedger]:
    """原子事务写入所有计量账单（含重试损耗 is_retry=True）。"""
    if not usages:
        return []
    now = utc_now_iso()
    rows: list[CostLedger] = []
    for u in usages:
        entry = CostLedger(
            project_id=project_id,
            job_id=job_id,
            stage=stage,
            adapter_type=u.adapter_type,
            provider=u.provider,
            model_name=u.model_name,
            usage_units=round(float(u.usage_units), 4),
            unit_name=u.unit_name,
            amount_cny=round_cny(u.amount_cny),
            is_retry=1 if u.is_retry else 0,
            created_at=now,
        )
        db.add(entry)
        rows.append(entry)
    db.commit()
    for row in rows:
        db.refresh(row)
    return rows


def billable_call(
    *,
    adapter_type: AdapterType,
    stage: str,
    require_animatic_locked: bool = False,
) -> Callable[[Callable[..., Awaitable[tuple[R, UsageCost | list[UsageCost]]]]], Callable[..., Awaitable[tuple[R, list[CostLedger]]]]]:
    """工业级强制计费装饰器（严格对齐《技术架构规范》第七章）：

    被装饰的异步函数必须接受关键字参数 `db: Session`, `project_id: str`, `estimated_cost_cny: float`,
    可选 `job_id: str | None = None`, `reservation_registry: BudgetReservationRegistry | None = None`,
    并返回 `(result, UsageCost | list[UsageCost])`。

    执行闭环：
    1. 校验 Project 存在；若 require_animatic_locked=True 且未锁预演，立即抛 409 ANIMATIC_NOT_LOCKED；
    2. 在并发互斥锁内预占 estimated_cost_cny（超限立即抛 402 BUDGET_CIRCUIT_BREAKER，零发包）；
    3. 调用业务函数；无论成功还是中途耗尽重试抛出异常，都将真实产生的 UsageCost 原子写入 cost_ledger；
    4. 在 finally 中无条件释放并发预占额度。
    """

    def decorator(
        fn: Callable[..., Awaitable[tuple[R, UsageCost | list[UsageCost]]]],
    ) -> Callable[..., Awaitable[tuple[R, list[CostLedger]]]]:
        @functools.wraps(fn)
        async def wrapper(
            *args: Any,
            db: Session,
            project_id: str,
            estimated_cost_cny: float,
            job_id: str | None = None,
            reservation_registry: BudgetReservationRegistry | None = None,
            stage_override: str | None = None,
            **kwargs: Any,
        ) -> tuple[R, list[CostLedger]]:
            project = db.get(Project, project_id)
            if not project:
                raise NotFoundError("制片项目", project_id)

            if (require_animatic_locked or adapter_type == "video") and not project.animatic_locked:
                raise AnimaticNotLockedError(project.id, project.stage)

            reg = reservation_registry or get_reservation_registry()
            effective_stage = stage_override or stage
            reservation = reg.reserve_atomic(
                db,
                project,
                estimated_cost_cny,
                label=f"{adapter_type}:{effective_stage}",
            )

            try:
                result, usage_or_list = await fn(*args, **kwargs)
                usage_list = usage_or_list if isinstance(usage_or_list, list) else [usage_or_list]
                ledger_rows = _record_usage_entries(
                    db,
                    project_id=project.id,
                    stage=effective_stage,
                    usages=usage_list,
                    job_id=job_id,
                )
                return result, ledger_rows
            except Exception as exc:
                incurred = getattr(exc, "incurred_usages", None)
                if isinstance(incurred, list) and incurred:
                    _record_usage_entries(
                        db,
                        project_id=project.id,
                        stage=effective_stage,
                        usages=incurred,
                        job_id=job_id,
                    )
                raise
            finally:
                reg.release(reservation.reservation_id)

        return wrapper

    return decorator


class BillableProviderGateway:
    """统一受守卫保护的六大 ProviderAdapter 调度入口（所有 Phase 2–5 业务服务唯一合法调用通道）。"""

    def __init__(
        self,
        registry: ProviderRegistry,
        *,
        reservation_registry: BudgetReservationRegistry | None = None,
    ) -> None:
        self.registry = registry
        self.reservations = reservation_registry or get_reservation_registry()

    async def invoke_llm_structured(
        self,
        db: Session,
        *,
        project_id: str,
        stage: str,
        prompt: str,
        response_schema: type[TModel],
        system_prompt: str | None = None,
        model_tier: ModelTier = "balanced",
        temperature: float = 0.35,
        max_schema_retries: int = 2,
        job_id: str | None = None,
    ) -> tuple[TModel, list[CostLedger]]:
        adapter = self.registry.get_llm()
        est = adapter.estimate_cost_cny(prompt)

        @billable_call(adapter_type="llm", stage=stage)
        async def _run() -> tuple[TModel, list[UsageCost]]:
            return await adapter.generate_structured(
                prompt,
                response_schema,
                system_prompt=system_prompt,
                model_tier=model_tier,
                temperature=temperature,
                max_schema_retries=max_schema_retries,
            )

        return await _run(
            db=db,
            project_id=project_id,
            estimated_cost_cny=est,
            job_id=job_id,
            reservation_registry=self.reservations,
        )

    async def invoke_vision_analyze(
        self,
        db: Session,
        *,
        project_id: str,
        stage: str,
        video_path: Path,
        prompt: str,
        duration_hint_ms: int = 30_000,
        model_tier: ModelTier = "balanced",
        job_id: str | None = None,
    ) -> tuple[VideoStructureDNA, list[CostLedger]]:
        adapter = self.registry.get_vision()
        est = adapter.estimate_cost_cny(duration_hint_ms)

        @billable_call(adapter_type="vision", stage=stage)
        async def _run() -> tuple[VideoStructureDNA, UsageCost]:
            return await adapter.analyze_video(video_path, prompt, model_tier=model_tier)

        return await _run(
            db=db,
            project_id=project_id,
            estimated_cost_cny=est,
            job_id=job_id,
            reservation_registry=self.reservations,
        )

    async def invoke_image_generate(
        self,
        db: Session,
        *,
        project_id: str,
        stage: str,
        prompt: str,
        anchor_images: list[Path] | None = None,
        control_opts: dict[str, Any] | None = None,
        width: int = 1280,
        height: int = 720,
        output_dir: Path | None = None,
        job_id: str | None = None,
    ) -> tuple[GeneratedMediaArtifact, list[CostLedger]]:
        adapter = self.registry.get_image()
        est = adapter.estimate_cost_cny(1)

        @billable_call(adapter_type="image", stage=stage)
        async def _run() -> tuple[GeneratedMediaArtifact, UsageCost]:
            return await adapter.generate_frame(
                prompt,
                anchor_images=anchor_images,
                control_opts=control_opts,
                width=width,
                height=height,
                output_dir=output_dir,
            )

        return await _run(
            db=db,
            project_id=project_id,
            estimated_cost_cny=est,
            job_id=job_id,
            reservation_registry=self.reservations,
        )

    async def invoke_video_generate(
        self,
        db: Session,
        *,
        project_id: str,
        stage: str,
        prompt: str,
        first_frame: Path | None = None,
        last_frame: Path | None = None,
        duration_s: float = 3.0,
        tier: Literal["draft_720p", "standard_1080p", "hero_4k"] = "draft_720p",
        output_dir: Path | None = None,
        job_id: str | None = None,
    ) -> tuple[GeneratedMediaArtifact, list[CostLedger]]:
        adapter = self.registry.get_video()
        est = adapter.estimate_cost_cny(duration_s=duration_s, tier=tier)

        @billable_call(adapter_type="video", stage=stage, require_animatic_locked=True)
        async def _run() -> tuple[GeneratedMediaArtifact, UsageCost]:
            return await adapter.submit_and_poll(
                prompt,
                first_frame=first_frame,
                last_frame=last_frame,
                duration_s=duration_s,
                tier=tier,
                output_dir=output_dir,
            )

        return await _run(
            db=db,
            project_id=project_id,
            estimated_cost_cny=est,
            job_id=job_id,
            reservation_registry=self.reservations,
        )

    async def invoke_tts_synthesize(
        self,
        db: Session,
        *,
        project_id: str,
        stage: str,
        text: str,
        voice_profile: VoiceProfile | dict[str, Any] | None = None,
        output_dir: Path | None = None,
        job_id: str | None = None,
    ) -> tuple[GeneratedMediaArtifact, list[CostLedger]]:
        adapter = self.registry.get_tts()
        est = adapter.estimate_cost_cny(text)

        @billable_call(adapter_type="tts", stage=stage)
        async def _run() -> tuple[GeneratedMediaArtifact, UsageCost]:
            return await adapter.synthesize(text, voice_profile=voice_profile, output_dir=output_dir)

        return await _run(
            db=db,
            project_id=project_id,
            estimated_cost_cny=est,
            job_id=job_id,
            reservation_registry=self.reservations,
        )

    async def invoke_music_sfx_generate(
        self,
        db: Session,
        *,
        project_id: str,
        stage: str,
        prompt: str,
        duration_s: float = 4.0,
        kind: Literal["sfx", "bgm"] = "sfx",
        output_dir: Path | None = None,
        job_id: str | None = None,
    ) -> tuple[GeneratedMediaArtifact, list[CostLedger]]:
        adapter = self.registry.get_music_sfx()
        est = adapter.estimate_cost_cny(duration_s=duration_s, kind=kind)

        @billable_call(adapter_type=kind, stage=stage)
        async def _run() -> tuple[GeneratedMediaArtifact, UsageCost]:
            return await adapter.generate_audio(prompt, duration_s=duration_s, kind=kind, output_dir=output_dir)

        return await _run(
            db=db,
            project_id=project_id,
            estimated_cost_cny=est,
            job_id=job_id,
            reservation_registry=self.reservations,
        )
