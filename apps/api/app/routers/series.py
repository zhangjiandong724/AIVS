from __future__ import annotations

import json

from fastapi import APIRouter, Depends, Query, Response, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.errors import NotFoundError
from app.deps import get_db
from app.models.domain import Series, utc_now_iso
from app.schemas.domain import BlueprintType, SeriesCreate, SeriesRead, SeriesUpdate

router = APIRouter(prefix="/api/v1/series", tags=["series"])


@router.post("", response_model=SeriesRead, status_code=status.HTTP_201_CREATED, summary="创建系列/品牌栏目/短剧容器")
def create_series(payload: SeriesCreate, db: Session = Depends(get_db)) -> SeriesRead:
    now = utc_now_iso()
    series = Series(
        title=payload.title,
        blueprint_type=payload.blueprint_type,
        world_bible_json=json.dumps(payload.world_bible, ensure_ascii=False),
        created_at=now,
        updated_at=now,
    )
    db.add(series)
    db.commit()
    db.refresh(series)
    return SeriesRead.from_orm_obj(series)


@router.get("", response_model=list[SeriesRead], summary="列出系列容器")
def list_series(
    blueprint_type: BlueprintType | None = None,
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
) -> list[SeriesRead]:
    stmt = select(Series).order_by(Series.updated_at.desc())
    if blueprint_type:
        stmt = stmt.where(Series.blueprint_type == blueprint_type)
    rows = db.execute(stmt.limit(limit).offset(offset)).scalars().all()
    return [SeriesRead.from_orm_obj(r) for r in rows]


@router.get("/{series_id}", response_model=SeriesRead, summary="获取单个系列详情")
def get_series(series_id: str, db: Session = Depends(get_db)) -> SeriesRead:
    series = db.get(Series, series_id)
    if not series:
        raise NotFoundError("系列容器", series_id)
    return SeriesRead.from_orm_obj(series)


@router.patch("/{series_id}", response_model=SeriesRead, summary="更新系列信息或世界观/品牌总纲")
def update_series(series_id: str, payload: SeriesUpdate, db: Session = Depends(get_db)) -> SeriesRead:
    series = db.get(Series, series_id)
    if not series:
        raise NotFoundError("系列容器", series_id)
    if payload.title is not None:
        series.title = payload.title
    if payload.world_bible is not None:
        series.world_bible_json = json.dumps(payload.world_bible, ensure_ascii=False)
    series.updated_at = utc_now_iso()
    db.add(series)
    db.commit()
    db.refresh(series)
    return SeriesRead.from_orm_obj(series)


@router.delete("/{series_id}", status_code=status.HTTP_204_NO_CONTENT, summary="删除系列容器")
def delete_series(series_id: str, db: Session = Depends(get_db)) -> Response:
    series = db.get(Series, series_id)
    if not series:
        raise NotFoundError("系列容器", series_id)
    db.delete(series)
    db.commit()
    db.expire_all()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
