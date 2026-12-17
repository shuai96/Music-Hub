"""数据库封装：引擎与会话工厂构建、建表、事务上下文及备份恢复。

默认数据库路径来自 ``app.config.get_config().database_path``，同时允许注入
engine / session_factory，便于测试使用内存 SQLite 而不触碰真实配置。
"""

import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

from sqlalchemy import Engine, create_engine
from sqlalchemy.orm import Session, sessionmaker

from app.config import get_config
from core.errors import StorageError
from infrastructure.database.models import Base


class Database:
    """管理 SQLAlchemy 引擎、会话工厂以及 SQLite 文件级操作。"""

    def __init__(
        self,
        path: str | Path | None = None,
        engine: Engine | None = None,
        session_factory: sessionmaker | None = None,
    ) -> None:
        """构建数据库。

        Args:
            path: 数据库文件路径；未给出时使用配置中的 database_path。
                  已注入 engine 时忽略该参数。
            engine: 外部注入的 SQLAlchemy 引擎（测试用内存库）。
            session_factory: 外部注入的会话工厂。
        """
        if engine is not None:
            self._engine = engine
        else:
            raw_path = path if path is not None else get_config().database_path
            db_path = Path(raw_path)
            db_path.parent.mkdir(parents=True, exist_ok=True)
            self._engine = create_engine(f"sqlite:///{db_path}")

        self._session_factory = session_factory or sessionmaker(
            bind=self._engine, expire_on_commit=False
        )

    @property
    def engine(self) -> Engine:
        """底层 SQLAlchemy 引擎。"""
        return self._engine

    @property
    def session_factory(self) -> sessionmaker:
        """会话工厂，可传给各仓储。"""
        return self._session_factory

    def init_db(self) -> None:
        """创建所有声明式表（已存在则跳过）。"""
        try:
            Base.metadata.create_all(self._engine)
        except Exception as exc:
            raise StorageError("初始化数据库失败", exc) from exc

    @contextmanager
    def get_session(self) -> Iterator[Session]:
        """事务作用域：正常退出提交，异常回滚，最终关闭会话。"""
        session = self._session_factory()
        try:
            yield session
            session.commit()
        except Exception as exc:
            session.rollback()
            raise StorageError("数据库事务失败", exc) from exc
        finally:
            session.close()

    def backup(self, target_path: str | Path) -> None:
        """用 SQLite 备份 API 将当前数据库完整写入目标文件。"""
        target = Path(target_path)
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            with self._engine.connect() as conn:
                source = conn.connection.dbapi_connection
                destination = sqlite3.connect(str(target))
                try:
                    source.backup(destination)
                finally:
                    destination.close()
        except Exception as exc:
            raise StorageError(f"备份数据库失败: {target}", exc) from exc

    def restore(self, source_path: str | Path) -> None:
        """用 SQLite 备份 API 从备份文件恢复当前数据库。"""
        source = Path(source_path)
        if not source.exists():
            raise StorageError(f"备份文件不存在: {source}")
        try:
            with self._engine.connect() as conn:
                target = conn.connection.dbapi_connection
                backup = sqlite3.connect(str(source))
                try:
                    backup.backup(target)
                finally:
                    backup.close()
        except Exception as exc:
            raise StorageError(f"恢复数据库失败: {source}", exc) from exc
