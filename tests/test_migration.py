"""迁移与数据库约束：迁移可升可降，唯一约束真的在数据库上。"""

from __future__ import annotations

import uuid

import psycopg
import pytest
from alembic import command
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from tests.conftest import PG, alembic_config, MIGRATION_URL
from tests.helpers import make_dictionary, make_tag


def _tables(url: str) -> set[str]:
    name = url.rsplit("/", 1)[-1]
    with psycopg.connect(dbname=name, **PG) as conn, conn.cursor() as cur:
        cur.execute(
            "SELECT table_name FROM information_schema.tables WHERE table_schema = 'public'"
        )
        return {row[0] for row in cur.fetchall()}


def test_migration_upgrade_and_downgrade(migration_url):
    config = alembic_config(migration_url)

    command.upgrade(config, "head")
    tables = _tables(migration_url)
    assert {
        "taxonomy_dictionary",
        "taxonomy_tag",
        "taxonomy_tag_alias",
        "taxonomy_term",
    } <= tables

    command.downgrade(config, "base")
    assert _tables(migration_url) & {
        "taxonomy_dictionary",
        "taxonomy_tag",
        "taxonomy_tag_alias",
        "taxonomy_term",
    } == set()

    command.upgrade(config, "head")
    assert "taxonomy_term" in _tables(migration_url)


def test_term_unique_index_is_partial_on_live_rows(migration_url):
    config = alembic_config(migration_url)
    command.upgrade(config, "head")

    with psycopg.connect(dbname=MIGRATION_URL.rsplit("/", 1)[-1], **PG) as conn:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT indexdef FROM pg_indexes WHERE indexname = 'uq_term_dictionary_norm'"
            )
            rows = cur.fetchall()
    assert len(rows) == 1
    definition = rows[0][0]
    assert "UNIQUE INDEX" in definition
    assert "deleted_at IS NULL" in definition


def test_database_rejects_duplicate_term_even_without_service(engine, session):
    """绕过服务层直接插两条同名词条，数据库必须拒绝：证明兜底不是应用层的假象。"""

    dictionary = make_dictionary(session)
    tag = make_tag(session, dictionary, "场地租赁")

    with pytest.raises(IntegrityError):
        with engine.begin() as conn:
            conn.execute(
                text(
                    "INSERT INTO taxonomy_term "
                    "(id, org_id, site_id, dictionary_id, tag_id, term_norm, kind,"
                    " created_at, created_by, updated_at, updated_by) "
                    "VALUES (:id, :org, :site, :dict, :tag, '场地租赁', 'alias', now(),"
                    " 'tester', now(), 'tester')"
                ),
                {
                    "id": uuid.uuid4(),
                    "org": dictionary.org_id,
                    "site": dictionary.site_id,
                    "dict": dictionary.id,
                    "tag": tag.id,
                },
            )


def test_alias_replacement_keeps_history_rows(engine, session, client, headers):
    from sqlalchemy import func, select

    from app.models import TagAlias

    dictionary = make_dictionary(session)
    tag = make_tag(session, dictionary, "场地租赁")
    response = client.put(
        f"/api/taxonomy/tags/{tag.id}/aliases",
        json={"aliases": ["场地出租", "会议室租赁"]},
        headers=headers,
    )
    assert response.status_code == 200
    client.put(
        f"/api/taxonomy/tags/{tag.id}/aliases",
        json={"aliases": ["工位出租"]},
        headers=headers,
    )

    session.expire_all()
    total = session.execute(
        select(func.count()).select_from(TagAlias).where(TagAlias.tag_id == tag.id)
    ).scalar_one()
    assert total == 3  # 2 条被软删 + 1 条生效
