from __future__ import annotations

from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy.exc import IntegrityError

from app.core.budget import BudgetReservationRegistry
from app.core.config import Settings, get_settings
from app.core.database import DatabaseManager
from app.core.errors import DomainError
from app.core.job_engine import JobEngine
from app.core.skills_store import SkillStore
from app.core.vram_arbiter import VRAMLeaseManager
from app.providers.billing import BillableProviderGateway
from app.providers.registry import ProviderRegistry
from app.routers import animatic, audio_shots, autopilot, bible, blueprints, commercial, drama_studio, exports, gpu_studio, health, hybrid_v3, jobs, masters, media, orders, plans, projects, providers, qc, reference_analysis, reviews, series, skills, timeline, video_factory
from app.workers.builtin_handlers import register_builtin_handlers


def create_app(settings: Settings | None = None, *, auto_recover_jobs: bool = True) -> FastAPI:
    cfg = settings or get_settings()
    db_manager = DatabaseManager(cfg)
    job_engine = JobEngine(db_manager, cfg, auto_recover=auto_recover_jobs)
    reservation_registry = BudgetReservationRegistry()
    provider_registry = ProviderRegistry(cfg)
    provider_gateway = BillableProviderGateway(provider_registry, reservation_registry=reservation_registry)
    vram_arbiter = VRAMLeaseManager(cfg)
    register_builtin_handlers(job_engine, provider_gateway=provider_gateway, vram_arbiter=vram_arbiter)
    skill_store = SkillStore(cfg)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        await app.state.job_engine.start()
        try:
            yield
        finally:
            await app.state.job_engine.stop()
            app.state.db_manager.dispose()

    app = FastAPI(
        title=cfg.app_name,
        version=cfg.app_version,
        description="AIVS 2.0 工业级 AI 视频创意与制片引擎核心后端（Asset-First / Audio-Locked / Animatic-First）",
        lifespan=lifespan,
    )
    app.state.settings = cfg
    app.state.db_manager = db_manager
    app.state.job_engine = job_engine
    app.state.reservation_registry = reservation_registry
    app.state.provider_registry = provider_registry
    app.state.provider_gateway = provider_gateway
    app.state.skill_store = skill_store
    app.state.vram_arbiter = vram_arbiter

    app.add_middleware(
        CORSMiddleware,
        allow_origins=cfg.cors_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.exception_handler(DomainError)
    async def handle_domain_error(_request: Request, exc: DomainError) -> JSONResponse:
        return JSONResponse(
            status_code=exc.status_code,
            content={
                "error": {
                    "code": exc.code,
                    "message": exc.message,
                    "detail": exc.detail,
                }
            },
        )

    @app.exception_handler(RequestValidationError)
    async def handle_validation_error(_request: Request, exc: RequestValidationError) -> JSONResponse:
        return JSONResponse(
            status_code=422,
            content={
                "error": {
                    "code": "VALIDATION_ERROR",
                    "message": "请求参数不符合契约规范，请检查字段类型与取值范围。",
                    "detail": {"errors": jsonable_encoder(exc.errors())},
                }
            },
        )

    @app.exception_handler(IntegrityError)
    async def handle_integrity_error(_request: Request, exc: IntegrityError) -> JSONResponse:
        return JSONResponse(
            status_code=409,
            content={
                "error": {
                    "code": "DB_INTEGRITY_VIOLATION",
                    "message": "数据违反数据库完整性或约束条件（外键/唯一键/范围检查）。",
                    "detail": {"raw": str(exc.orig)},
                }
            },
        )

    app.include_router(health.router)
    app.include_router(series.router)
    app.include_router(projects.router)
    app.include_router(bible.router)
    app.include_router(orders.router)
    app.include_router(media.router)
    app.include_router(jobs.router)
    app.include_router(providers.router)
    app.include_router(autopilot.router)
    app.include_router(drama_studio.router)
    app.include_router(hybrid_v3.router)
    app.include_router(plans.router)
    app.include_router(audio_shots.router)
    app.include_router(animatic.router)
    app.include_router(reference_analysis.router)
    app.include_router(skills.router)
    app.include_router(gpu_studio.router)
    app.include_router(video_factory.router)
    app.include_router(timeline.router)
    app.include_router(masters.router)
    app.include_router(exports.router)
    app.include_router(qc.router)
    app.include_router(blueprints.router)
    app.include_router(reviews.router)
    app.include_router(commercial.router)

    return app


app = create_app()
