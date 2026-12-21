from __future__ import annotations

from collections.abc import Generator

from fastapi import Request
from sqlalchemy.orm import Session

from app.core.budget import BudgetReservationRegistry
from app.core.database import DatabaseManager
from app.core.job_engine import JobEngine
from app.core.skills_store import SkillStore
from app.core.vram_arbiter import VRAMLeaseManager
from app.providers.billing import BillableProviderGateway
from app.providers.registry import ProviderRegistry


def get_db_manager(request: Request) -> DatabaseManager:
    return request.app.state.db_manager


def get_job_engine(request: Request) -> JobEngine:
    return request.app.state.job_engine


def get_provider_registry(request: Request) -> ProviderRegistry:
    return request.app.state.provider_registry


def get_provider_gateway(request: Request) -> BillableProviderGateway:
    return request.app.state.provider_gateway


def get_reservation_registry_dep(request: Request) -> BudgetReservationRegistry:
    return request.app.state.reservation_registry


def get_skill_store(request: Request) -> SkillStore:
    return request.app.state.skill_store


def get_vram_arbiter(request: Request) -> VRAMLeaseManager:
    return request.app.state.vram_arbiter


def get_db(request: Request) -> Generator[Session, None, None]:
    manager: DatabaseManager = request.app.state.db_manager
    yield from manager.get_session()
