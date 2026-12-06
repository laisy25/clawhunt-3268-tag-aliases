"""数据库装配：生产与测试都用真实 PostgreSQL 16，不用 SQLite 顶替。"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone

from sqlalchemy import create_engine, event
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker


class Base(DeclarativeBase):
    """所有业务表的公共元数据。"""


def utcnow() -> datetime:
    """统一用带时区的 UTC 时间，不依赖数据库默认值。"""

    return datetime.now(timezone.utc)


def new_id() -> uuid.UUID:
    return uuid.uuid4()


def create_engine_from_url(
    url: str,
    *,
    echo: bool = False,
    statement_timeout_ms: int = 8000,
    lock_timeout_ms: int = 3000,
    pool_size: int = 5,
    max_overflow: int = 5,
):
    """建引擎，并把超时写进连接参数。

    语句超时与锁超时是生产必备：别名写入要锁字典行，若有人持锁不放，
    宁可 3 秒后报 503 让调用方重试，也不要让请求线程堆在锁上。
    """

    options = (
        f"-c timezone=UTC -c statement_timeout={statement_timeout_ms}"
        f" -c lock_timeout={lock_timeout_ms}"
    )
    engine = create_engine(
        url,
        echo=echo,
        pool_pre_ping=True,
        pool_size=pool_size,
        max_overflow=max_overflow,
        pool_recycle=1800,
        connect_args={"options": options},
    )

    @event.listens_for(engine, "connect")
    def _set_timezone(dbapi_connection, _record):  # pragma: no cover - 驱动层回调
        # psycopg3 的 options 已经设过，这里只是兜底：某些池化驱动会重建连接。
        try:
            with dbapi_connection.cursor() as cur:
                cur.execute("SET TIME ZONE 'UTC'")
        except Exception:
            pass

    return engine


def build_session_factory(engine) -> sessionmaker[Session]:
    # expire_on_commit=False：写入后直接把结果序列化返回，不再触发隐式 SELECT。
    return sessionmaker(bind=engine, expire_on_commit=False, autoflush=False, future=True)
