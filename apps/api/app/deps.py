from __future__ import annotations

from collections.abc import Generator

from fastapi import Request
from sqlalchemy.orm import Session

from app.core.database import DatabaseManager


def get_db_manager(request: Request) -> DatabaseManager:
    return request.app.state.db_manager


def get_db(request: Request) -> Generator[Session, None, None]:
    manager: DatabaseManager = request.app.state.db_manager
    yield from manager.get_session()
