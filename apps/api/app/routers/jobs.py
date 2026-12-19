from __future__ import annotations

from fastapi import APIRouter, Depends, Query, status
from fastapi.responses import StreamingResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.errors import NotFoundError
from app.core.job_engine import JobEngine
from app.deps import get_db, get_job_engine
from app.models.domain import Job
from app.schemas.domain import JobCreate, JobQueueStatusRead, JobRead, JobStatusLiteral

router = APIRouter(prefix="/api/v1/jobs", tags=["async-jobs"])


@router.get("/queue-status", response_model=JobQueueStatusRead, summary="实时查看 CPU/IO 与 RTX 4080 GPU 双队列调度状态")
def queue_status(engine: JobEngine = Depends(get_job_engine)) -> JobQueueStatusRead:
    return JobQueueStatusRead(**engine.get_queue_status())


@router.get("/events", summary="订阅全局或单项目全部任务的 SSE 实时进度流")
async def stream_all_job_events(
    project_id: str | None = None,
    engine: JobEngine = Depends(get_job_engine),
) -> StreamingResponse:
    return StreamingResponse(
        engine.stream_events(project_id=project_id),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@router.post("", response_model=JobRead, status_code=status.HTTP_202_ACCEPTED, summary="提交持久化异步后台任务（即时返回 202）")
def submit_job(
    payload: JobCreate,
    engine: JobEngine = Depends(get_job_engine),
) -> JobRead:
    job = engine.enqueue(
        job_type=payload.job_type,
        payload=payload.payload,
        project_id=payload.project_id,
        requires_local_gpu=payload.requires_local_gpu,
        max_retries=payload.max_retries,
    )
    return JobRead.from_orm_obj(job)


@router.get("", response_model=list[JobRead], summary="列出与筛选历史及运行中任务")
def list_jobs(
    project_id: str | None = None,
    job_status: JobStatusLiteral | None = None,
    requires_local_gpu: bool | None = None,
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
) -> list[JobRead]:
    stmt = select(Job).order_by(Job.created_at.desc())
    if project_id:
        stmt = stmt.where(Job.project_id == project_id)
    if job_status:
        stmt = stmt.where(Job.status == job_status)
    if requires_local_gpu is not None:
        stmt = stmt.where(Job.requires_local_gpu == (1 if requires_local_gpu else 0))
    rows = db.execute(stmt.limit(limit).offset(offset)).scalars().all()
    return [JobRead.from_orm_obj(r) for r in rows]


@router.get("/{job_id}", response_model=JobRead, summary="查询单个任务状态、进度与结果")
def get_job(job_id: str, db: Session = Depends(get_db)) -> JobRead:
    job = db.get(Job, job_id)
    if not job:
        raise NotFoundError("异步任务", job_id)
    return JobRead.from_orm_obj(job)


@router.get("/{job_id}/events", summary="订阅单个任务的 SSE 实时进度流（先发最新快照，终态自动断开）")
async def stream_single_job_events(
    job_id: str,
    db: Session = Depends(get_db),
    engine: JobEngine = Depends(get_job_engine),
) -> StreamingResponse:
    job = db.get(Job, job_id)
    if not job:
        raise NotFoundError("异步任务", job_id)
    return StreamingResponse(
        engine.stream_events(job_id=job_id),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@router.post("/{job_id}/cancel", response_model=JobRead, summary="安全取消排队中或运行中的任务")
def cancel_job(job_id: str, engine: JobEngine = Depends(get_job_engine)) -> JobRead:
    job = engine.cancel_job(job_id)
    return JobRead.from_orm_obj(job)


@router.post("/{job_id}/retry", response_model=JobRead, status_code=status.HTTP_202_ACCEPTED, summary="手动重试已失败或已取消的任务")
def retry_job(job_id: str, engine: JobEngine = Depends(get_job_engine)) -> JobRead:
    job = engine.retry_job(job_id)
    return JobRead.from_orm_obj(job)
