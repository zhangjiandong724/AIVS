from __future__ import annotations

from collections.abc import Generator
from pathlib import Path
from typing import Any

from sqlalchemy import Engine, create_engine, event, text
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import Settings, get_settings


def _configure_sqlite_pragmas(dbapi_connection: Any, _connection_record: Any) -> None:
    """在每一个 SQLite 连接建立时强制启用 WAL、外键约束与防锁超时。"""
    cursor = dbapi_connection.cursor()
    try:
        cursor.execute("PRAGMA journal_mode=WAL;")
        cursor.execute("PRAGMA synchronous=NORMAL;")
        cursor.execute("PRAGMA foreign_keys=ON;")
        cursor.execute("PRAGMA busy_timeout=5000;")
        cursor.execute("PRAGMA temp_store=MEMORY;")
    finally:
        cursor.close()


def create_db_engine(database_url: str) -> Engine:
    """创建 SQLAlchemy 2.0 引擎；若是本地 SQLite 文件库，自动建父目录并挂 WAL 钩子。"""
    connect_args: dict[str, Any] = {}
    if database_url.startswith("sqlite:///"):
        raw_path = database_url.removeprefix("sqlite:///")
        if raw_path != ":memory:":
            Path(raw_path).parent.mkdir(parents=True, exist_ok=True)
        connect_args = {"check_same_thread": False, "timeout": 15.0}

    engine = create_engine(
        database_url,
        connect_args=connect_args,
        future=True,
        pool_pre_ping=True,
    )

    if database_url.startswith("sqlite"):
        event.listen(engine, "connect", _configure_sqlite_pragmas)

    return engine


class DatabaseManager:
    """集中管理引擎与会话工厂，确保 Windows 下可干净释放文件句柄。"""

    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or get_settings()
        self.settings.ensure_storage_layout()
        self.engine = create_db_engine(self.settings.resolved_database_url)
        self.session_factory = sessionmaker(
            bind=self.engine,
            autoflush=False,
            autocommit=False,
            expire_on_commit=False,
            class_=Session,
        )

    def get_session(self) -> Generator[Session, None, None]:
        db = self.session_factory()
        try:
            yield db
        finally:
            db.close()

    def inspect_sqlite_pragmas(self) -> dict[str, Any]:
        """实时查询数据库运行态关键指标（供健康检查与自验使用）。"""
        with self.engine.connect() as conn:
            journal_mode = conn.execute(text("PRAGMA journal_mode;")).scalar_one()
            foreign_keys = conn.execute(text("PRAGMA foreign_keys;")).scalar_one()
            busy_timeout = conn.execute(text("PRAGMA busy_timeout;")).scalar_one()
            tables = [
                row[0]
                for row in conn.execute(
                    text(
                        "SELECT name FROM sqlite_master "
                        "WHERE type='table' AND name NOT LIKE 'sqlite_%' "
                        "ORDER BY name;"
                    )
                ).fetchall()
            ]
            alembic_rev = None
            if "alembic_version" in tables:
                alembic_rev = conn.execute(text("SELECT version_num FROM alembic_version;")).scalar()

        domain_tables = [t for t in tables if t != "alembic_version"]
        return {
            "journal_mode": str(journal_mode).lower(),
            "foreign_keys": bool(foreign_keys),
            "busy_timeout_ms": int(busy_timeout),
            "alembic_revision": alembic_rev,
            "domain_table_count": len(domain_tables),
            "domain_tables": domain_tables,
        }

    def dispose(self) -> None:
        self.engine.dispose()
