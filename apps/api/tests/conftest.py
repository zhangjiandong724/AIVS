from __future__ import annotations

from collections.abc import Generator
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.main import create_app

API_ROOT = Path(__file__).resolve().parents[1]


def make_alembic_config(db_url: str) -> Config:
    cfg = Config(str(API_ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(API_ROOT / "alembic"))
    cfg.set_main_option("sqlalchemy.url", db_url)
    return cfg


@pytest.fixture()
def test_settings(tmp_path: Path) -> Settings:
    storage_dir = tmp_path / "storage"
    db_file = storage_dir / "aivs_test.db"
    settings = Settings(
        storage_dir=storage_dir,
        database_url=f"sqlite:///{db_file.as_posix()}",
    )
    settings.ensure_storage_layout()
    command.upgrade(make_alembic_config(settings.resolved_database_url), "head")
    return settings


@pytest.fixture()
def client(test_settings: Settings) -> Generator[TestClient, None, None]:
    app = create_app(test_settings)
    with TestClient(app) as tc:
        yield tc


@pytest.fixture()
def db_session(client: TestClient) -> Generator[Session, None, None]:
    manager = client.app.state.db_manager
    with manager.session_factory() as session:
        yield session
