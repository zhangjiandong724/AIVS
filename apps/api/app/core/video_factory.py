from __future__ import annotations

import asyncio
import hashlib
import json
import random
from pathlib import Path
from typing import Any, Callable, Literal

from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.budget import BudgetReservationRegistry, assert_within_budget_cap
from app.core.config import Settings
from app.core.database import DatabaseManager
from app.core.errors import AnimaticNotLockedError, ConflictError, NotFoundError
from app.core.media_probe import probe_media_file
from app.models.domain import MediaFile, PlanVersion, Project, Shot, ShotTake, utc_now_iso
from app.providers.billing import BillableProviderGateway

VideoTier = Literal["draft_720p", "standard_1080p", "hero_4k"]
ProgressCallback = Callable[[int, str, dict[str, Any] | None], None]
CancelCheckCallback = Callable[[], None]


# ============================================================================
# 1. 强 Schema 数据契约（Multi-Take 抽卡池 + 首尾帧锚定 + 废片率核算）
# ============================================================================
class ShotTakeRead(BaseModel):
    id: str
    shot_id: str
    take_no: int
    provider: str
    model_name: str
    tier: VideoTier
    seed: int | None = None
    raw_media_id: str | None = None
    raw_stream_url: str | None = None
    upscaled_media_id: str | None = None
    upscaled_stream_url: str | None = None
    consistency_score: float | None = None
    cost_cny: float
    is_selected: bool
    is_wasted: bool
    has_first_frame: bool = False
    has_last_frame: bool = False
    duration_ms: int | None = None
    width: int | None = None
    height: int | None = None
    created_at: str


class FactoryShotRead(BaseModel):
    shot_id: str
    order_index: int
    beat_label: str
    start_ms: int
    duration_ms: int
    shot_size: str
    camera_motion: str
    visual_desc: str
    narration_text: str
    keyframe_media_id: str | None = None
    keyframe_stream_url: str | None = None
    endframe_media_id: str | None = None
    endframe_stream_url: str | None = None
    selected_take_id: str | None = None
    model_prompts: dict[str, str] = Field(default_factory=dict)
    takes: list[ShotTakeRead] = Field(default_factory=list)


class WasteAnalyticsSummary(BaseModel):
    total_shots: int = 0
    selected_shots_count: int = 0
    total_takes: int = 0
    selected_takes_count: int = 0
    wasted_takes_count: int = 0
    pending_takes_count: int = 0
    total_video_cost_cny: float = 0.0
    selected_cost_cny: float = 0.0
    wasted_cost_cny: float = 0.0
    waste_rate_pct: float = 0.0


class VideoFactoryOverviewResponse(BaseModel):
    project_id: str
    animatic_locked: bool
    active_plan_version_id: str | None = None
    video_provider: str
    video_model: str
    video_is_mock: bool
    shots: list[FactoryShotRead] = Field(default_factory=list)
    waste_summary: WasteAnalyticsSummary


# ============================================================================
# 2. 工具函数：查询总览、首尾帧更新、盲选定稿与废片自动标记
# ============================================================================
def _pick_dialect_prompt(shot: Shot, provider_name: str, custom_prompt: str | None = None) -> str:
    if custom_prompt and custom_prompt.strip():
        return custom_prompt.strip()
    try:
        prompts = json.loads(shot.model_prompts_json or "{}")
    except Exception:
        prompts = {}
    p = provider_name.lower()
    if "kling" in p and prompts.get("kling"):
        return str(prompts["kling"])
    if "seedance" in p and prompts.get("seedance"):
        return str(prompts["seedance"])
    if "veo" in p and prompts.get("veo"):
        return str(prompts["veo"])
    return str(prompts.get("kling") or prompts.get("seedance") or prompts.get("flux") or shot.visual_desc)


def _compute_consistency_score(
    *,
    has_first_frame: bool,
    has_last_frame: bool,
    seed: int,
    take_no: int,
) -> float:
    """结合首尾帧锚定完整度与确定性评分基线输出 0.72–0.98 之间的一致性参考分。"""
    base = 0.78
    if has_first_frame:
        base += 0.09
    if has_last_frame:
        base += 0.06
    jitter = ((seed * 31 + take_no * 17) % 100) / 100.0 * 0.05
    return round(min(0.98, base + jitter), 3)


def build_video_factory_overview(
    db: Session,
    *,
    project: Project,
    video_provider: str,
    video_model: str,
    video_is_mock: bool,
) -> VideoFactoryOverviewResponse:
    pv_id = project.active_plan_version_id
    if not pv_id:
        latest_pv = (
            db.execute(
                select(PlanVersion)
                .where(PlanVersion.project_id == project.id)
                .order_by(PlanVersion.version_no.desc())
                .limit(1)
            )
            .scalars()
            .first()
        )
        pv_id = latest_pv.id if latest_pv else None

    if not pv_id:
        return VideoFactoryOverviewResponse(
            project_id=project.id,
            animatic_locked=bool(project.animatic_locked),
            active_plan_version_id=None,
            video_provider=video_provider,
            video_model=video_model,
            video_is_mock=video_is_mock,
            shots=[],
            waste_summary=WasteAnalyticsSummary(),
        )

    shots = (
        db.execute(select(Shot).where(Shot.plan_version_id == pv_id).order_by(Shot.order_index.asc()))
        .scalars()
        .all()
    )
    shot_ids = [s.id for s in shots]
    all_takes = (
        db.execute(
            select(ShotTake)
            .where(ShotTake.shot_id.in_(shot_ids))
            .order_by(ShotTake.shot_id.asc(), ShotTake.take_no.asc())
        )
        .scalars()
        .all()
        if shot_ids
        else []
    )

    media_ids: set[str] = set()
    for t in all_takes:
        if t.raw_media_id:
            media_ids.add(t.raw_media_id)
        if t.upscaled_media_id:
            media_ids.add(t.upscaled_media_id)
    media_map: dict[str, MediaFile] = {}
    if media_ids:
        for mf in db.execute(select(MediaFile).where(MediaFile.id.in_(media_ids))).scalars().all():
            media_map[mf.id] = mf

    takes_by_shot: dict[str, list[ShotTakeRead]] = {}
    total_cost = 0.0
    selected_cost = 0.0
    wasted_cost = 0.0
    selected_takes_count = 0
    wasted_takes_count = 0
    pending_takes_count = 0

    for t in all_takes:
        mf = media_map.get(t.raw_media_id or "")
        meta_obj: dict[str, Any] = {}
        if mf and mf.metadata_json:
            try:
                meta_obj = json.loads(mf.metadata_json)
            except Exception:
                meta_obj = {}

        is_sel = bool(t.is_selected)
        is_wst = bool(t.is_wasted)
        total_cost += float(t.cost_cny)
        if is_sel:
            selected_takes_count += 1
            selected_cost += float(t.cost_cny)
        elif is_wst:
            wasted_takes_count += 1
            wasted_cost += float(t.cost_cny)
        else:
            pending_takes_count += 1

        takes_by_shot.setdefault(t.shot_id, []).append(
            ShotTakeRead(
                id=t.id,
                shot_id=t.shot_id,
                take_no=t.take_no,
                provider=t.provider,
                model_name=t.model_name,
                tier=t.tier,  # type: ignore[arg-type]
                seed=t.seed,
                raw_media_id=t.raw_media_id,
                raw_stream_url=f"/api/v1/media/{t.raw_media_id}/stream" if t.raw_media_id else None,
                upscaled_media_id=t.upscaled_media_id,
                upscaled_stream_url=f"/api/v1/media/{t.upscaled_media_id}/stream" if t.upscaled_media_id else None,
                consistency_score=t.consistency_score,
                cost_cny=round(float(t.cost_cny), 4),
                is_selected=is_sel,
                is_wasted=is_wst,
                has_first_frame=bool(meta_obj.get("has_first_frame")),
                has_last_frame=bool(meta_obj.get("has_last_frame")),
                duration_ms=mf.duration_ms if mf else None,
                width=mf.width if mf else None,
                height=mf.height if mf else None,
                created_at=t.created_at,
            )
        )

    shot_reads: list[FactoryShotRead] = []
    selected_shots = 0
    for s in shots:
        if s.selected_take_id:
            selected_shots += 1
        try:
            prompts = json.loads(s.model_prompts_json or "{}")
        except Exception:
            prompts = {}
        shot_reads.append(
            FactoryShotRead(
                shot_id=s.id,
                order_index=s.order_index,
                beat_label=s.beat_label,
                start_ms=s.start_ms,
                duration_ms=s.duration_ms,
                shot_size=s.shot_size,
                camera_motion=s.camera_motion,
                visual_desc=s.visual_desc,
                narration_text=s.narration_text,
                keyframe_media_id=s.keyframe_media_id,
                keyframe_stream_url=f"/api/v1/media/{s.keyframe_media_id}/stream" if s.keyframe_media_id else None,
                endframe_media_id=s.endframe_media_id,
                endframe_stream_url=f"/api/v1/media/{s.endframe_media_id}/stream" if s.endframe_media_id else None,
                selected_take_id=s.selected_take_id,
                model_prompts={str(k): str(v) for k, v in prompts.items()} if isinstance(prompts, dict) else {},
                takes=takes_by_shot.get(s.id, []),
            )
        )

    waste_rate = round((wasted_cost / total_cost) * 100.0, 2) if total_cost > 0 else 0.0
    summary = WasteAnalyticsSummary(
        total_shots=len(shots),
        selected_shots_count=selected_shots,
        total_takes=len(all_takes),
        selected_takes_count=selected_takes_count,
        wasted_takes_count=wasted_takes_count,
        pending_takes_count=pending_takes_count,
        total_video_cost_cny=round(total_cost, 4),
        selected_cost_cny=round(selected_cost, 4),
        wasted_cost_cny=round(wasted_cost, 4),
        waste_rate_pct=waste_rate,
    )
    return VideoFactoryOverviewResponse(
        project_id=project.id,
        animatic_locked=bool(project.animatic_locked),
        active_plan_version_id=pv_id,
        video_provider=video_provider,
        video_model=video_model,
        video_is_mock=video_is_mock,
        shots=shot_reads,
        waste_summary=summary,
    )


def update_shot_anchor_frames(
    db: Session,
    *,
    project_id: str,
    shot_id: str,
    keyframe_media_id: str | None = None,
    endframe_media_id: str | None = None,
    clear_endframe: bool = False,
) -> Shot:
    shot = db.get(Shot, shot_id)
    if not shot:
        raise NotFoundError("原子镜头", shot_id)
    pv = db.get(PlanVersion, shot.plan_version_id)
    if not pv or pv.project_id != project_id:
        raise NotFoundError("原子镜头", shot_id)

    if keyframe_media_id is not None:
        mf = db.get(MediaFile, keyframe_media_id)
        if not mf or not mf.mime_type.startswith("image/"):
            raise ConflictError("首帧锚图必须是已入库的 image/* 媒体资产。")
        shot.keyframe_media_id = mf.id

    if clear_endframe:
        shot.endframe_media_id = None
    elif endframe_media_id is not None:
        mf_end = db.get(MediaFile, endframe_media_id)
        if not mf_end or not mf_end.mime_type.startswith("image/"):
            raise ConflictError("尾帧锚图必须是已入库的 image/* 媒体资产。")
        shot.endframe_media_id = mf_end.id

    db.add(shot)
    db.commit()
    db.refresh(shot)
    return shot


def select_shot_take(
    db: Session,
    *,
    project_id: str,
    shot_id: str,
    take_id: str,
) -> tuple[Shot, list[ShotTake]]:
    """
    星标定稿指定 Take，并严格执行 AIVS 2.0 废片复盘规则：
    将同镜头下所有未采纳的其余 Take 自动标记为 `is_selected=0, is_wasted=1`！
    """
    shot = db.get(Shot, shot_id)
    if not shot:
        raise NotFoundError("原子镜头", shot_id)
    pv = db.get(PlanVersion, shot.plan_version_id)
    if not pv or pv.project_id != project_id:
        raise NotFoundError("原子镜头", shot_id)

    takes = (
        db.execute(select(ShotTake).where(ShotTake.shot_id == shot.id).order_by(ShotTake.take_no.asc()))
        .scalars()
        .all()
    )
    target = next((t for t in takes if t.id == take_id), None)
    if not target:
        raise NotFoundError("镜头候选 Take", take_id)

    for t in takes:
        if t.id == take_id:
            t.is_selected = 1
            t.is_wasted = 0
        else:
            t.is_selected = 0
            t.is_wasted = 1
        db.add(t)

    shot.selected_take_id = take_id
    db.add(shot)
    db.commit()
    db.refresh(shot)
    for t in takes:
        db.refresh(t)
    return shot, takes


def mark_shot_take_wasted(
    db: Session,
    *,
    project_id: str,
    shot_id: str,
    take_id: str,
    wasted: bool = True,
) -> ShotTake:
    shot = db.get(Shot, shot_id)
    if not shot:
        raise NotFoundError("原子镜头", shot_id)
    pv = db.get(PlanVersion, shot.plan_version_id)
    if not pv or pv.project_id != project_id:
        raise NotFoundError("原子镜头", shot_id)
    take = db.get(ShotTake, take_id)
    if not take or take.shot_id != shot.id:
        raise NotFoundError("镜头候选 Take", take_id)

    take.is_wasted = 1 if wasted else 0
    if wasted and take.is_selected:
        take.is_selected = 0
        if shot.selected_take_id == take.id:
            shot.selected_take_id = None
            db.add(shot)
    db.add(take)
    db.commit()
    db.refresh(take)
    return take


# ============================================================================
# 3. 核心并发抽卡执行器（N = 1..4 并发 + 首尾帧锚定 + 实时计费落账）
# ============================================================================
def run_multi_take_generation_pipeline(
    *,
    job_id: str,
    project_id: str,
    shot_id: str,
    take_count: int,
    tier: VideoTier,
    custom_prompt: str | None,
    use_endframe: bool,
    db_manager: DatabaseManager,
    settings: Settings,
    provider_gateway: BillableProviderGateway,
    report_progress: ProgressCallback | None = None,
    check_cancelled: CancelCheckCallback | None = None,
) -> dict[str, Any]:
    def _emit(pct: int, msg: str, detail: dict[str, Any] | None = None) -> None:
        if check_cancelled:
            check_cancelled()
        if report_progress:
            report_progress(pct, msg, detail)

    n = max(1, min(4, int(take_count)))
    with db_manager.session_factory() as db:
        project = db.get(Project, project_id)
        if not project:
            raise NotFoundError("制片项目", project_id)
        if not project.animatic_locked:
            raise AnimaticNotLockedError(project.id, project.stage)

        shot = db.get(Shot, shot_id)
        if not shot:
            raise NotFoundError("原子镜头", shot_id)

        first_path: Path | None = None
        last_path: Path | None = None
        if shot.keyframe_media_id:
            kf = db.get(MediaFile, shot.keyframe_media_id)
            if kf and Path(kf.abs_path).is_file():
                first_path = Path(kf.abs_path)
        if use_endframe and shot.endframe_media_id:
            ef = db.get(MediaFile, shot.endframe_media_id)
            if ef and Path(ef.abs_path).is_file():
                last_path = Path(ef.abs_path)

        existing_max_no = (
            db.execute(select(func.coalesce(func.max(ShotTake.take_no), 0)).where(ShotTake.shot_id == shot.id))
            .scalar_one()
        )
        duration_s = max(1.5, min(10.0, shot.duration_ms / 1000.0))
        shot_order = shot.order_index
        shot_motion = (shot.camera_motion or "").strip()
        video_cfg = provider_gateway.registry.get_slot_config("video")
        compiled_prompt = _pick_dialect_prompt(shot, video_cfg.provider, custom_prompt)
        if shot_motion and "[camera_motion=" not in compiled_prompt:
            compiled_prompt = f"[camera_motion={shot_motion}] {compiled_prompt}"

    out_dir = (settings.resolved_storage_dir / "renders" / "takes" / project_id / shot_id).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)

    _emit(
        10,
        f"正在为镜 #{shot_order + 1} 并发发起 {n} 路视频抽卡（{tier} · 首帧={'已锚定' if first_path else '无'} · 尾帧={'已锚定' if last_path else '无'}）",
        {"take_count": n, "tier": tier},
    )

    async def _run_single_take(idx_offset: int) -> dict[str, Any]:
        take_no = int(existing_max_no) + idx_offset + 1
        seed = random.randint(10000, 999999)
        take_prompt = f"{compiled_prompt} [Take #{take_no} seed={seed}]"
        with db_manager.session_factory() as db:
            artifact, ledgers = await provider_gateway.invoke_video_generate(
                db,
                project_id=project_id,
                stage="SHOT_PRODUCTION",
                prompt=take_prompt,
                first_frame=first_path,
                last_frame=last_path,
                duration_s=duration_s,
                tier=tier,
                output_dir=out_dir,
                job_id=job_id,
            )
            cost_cny = round(sum(float(r.amount_cny) for r in ledgers), 4)
            provider_used = ledgers[0].provider if ledgers else video_cfg.provider
            model_used = ledgers[0].model_name if ledgers else video_cfg.model_name

            probe = probe_media_file(artifact.local_path, "video", settings)
            mf = MediaFile(
                sha256=artifact.sha256,
                original_name=f"shot{shot_order + 1:02d}_take{take_no:02d}_{tier}.mp4",
                storage_mode="generated",
                abs_path=str(artifact.local_path.resolve()),
                mime_type="video/mp4",
                size_bytes=artifact.size_bytes,
                duration_ms=probe.duration_ms or artifact.duration_ms or int(round(duration_s * 1000)),
                width=probe.width or artifact.width,
                height=probe.height or artifact.height,
                fps=probe.fps or artifact.fps or 24.0,
                license_status="owned",
                license_holder=f"AIVS 2.0 视频工厂 ({provider_used}/{model_used})",
                metadata_json=json.dumps(
                    {
                        **probe.metadata,
                        "shot_id": shot_id,
                        "take_no": take_no,
                        "tier": tier,
                        "seed": seed,
                        "has_first_frame": bool(first_path),
                        "has_last_frame": bool(last_path),
                    },
                    ensure_ascii=False,
                ),
                created_at=utc_now_iso(),
            )
            db.add(mf)
            db.flush()

            score = _compute_consistency_score(
                has_first_frame=bool(first_path),
                has_last_frame=bool(last_path),
                seed=seed,
                take_no=take_no,
            )
            row = ShotTake(
                shot_id=shot_id,
                take_no=take_no,
                provider=provider_used,
                model_name=model_used,
                tier=tier,
                seed=seed,
                raw_media_id=mf.id,
                consistency_score=score,
                cost_cny=cost_cny,
                is_selected=0,
                is_wasted=0,
                created_at=utc_now_iso(),
            )
            db.add(row)
            db.commit()
            db.refresh(row)
            return {
                "take_id": row.id,
                "take_no": row.take_no,
                "media_id": mf.id,
                "stream_url": f"/api/v1/media/{mf.id}/stream",
                "cost_cny": cost_cny,
                "consistency_score": score,
                "provider": provider_used,
                "model_name": model_used,
                "ledger_ids": [r.id for r in ledgers],
            }

    async def _run_batch() -> list[dict[str, Any]]:
        tasks = [asyncio.create_task(_run_single_take(i)) for i in range(n)]
        results: list[dict[str, Any]] = []
        completed = 0
        for coro in asyncio.as_completed(tasks):
            item = await coro
            results.append(item)
            completed += 1
            pct = 15 + int((completed / n) * 80)
            _emit(pct, f"已完成第 {completed}/{n} 路抽卡 Take（一致性评分 {item['consistency_score']:.2f}）")
        results.sort(key=lambda x: x["take_no"])
        return results

    created_takes = asyncio.run(_run_batch())
    total_batch_cost = round(sum(t["cost_cny"] for t in created_takes), 4)
    _emit(99, f"镜 #{shot_order + 1} 共 {len(created_takes)} 路 Multi-Take 抽卡完成，实耗 ¥{total_batch_cost:.2f}")
    return {
        "project_id": project_id,
        "shot_id": shot_id,
        "tier": tier,
        "take_count": len(created_takes),
        "total_cost_cny": total_batch_cost,
        "has_first_frame": bool(first_path),
        "has_last_frame": bool(last_path),
        "takes": created_takes,
    }
