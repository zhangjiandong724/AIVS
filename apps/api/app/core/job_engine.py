from __future__ import annotations

import asyncio
import json
import threading
from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import func, select

from app.core.config import Settings
from app.core.database import DatabaseManager
from app.core.errors import ConflictError, DomainError, NotFoundError
from app.models.domain import Job, Project, utc_now_iso

TERMINAL_JOB_STATUSES = frozenset({"succeeded", "failed", "cancelled"})


class JobCancelledError(Exception):
    """任务在检查点响应用户显式取消指令时抛出。"""


class JobShutdownInterrupt(Exception):
    """服务优雅停机中断信号：保留 DB 中 running 状态以便下次启动自动恢复。"""


@dataclass
class JobEvent:
    seq: int
    event_type: str
    job_id: str
    project_id: str | None
    status: str
    progress_pct: int
    message: str
    payload: dict[str, Any] = field(default_factory=dict)
    timestamp: str = field(default_factory=utc_now_iso)

    def to_sse_frame(self) -> str:
        body = {
            "seq": self.seq,
            "event": self.event_type,
            "job_id": self.job_id,
            "project_id": self.project_id,
            "status": self.status,
            "progress_pct": self.progress_pct,
            "message": self.message,
            "payload": self.payload,
            "timestamp": self.timestamp,
        }
        return f"id: {self.seq}\nevent: {self.event_type}\ndata: {json.dumps(body, ensure_ascii=False)}\n\n"


class JobEventBus:
    """线程安全的异步事件发布/订阅总线，驱动 SSE 实时进度并支持停机秒级退出。"""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._seq = 0
        self._loop: asyncio.AbstractEventLoop | None = None
        self._subscribers: dict[int, tuple[asyncio.Queue[JobEvent | None], str | None, str | None]] = {}
        self._next_sub_id = 1
        self._closed = False

    def bind_loop(self, loop: asyncio.AbstractEventLoop) -> None:
        with self._lock:
            self._loop = loop
            self._closed = False

    def publish(
        self,
        *,
        event_type: str,
        job_id: str,
        project_id: str | None,
        status: str,
        progress_pct: int,
        message: str = "",
        payload: dict[str, Any] | None = None,
    ) -> JobEvent:
        with self._lock:
            self._seq += 1
            evt = JobEvent(
                seq=self._seq,
                event_type=event_type,
                job_id=job_id,
                project_id=project_id,
                status=status,
                progress_pct=progress_pct,
                message=message,
                payload=payload or {},
            )
            loop = self._loop
            targets = [
                q
                for q, filter_job, filter_proj in self._subscribers.values()
                if (filter_job is None or filter_job == job_id)
                and (filter_proj is None or filter_proj == project_id)
            ]

        if loop is not None and not loop.is_closed():
            for q in targets:
                loop.call_soon_threadsafe(self._offer_nonblocking, q, evt)
        return evt

    @staticmethod
    def _offer_nonblocking(q: asyncio.Queue[JobEvent | None], item: JobEvent | None) -> None:
        if q.full():
            try:
                q.get_nowait()
            except asyncio.QueueEmpty:
                pass
        try:
            q.put_nowait(item)
        except asyncio.QueueFull:
            pass

    def subscribe(
        self,
        *,
        job_id: str | None = None,
        project_id: str | None = None,
    ) -> tuple[int, asyncio.Queue[JobEvent | None]]:
        q: asyncio.Queue[JobEvent | None] = asyncio.Queue(maxsize=256)
        with self._lock:
            sub_id = self._next_sub_id
            self._next_sub_id += 1
            if self._closed:
                q.put_nowait(None)
            else:
                self._subscribers[sub_id] = (q, job_id, project_id)
        return sub_id, q

    def unsubscribe(self, sub_id: int) -> None:
        with self._lock:
            self._subscribers.pop(sub_id, None)

    def close_all(self) -> None:
        with self._lock:
            self._closed = True
            loop = self._loop
            queues = [q for q, _, _ in self._subscribers.values()]
            self._subscribers.clear()
        if loop is not None and not loop.is_closed():
            for q in queues:
                loop.call_soon_threadsafe(self._offer_nonblocking, q, None)


class JobContext:
    """传递给任务处理器的协作上下文（进度持久化 + 取消/停机分离检查点 + 实时 SSE 广播）。"""

    def __init__(
        self,
        *,
        job_id: str,
        project_id: str | None,
        retry_count: int,
        db_manager: DatabaseManager,
        settings: Settings,
        event_bus: JobEventBus,
        cancel_event: threading.Event,
        shutdown_event: threading.Event,
    ) -> None:
        self.job_id = job_id
        self.project_id = project_id
        self.retry_count = retry_count
        self.db_manager = db_manager
        self.settings = settings
        self.event_bus = event_bus
        self.cancel_event = cancel_event
        self.shutdown_event = shutdown_event

    def check_cancelled(self) -> None:
        if self.cancel_event.is_set():
            raise JobCancelledError(f"任务 {self.job_id} 已被用户取消")
        if self.shutdown_event.is_set():
            raise JobShutdownInterrupt(f"服务停机中断任务 {self.job_id}")

    def report_progress(
        self,
        progress_pct: int,
        message: str = "",
        detail: dict[str, Any] | None = None,
    ) -> None:
        self.check_cancelled()
        clamped = max(0, min(100, int(progress_pct)))
        with self.db_manager.session_factory() as db:
            job = db.get(Job, self.job_id)
            if job is not None and job.status == "running":
                job.progress_pct = clamped
                job.updated_at = utc_now_iso()
                db.add(job)
                db.commit()

        self.event_bus.publish(
            event_type="job.progress",
            job_id=self.job_id,
            project_id=self.project_id,
            status="running",
            progress_pct=clamped,
            message=message,
            payload=detail or {},
        )


JobHandler = Callable[[dict[str, Any], JobContext], dict[str, Any]]


class JobEngine:
    """
    AIVS 2.0 持久化双池异步任务引擎：
    - SQLite WAL 持久化，服务崩溃/重启后自动恢复滞留 running / queued 任务；
    - CPU/IO 并发池与本地 RTX 4080 GPU 独占互斥池严格分离（gpu_concurrency=1 防 OOM）；
    - 支持用户协作式取消、退避释放锁自动重试、手动重试与 SSE 实时进度流。
    """

    def __init__(
        self,
        db_manager: DatabaseManager,
        settings: Settings,
        *,
        auto_recover: bool = True,
    ) -> None:
        self.db_manager = db_manager
        self.settings = settings
        self.auto_recover = auto_recover
        self.event_bus = JobEventBus()
        self._handlers: dict[str, JobHandler] = {}
        self._loop: asyncio.AbstractEventLoop | None = None
        self._cpu_sem: asyncio.Semaphore | None = None
        self._gpu_sem: asyncio.Semaphore | None = None
        self._active_tasks: dict[str, asyncio.Task[None]] = {}
        self._cancel_events: dict[str, threading.Event] = {}
        self._shutdown_event = threading.Event()
        self._active_gpu_job_id: str | None = None
        self._gpu_peak_concurrency: int = 0
        self._gpu_current_concurrency: int = 0
        self._running = False
        self._recovered_count = 0

    def register_handler(self, job_type: str, handler: JobHandler) -> None:
        self._handlers[job_type] = handler

    @property
    def registered_job_types(self) -> list[str]:
        return sorted(self._handlers.keys())

    async def start(self) -> int:
        """启动调度器并自动恢复上次服务中断前未完成的 running / queued 任务。"""
        self._loop = asyncio.get_running_loop()
        self._shutdown_event.clear()
        self.event_bus.bind_loop(self._loop)
        self._cpu_sem = asyncio.Semaphore(max(1, self.settings.job_cpu_concurrency))
        self._gpu_sem = asyncio.Semaphore(max(1, self.settings.job_gpu_concurrency))
        self._running = True
        self._recovered_count = 0

        if not self.auto_recover:
            return 0

        recoverable_ids: list[str] = []
        now = utc_now_iso()
        with self.db_manager.session_factory() as db:
            stale_running = (
                db.execute(select(Job).where(Job.status == "running").order_by(Job.created_at.asc()))
                .scalars()
                .all()
            )
            for job in stale_running:
                payload = self._safe_json(job.payload_json)
                max_retries = int(payload.get("max_retries", self.settings.job_default_max_retries))
                if job.retry_count < max_retries:
                    job.status = "queued"
                    job.retry_count += 1
                    job.progress_pct = 0
                    job.error_message = "检测到服务重启中断，已自动恢复重新入队"
                    job.updated_at = now
                    db.add(job)
                    recoverable_ids.append(job.id)
                else:
                    job.status = "failed"
                    job.error_message = "服务重启中断且已达到最大自动重试次数"
                    job.updated_at = now
                    db.add(job)

            pending_queued = (
                db.execute(select(Job).where(Job.status == "queued").order_by(Job.created_at.asc()))
                .scalars()
                .all()
            )
            for job in pending_queued:
                if job.id not in recoverable_ids:
                    recoverable_ids.append(job.id)

            db.commit()

        self._recovered_count = len(recoverable_ids)
        for jid in recoverable_ids:
            self._schedule_job_id(jid)
        return self._recovered_count

    async def stop(self) -> None:
        """优雅停机：触发停机中断（不误标为 cancelled）并等待活跃任务安全退出。"""
        self._running = False
        self._shutdown_event.set()
        self.event_bus.close_all()
        tasks = list(self._active_tasks.values())
        for t in tasks:
            t.cancel()
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)
        self._active_tasks.clear()
        self._cancel_events.clear()
        self._active_gpu_job_id = None

    def enqueue(
        self,
        *,
        job_type: str,
        payload: dict[str, Any] | None = None,
        project_id: str | None = None,
        requires_local_gpu: bool = False,
        max_retries: int | None = None,
    ) -> Job:
        if job_type not in self._handlers:
            raise DomainError(
                code="UNKNOWN_JOB_TYPE",
                message=f"未注册的任务类型：{job_type}",
                status_code=400,
                detail={"registered_job_types": self.registered_job_types},
            )

        body = dict(payload or {})
        if max_retries is not None:
            body["max_retries"] = max(0, int(max_retries))

        now = utc_now_iso()
        with self.db_manager.session_factory() as db:
            if project_id is not None and db.get(Project, project_id) is None:
                raise NotFoundError("关联制片项目", project_id)

            job = Job(
                project_id=project_id,
                job_type=job_type,
                requires_local_gpu=1 if requires_local_gpu else 0,
                status="queued",
                progress_pct=0,
                payload_json=json.dumps(body, ensure_ascii=False),
                retry_count=0,
                created_at=now,
                updated_at=now,
            )
            db.add(job)
            db.commit()
            db.refresh(job)

        self.event_bus.publish(
            event_type="job.queued",
            job_id=job.id,
            project_id=job.project_id,
            status="queued",
            progress_pct=0,
            message=f"任务已入队（{'本地 4080 GPU 独占队列' if requires_local_gpu else 'CPU/IO 并发队列'}）",
            payload={"job_type": job.job_type, "requires_local_gpu": bool(job.requires_local_gpu)},
        )
        self._schedule_job_id(job.id)
        return job

    def cancel_job(self, job_id: str) -> Job:
        with self.db_manager.session_factory() as db:
            job = db.get(Job, job_id)
            if not job:
                raise NotFoundError("异步任务", job_id)
            if job.status in TERMINAL_JOB_STATUSES:
                raise ConflictError(
                    f"任务已处于终态（{job.status}），无法取消。",
                    detail={"job_id": job_id, "status": job.status},
                )

            ev = self._cancel_events.get(job_id)
            if ev:
                ev.set()

            if job.status == "queued":
                job.status = "cancelled"
                job.error_message = "任务在排队阶段已被用户取消"
                job.updated_at = utc_now_iso()
                db.add(job)
                db.commit()
                db.refresh(job)
                self.event_bus.publish(
                    event_type="job.cancelled",
                    job_id=job.id,
                    project_id=job.project_id,
                    status="cancelled",
                    progress_pct=job.progress_pct,
                    message="任务已取消",
                )
                return job

            job.error_message = "已收到取消指令，正在安全中止"
            job.updated_at = utc_now_iso()
            db.add(job)
            db.commit()
            db.refresh(job)
            return job

    def retry_job(self, job_id: str) -> Job:
        with self.db_manager.session_factory() as db:
            job = db.get(Job, job_id)
            if not job:
                raise NotFoundError("异步任务", job_id)
            if job.status not in ("failed", "cancelled"):
                raise ConflictError(
                    f"仅失败或已取消的任务支持手动重试，当前状态为 {job.status}。",
                    detail={"job_id": job_id, "status": job.status},
                )
            job.status = "queued"
            job.progress_pct = 0
            job.error_message = None
            job.result_json = None
            job.retry_count += 1
            job.updated_at = utc_now_iso()
            db.add(job)
            db.commit()
            db.refresh(job)

        self.event_bus.publish(
            event_type="job.queued",
            job_id=job.id,
            project_id=job.project_id,
            status="queued",
            progress_pct=0,
            message=f"手动重新入队（第 {job.retry_count} 次重试）",
        )
        self._schedule_job_id(job.id)
        return job

    def get_queue_status(self) -> dict[str, Any]:
        with self.db_manager.session_factory() as db:
            counts = dict(
                db.execute(select(Job.status, func.count(Job.id)).group_by(Job.status)).all()
            )
            queued_gpu = db.execute(
                select(func.count(Job.id)).where(Job.status == "queued", Job.requires_local_gpu == 1)
            ).scalar_one()
            queued_cpu = db.execute(
                select(func.count(Job.id)).where(Job.status == "queued", Job.requires_local_gpu == 0)
            ).scalar_one()

        return {
            "running": self._running,
            "cpu_concurrency_limit": self.settings.job_cpu_concurrency,
            "gpu_concurrency_limit": self.settings.job_gpu_concurrency,
            "active_gpu_job_id": self._active_gpu_job_id,
            "gpu_peak_concurrency_observed": self._gpu_peak_concurrency,
            "active_task_count": len(self._active_tasks),
            "recovered_on_startup": self._recovered_count,
            "queued_gpu": int(queued_gpu),
            "queued_cpu": int(queued_cpu),
            "counts_by_status": {
                s: int(counts.get(s, 0))
                for s in ("queued", "running", "succeeded", "failed", "cancelled")
            },
            "registered_job_types": self.registered_job_types,
        }

    def _schedule_job_id(self, job_id: str, delay_sec: float = 0.0) -> None:
        if not self._running or self._loop is None or self._loop.is_closed():
            return
        if job_id in self._active_tasks:
            return

        cancel_ev = threading.Event()
        self._cancel_events[job_id] = cancel_ev
        task = self._loop.create_task(self._run_job_wrapper(job_id, cancel_ev, delay_sec))
        self._active_tasks[job_id] = task
        task.add_done_callback(lambda _t, jid=job_id: self._cleanup_task(jid))

    def _cleanup_task(self, job_id: str) -> None:
        self._active_tasks.pop(job_id, None)
        self._cancel_events.pop(job_id, None)

    async def _run_job_wrapper(
        self,
        job_id: str,
        cancel_ev: threading.Event,
        delay_sec: float = 0.0,
    ) -> None:
        if delay_sec > 0:
            await asyncio.sleep(delay_sec)
        if not self._running or cancel_ev.is_set():
            return

        with self.db_manager.session_factory() as db:
            job = db.get(Job, job_id)
            if not job or job.status != "queued":
                return
            requires_gpu = bool(job.requires_local_gpu)

        sem = self._gpu_sem if requires_gpu else self._cpu_sem
        assert sem is not None

        retry_delay: float | None = None
        async with sem:
            if not self._running or cancel_ev.is_set():
                return
            if requires_gpu:
                self._gpu_current_concurrency += 1
                self._gpu_peak_concurrency = max(self._gpu_peak_concurrency, self._gpu_current_concurrency)
                self._active_gpu_job_id = job_id

            try:
                retry_delay = await self._execute_locked(job_id, cancel_ev)
            finally:
                if requires_gpu:
                    self._gpu_current_concurrency -= 1
                    if self._active_gpu_job_id == job_id:
                        self._active_gpu_job_id = None

        # 释放 CPU/GPU 信号量之后再执行退避重调度，绝不阻塞其他任务
        if retry_delay is not None and self._running and not cancel_ev.is_set():
            await asyncio.sleep(retry_delay)
            if self._running and not cancel_ev.is_set():
                await self._run_job_wrapper(job_id, cancel_ev, delay_sec=0.0)

    async def _execute_locked(self, job_id: str, cancel_ev: threading.Event) -> float | None:
        with self.db_manager.session_factory() as db:
            job = db.get(Job, job_id)
            if not job or job.status != "queued" or cancel_ev.is_set():
                return None
            job.status = "running"
            job.progress_pct = 1
            job.error_message = None
            job.updated_at = utc_now_iso()
            db.add(job)
            db.commit()
            job_type = job.job_type
            project_id = job.project_id
            payload = self._safe_json(job.payload_json)
            retry_count = job.retry_count

        handler = self._handlers.get(job_type)
        if handler is None:
            self._mark_failed(job_id, project_id, f"未找到任务处理器：{job_type}")
            return None

        self.event_bus.publish(
            event_type="job.started",
            job_id=job_id,
            project_id=project_id,
            status="running",
            progress_pct=1,
            message=f"开始执行任务 [{job_type}]",
            payload={"retry_count": retry_count},
        )

        ctx = JobContext(
            job_id=job_id,
            project_id=project_id,
            retry_count=retry_count,
            db_manager=self.db_manager,
            settings=self.settings,
            event_bus=self.event_bus,
            cancel_event=cancel_ev,
            shutdown_event=self._shutdown_event,
        )

        try:
            result = await asyncio.to_thread(handler, payload, ctx)
            if cancel_ev.is_set():
                raise JobCancelledError(f"任务 {job_id} 已取消")
            if self._shutdown_event.is_set():
                raise JobShutdownInterrupt(f"服务停机中断任务 {job_id}")

            with self.db_manager.session_factory() as db:
                job = db.get(Job, job_id)
                if job is not None:
                    job.status = "succeeded"
                    job.progress_pct = 100
                    job.result_json = json.dumps(result, ensure_ascii=False)
                    job.error_message = None
                    job.updated_at = utc_now_iso()
                    db.add(job)
                    db.commit()
            self.event_bus.publish(
                event_type="job.succeeded",
                job_id=job_id,
                project_id=project_id,
                status="succeeded",
                progress_pct=100,
                message="任务执行完成",
                payload={"result": result},
            )
            return None
        except JobCancelledError:
            with self.db_manager.session_factory() as db:
                job = db.get(Job, job_id)
                if job is not None:
                    job.status = "cancelled"
                    job.error_message = "任务已被用户安全取消"
                    job.updated_at = utc_now_iso()
                    db.add(job)
                    db.commit()
                    pct = job.progress_pct
                else:
                    pct = 0
            self.event_bus.publish(
                event_type="job.cancelled",
                job_id=job_id,
                project_id=project_id,
                status="cancelled",
                progress_pct=pct,
                message="任务已取消",
            )
            return None
        except (JobShutdownInterrupt, asyncio.CancelledError):
            # 停机中断：保持 DB 中 running 状态原样，下次启动自动恢复！
            return None
        except Exception as exc:
            max_retries = int(payload.get("max_retries", self.settings.job_default_max_retries))
            should_retry = retry_count < max_retries and self._running and not cancel_ev.is_set()
            if should_retry:
                next_retry = retry_count + 1
                with self.db_manager.session_factory() as db:
                    job = db.get(Job, job_id)
                    if job is not None:
                        job.status = "queued"
                        job.progress_pct = 0
                        job.retry_count = next_retry
                        job.error_message = f"第 {next_retry} 次自动重试（原因：{str(exc)[:200]}）"
                        job.updated_at = utc_now_iso()
                        db.add(job)
                        db.commit()
                self.event_bus.publish(
                    event_type="job.retrying",
                    job_id=job_id,
                    project_id=project_id,
                    status="queued",
                    progress_pct=0,
                    message=f"执行出错，准备第 {next_retry}/{max_retries} 次自动重试",
                    payload={"error": str(exc)[:300], "retry_count": next_retry},
                )
                return self.settings.job_retry_backoff_sec * next_retry

            self._mark_failed(job_id, project_id, str(exc))
            return None

    def _mark_failed(self, job_id: str, project_id: str | None, error_msg: str) -> None:
        with self.db_manager.session_factory() as db:
            job = db.get(Job, job_id)
            if job is not None:
                job.status = "failed"
                job.error_message = error_msg[:1000]
                job.updated_at = utc_now_iso()
                db.add(job)
                db.commit()
                pct = job.progress_pct
            else:
                pct = 0
        self.event_bus.publish(
            event_type="job.failed",
            job_id=job_id,
            project_id=project_id,
            status="failed",
            progress_pct=pct,
            message=f"任务执行失败：{error_msg[:200]}",
            payload={"error": error_msg[:500]},
        )

    async def stream_events(
        self,
        *,
        job_id: str | None = None,
        project_id: str | None = None,
    ) -> AsyncIterator[str]:
        """SSE 异步事件生成器：断线重连先推最新快照，终态自动收尾。"""
        sub_id, queue = self.event_bus.subscribe(job_id=job_id, project_id=project_id)
        try:
            if job_id is not None:
                with self.db_manager.session_factory() as db:
                    job = db.get(Job, job_id)
                    if job is None:
                        return
                    snap = JobEvent(
                        seq=0,
                        event_type="snapshot",
                        job_id=job.id,
                        project_id=job.project_id,
                        status=job.status,
                        progress_pct=job.progress_pct,
                        message=job.error_message or f"当前状态：{job.status}",
                        payload={
                            "job_type": job.job_type,
                            "retry_count": job.retry_count,
                            "result": self._safe_json(job.result_json) if job.result_json else None,
                        },
                    )
                yield snap.to_sse_frame()
                if snap.status in TERMINAL_JOB_STATUSES:
                    return

            while self._running:
                try:
                    evt = await asyncio.wait_for(queue.get(), timeout=self.settings.sse_keepalive_sec)
                except asyncio.TimeoutError:
                    yield ": keepalive\n\n"
                    continue
                if evt is None:
                    break
                yield evt.to_sse_frame()
                if job_id is not None and evt.status in TERMINAL_JOB_STATUSES:
                    break
        finally:
            self.event_bus.unsubscribe(sub_id)

    @staticmethod
    def _safe_json(raw: str | None) -> dict[str, Any]:
        if not raw:
            return {}
        try:
            parsed = json.loads(raw)
            return parsed if isinstance(parsed, dict) else {}
        except json.JSONDecodeError:
            return {}
