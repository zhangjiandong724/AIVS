from __future__ import annotations

from collections.abc import Generator

from fastapi import Request
from sqlalchemy.orm import Session

from app.core.database import DatabaseManager
from app.core.job_engine import JobEngine


def get_db_manager(request: Request) -> DatabaseManager:
    return request.app.state.db_manager


def get_job_engine(request: Request) -> JobEngine:
    return request.app.state.job_engine


def get_db(request: Request) -> Generator[Session, None, None]:
    manager: DatabaseManager = request.app.state.db_manager
    yield from manager.get_session()
