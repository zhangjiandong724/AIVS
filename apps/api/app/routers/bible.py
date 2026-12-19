from __future__ import annotations

import json

from fastapi import APIRouter, Depends, Response, status
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.core.errors import NotFoundError
from app.deps import get_db
from app.models.domain import BibleAsset, MediaFile, Project, Series, utc_now_iso
from app.schemas.domain import BibleAssetCreate, BibleAssetRead, BibleAssetType, BibleAssetUpdate

router = APIRouter(prefix="/api/v1", tags=["bible-assets"])


def _validate_anchor_media_ids(db: Session, media_ids: list[str]) -> None:
    if not media_ids:
        return
    found = set(
        db.execute(select(MediaFile.id).where(MediaFile.id.in_(media_ids))).scalars().all()
    )
    missing = [mid for mid in media_ids if mid not in found]
    if missing:
        raise NotFoundError("锚定媒体素材", ", ".join(missing))


@router.post(
    "/projects/{project_id}/bible-assets",
    response_model=BibleAssetRead,
    status_code=status.HTTP_201_CREATED,
    summary="为项目创建视觉/品牌/产品/声音圣经资产",
)
def create_project_bible_asset(
    project_id: str,
    payload: BibleAssetCreate,
    db: Session = Depends(get_db),
) -> BibleAssetRead:
    project = db.get(Project, project_id)
    if not project:
        raise NotFoundError("制片项目", project_id)
    _validate_anchor_media_ids(db, payload.anchor_media_ids)

    now = utc_now_iso()
    asset = BibleAsset(
        project_id=project.id,
        series_id=None,
        asset_type=payload.asset_type,
        name=payload.name,
        canonical_prompt=payload.canonical_prompt,
        anchor_media_ids_json=json.dumps(payload.anchor_media_ids, ensure_ascii=False),
        voice_profile_json=json.dumps(payload.voice_profile, ensure_ascii=False),
        ocr_required_texts_json=json.dumps(payload.ocr_required_texts, ensure_ascii=False),
        locked=1 if payload.locked else 0,
        created_at=now,
        updated_at=now,
    )
    db.add(asset)
    db.commit()
    db.refresh(asset)
    return BibleAssetRead.from_orm_obj(asset)


@router.get(
    "/projects/{project_id}/bible-assets",
    response_model=list[BibleAssetRead],
    summary="列出项目圣经资产（默认含所继承的系列级品牌/产品圣经）",
)
def list_project_bible_assets(
    project_id: str,
    asset_type: BibleAssetType | None = None,
    include_series: bool = True,
    db: Session = Depends(get_db),
) -> list[BibleAssetRead]:
    project = db.get(Project, project_id)
    if not project:
        raise NotFoundError("制片项目", project_id)

    cond = BibleAsset.project_id == project.id
    if include_series and project.series_id:
        cond = or_(BibleAsset.project_id == project.id, BibleAsset.series_id == project.series_id)

    stmt = select(BibleAsset).where(cond).order_by(BibleAsset.updated_at.desc())
    if asset_type:
        stmt = stmt.where(BibleAsset.asset_type == asset_type)
    rows = db.execute(stmt).scalars().all()
    return [BibleAssetRead.from_orm_obj(r) for r in rows]


@router.post(
    "/series/{series_id}/bible-assets",
    response_model=BibleAssetRead,
    status_code=status.HTTP_201_CREATED,
    summary="为系列/品牌创建跨项目复用的圣经资产",
)
def create_series_bible_asset(
    series_id: str,
    payload: BibleAssetCreate,
    db: Session = Depends(get_db),
) -> BibleAssetRead:
    series = db.get(Series, series_id)
    if not series:
        raise NotFoundError("系列容器", series_id)
    _validate_anchor_media_ids(db, payload.anchor_media_ids)

    now = utc_now_iso()
    asset = BibleAsset(
        series_id=series.id,
        project_id=None,
        asset_type=payload.asset_type,
        name=payload.name,
        canonical_prompt=payload.canonical_prompt,
        anchor_media_ids_json=json.dumps(payload.anchor_media_ids, ensure_ascii=False),
        voice_profile_json=json.dumps(payload.voice_profile, ensure_ascii=False),
        ocr_required_texts_json=json.dumps(payload.ocr_required_texts, ensure_ascii=False),
        locked=1 if payload.locked else 0,
        created_at=now,
        updated_at=now,
    )
    db.add(asset)
    db.commit()
    db.refresh(asset)
    return BibleAssetRead.from_orm_obj(asset)


@router.patch("/bible-assets/{asset_id}", response_model=BibleAssetRead, summary="更新或锁定圣经资产")
def update_bible_asset(
    asset_id: str,
    payload: BibleAssetUpdate,
    db: Session = Depends(get_db),
) -> BibleAssetRead:
    asset = db.get(BibleAsset, asset_id)
    if not asset:
        raise NotFoundError("圣经资产", asset_id)
    if payload.anchor_media_ids is not None:
        _validate_anchor_media_ids(db, payload.anchor_media_ids)
        asset.anchor_media_ids_json = json.dumps(payload.anchor_media_ids, ensure_ascii=False)
    if payload.name is not None:
        asset.name = payload.name
    if payload.canonical_prompt is not None:
        asset.canonical_prompt = payload.canonical_prompt
    if payload.voice_profile is not None:
        asset.voice_profile_json = json.dumps(payload.voice_profile, ensure_ascii=False)
    if payload.ocr_required_texts is not None:
        asset.ocr_required_texts_json = json.dumps(payload.ocr_required_texts, ensure_ascii=False)
    if payload.locked is not None:
        asset.locked = 1 if payload.locked else 0

    asset.updated_at = utc_now_iso()
    db.add(asset)
    db.commit()
    db.refresh(asset)
    return BibleAssetRead.from_orm_obj(asset)


@router.delete("/bible-assets/{asset_id}", status_code=status.HTTP_204_NO_CONTENT, summary="删除圣经资产")
def delete_bible_asset(asset_id: str, db: Session = Depends(get_db)) -> Response:
    asset = db.get(BibleAsset, asset_id)
    if not asset:
        raise NotFoundError("圣经资产", asset_id)
    db.delete(asset)
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
