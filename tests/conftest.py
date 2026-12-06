"""测试夹具：真实 PostgreSQL 16 + 真实 Alembic 迁移 + 真实 FastAPI 应用。

不使用 SQLite、不 mock 数据库、不用 `create_all` 绕过迁移：
会话级 DROP/CREATE 两个库（业务库 + 迁移库），业务库 `alembic upgrade head` 起表，
每个用例前 TRUNCATE 全部业务表，用例之间互不污染。
"""

from __future__ import annotations

import os
import sys
import uuid
from pathlib import Path
from typing import Iterator

import psycopg
import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import Engine, text
from sqlalchemy.orm import Session, sessionmaker

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from app.config import Settings  # noqa: E402
from app.db import build_session_factory, create_engine_from_url  # noqa: E402
from app.main import create_app  # noqa: E402
from app.services import normalize as normalize_service  # noqa: E402

PG = {
    "host": os.environ.get("TAXONOMY_TEST_PG_HOST", "127.0.0.1"),
    "port": int(os.environ.get("TAXONOMY_TEST_PG_PORT", "55832")),
    "user": os.environ.get("TAXONOMY_TEST_PG_USER", "postgres"),
}
DB_NAME = os.environ.get("TAXONOMY_TEST_DB", "taxonomy3268_test")
MIGRATION_DB_NAME = os.environ.get("TAXONOMY_TEST_MIG_DB", "taxonomy3268_mig")
DATABASE_URL = f"postgresql+psycopg://{PG['user']}@{PG['host']}:{PG['port']}/{DB_NAME}"
MIGRATION_URL = f"postgresql+psycopg://{PG['user']}@{PG['host']}:{PG['port']}/{MIGRATION_DB_NAME}"

ORG_ID = uuid.UUID("11111111-1111-1111-1111-111111111111")
SITE_ID = uuid.UUID("22222222-2222-2222-2222-222222222222")
OTHER_ORG_ID = uuid.UUID("33333333-3333-3333-3333-333333333333")

TABLES = (
    "taxonomy_term",
    "taxonomy_tag_alias",
    "taxonomy_tag",
    "taxonomy_dictionary",
)


def admin_connect() -> psycopg.Connection:
    return psycopg.connect(dbname="postgres", autocommit=True, **PG)


def recreate_database(name: str) -> None:
    with admin_connect() as admin, admin.cursor() as cur:
        cur.execute(
            "SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE datname = %s",
            (name,),
        )
        cur.execute(f'DROP DATABASE IF EXISTS "{name}"')
        cur.execute(f'CREATE DATABASE "{name}"')


def alembic_config(url: str) -> Config:
    config = Config(str(REPO_ROOT / "alembic.ini"))
    config.set_main_option("script_location", str(REPO_ROOT / "migrations"))
    os.environ["TAXONOMY_DATABASE_URL"] = url
    return config


@pytest.fixture(scope="session")
def database_url() -> Iterator[str]:
    recreate_database(DB_NAME)
    command.upgrade(alembic_config(DATABASE_URL), "head")
    yield DATABASE_URL


@pytest.fixture(scope="session")
def migration_url() -> Iterator[str]:
    """迁移用例专用库：允许反复 downgrade/upgrade 而不影响其它用例。"""

    recreate_database(MIGRATION_DB_NAME)
    yield MIGRATION_URL


@pytest.fixture(scope="session")
def engine(database_url: str) -> Iterator[Engine]:
    eng = create_engine_from_url(database_url)
    yield eng
    eng.dispose()


@pytest.fixture(scope="session")
def factory(engine: Engine) -> sessionmaker[Session]:
    return build_session_factory(engine)


@pytest.fixture(autouse=True)
def clean_state(engine: Engine) -> Iterator[None]:
    with engine.begin() as conn:
        conn.execute(text(f"TRUNCATE {', '.join(TABLES)} CASCADE"))
    normalize_service.clear_cache()
    yield
    normalize_service.clear_cache()


@pytest.fixture()
def session(factory: sessionmaker[Session]) -> Iterator[Session]:
    db = factory()
    try:
        yield db
    finally:
        db.rollback()
        db.close()


@pytest.fixture()
def settings() -> Settings:
    return Settings(
        database_url=DATABASE_URL,
        default_org_id=ORG_ID,
        default_site_id=SITE_ID,
        default_actor="tester",
        max_aliases=15,
        max_alias_length=20,
        normalize_min_term_length=2,
        normalize_cache_ttl_s=60.0,
        normalize_cache_max=64,
        statement_timeout_ms=8000,
        lock_timeout_ms=3000,
    )


@pytest.fixture()
def app(settings: Settings, factory: sessionmaker[Session]):
    return create_app(settings=settings, session_factory=factory)


@pytest.fixture()
def client(app) -> Iterator[TestClient]:
    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture()
def headers() -> dict[str, str]:
    return {
        "X-Org-Id": str(ORG_ID),
        "X-Site-Id": str(SITE_ID),
        "X-Actor": "tester",
    }
