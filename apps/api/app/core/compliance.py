from __future__ import annotations

import json
from dataclasses import dataclass

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.models.domain import BibleAsset, MediaFile, PlanVersion, Project, Shot, ShotTake, utc_now_iso


@dataclass(frozen=True)
class BlockedMediaItem:
    media_id: str
    original_name: str
    license_status: str
    license_expires_at: str | None
    reason: str


@dataclass(frozen=True)
class ComplianceGateStatus:
    project_id: str
    watermark_enforced: bool
    master_export_allowed: bool
    total_referenced_media: int
    blocked_items: list[BlockedMediaItem]


def _collect_project_media_ids(db: Session, project: Project) -> set[str]:
    """收集项目及其所属系列圣经、音轨、关键帧与候选镜头引用的全部媒体 ID。"""
    media_ids: set[str] = set()

    # 1. 项目及系列圣经锚定图
    bible_cond = BibleAsset.project_id == project.id
    if project.series_id:
        bible_cond = or_(BibleAsset.project_id == project.id, BibleAsset.series_id == project.series_id)

    for raw_ids in db.execute(select(BibleAsset.anchor_media_ids_json).where(bible_cond)).scalars().all():
        try:
            parsed = json.loads(raw_ids or "[]")
            if isinstance(parsed, list):
                media_ids.update(str(x) for x in parsed if x)
        except json.JSONDecodeError:
            continue

    # 2. 版本主音轨
    plan_rows = db.execute(
        select(PlanVersion.id, PlanVersion.audio_master_media_id).where(PlanVersion.project_id == project.id)
    ).all()
    plan_ids = [r[0] for r in plan_rows]
    for _, audio_id in plan_rows:
        if audio_id:
            media_ids.add(audio_id)

    # 3. 分镜关键帧 / 尾帧 & 候选 Take 媒体
    if plan_ids:
        shot_rows = db.execute(
            select(Shot.id, Shot.keyframe_media_id, Shot.endframe_media_id).where(
                Shot.plan_version_id.in_(plan_ids)
            )
        ).all()
        shot_ids = [r[0] for r in shot_rows]
        for _, kf_id, ef_id in shot_rows:
            if kf_id:
                media_ids.add(kf_id)
            if ef_id:
                media_ids.add(ef_id)

        if shot_ids:
            take_rows = db.execute(
                select(ShotTake.raw_media_id, ShotTake.upscaled_media_id).where(ShotTake.shot_id.in_(shot_ids))
            ).all()
            for raw_id, up_id in take_rows:
                if raw_id:
                    media_ids.add(raw_id)
                if up_id:
                    media_ids.add(up_id)

    return media_ids


def evaluate_compliance_gate(db: Session, project: Project) -> ComplianceGateStatus:
    """
    物理级版权水印门禁判定：
    - 任意关联素材 license_status == 'unverified' -> 强制 watermark_enforced = True；
    - 任意关联素材 license_expires_at 已早于当前 UTC 时间 -> 强制 watermark_enforced = True；
    - 禁止导出无水印商用母版。
    """
    media_ids = _collect_project_media_ids(db, project)
    if not media_ids:
        return ComplianceGateStatus(
            project_id=project.id,
            watermark_enforced=False,
            master_export_allowed=True,
            total_referenced_media=0,
            blocked_items=[],
        )

    files = db.execute(select(MediaFile).where(MediaFile.id.in_(media_ids))).scalars().all()
    now_iso = utc_now_iso()
    blocked: list[BlockedMediaItem] = []

    for mf in files:
        if mf.license_status == "unverified":
            blocked.append(
                BlockedMediaItem(
                    media_id=mf.id,
                    original_name=mf.original_name,
                    license_status=mf.license_status,
                    license_expires_at=mf.license_expires_at,
                    reason="素材版权授权状态尚未核验（unverified），禁止商发无水印母版。",
                )
            )
        elif mf.license_expires_at and mf.license_expires_at < now_iso:
            blocked.append(
                BlockedMediaItem(
                    media_id=mf.id,
                    original_name=mf.original_name,
                    license_status=mf.license_status,
                    license_expires_at=mf.license_expires_at,
                    reason=f"素材商用授权已于 {mf.license_expires_at} 过期，禁止商发无水印母版。",
                )
            )

    enforced = len(blocked) > 0
    return ComplianceGateStatus(
        project_id=project.id,
        watermark_enforced=enforced,
        master_export_allowed=not enforced,
        total_referenced_media=len(files),
        blocked_items=blocked,
    )
