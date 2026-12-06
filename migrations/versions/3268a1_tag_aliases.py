"""tag aliases + term index (S2-TAX-012)

Revision ID: 3268a1
Revises:
Create Date: 2026-12-06

四张表：字典、标签、标签别名、词条索引。
词条索引 `taxonomy_term` 上的部分唯一索引 `uq_term_dictionary_norm`
(WHERE deleted_at IS NULL) 是「同一字典内别名不得与其他标签名称/别名重复」的数据库兜底。
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "3268a1"
down_revision = None
branch_labels = None
depends_on = None

UUID = postgresql.UUID(as_uuid=True)
NOW = sa.text("now()")


def upgrade() -> None:
    op.create_table(
        "taxonomy_dictionary",
        sa.Column("id", UUID, primary_key=True),
        sa.Column("org_id", UUID, nullable=False),
        sa.Column("site_id", UUID, nullable=False),
        sa.Column("code", sa.String(64), nullable=False),
        sa.Column("name", sa.String(128), nullable=False),
        sa.Column("aliases_version", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=NOW),
        sa.Column("created_by", sa.String(64), nullable=False, server_default=sa.text("'system'")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=NOW),
        sa.Column("updated_by", sa.String(64), nullable=False, server_default=sa.text("'system'")),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("deleted_by", sa.String(64), nullable=True),
    )
    op.create_index(
        "uq_dictionary_org_code",
        "taxonomy_dictionary",
        ["org_id", "code"],
        unique=True,
        postgresql_where=sa.text("deleted_at IS NULL"),
    )
    op.create_index("ix_dictionary_org", "taxonomy_dictionary", ["org_id"])

    op.create_table(
        "taxonomy_tag",
        sa.Column("id", UUID, primary_key=True),
        sa.Column("org_id", UUID, nullable=False),
        sa.Column("site_id", UUID, nullable=False),
        sa.Column(
            "dictionary_id",
            UUID,
            sa.ForeignKey("taxonomy_dictionary.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("name", sa.String(128), nullable=False),
        sa.Column("name_norm", sa.String(128), nullable=False),
        sa.Column("status", sa.String(16), nullable=False, server_default=sa.text("'active'")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=NOW),
        sa.Column("created_by", sa.String(64), nullable=False, server_default=sa.text("'system'")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=NOW),
        sa.Column("updated_by", sa.String(64), nullable=False, server_default=sa.text("'system'")),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("deleted_by", sa.String(64), nullable=True),
        sa.CheckConstraint("status IN ('active', 'deprecated')", name="ck_tag_status"),
    )
    op.create_index(
        "uq_tag_dictionary_name_norm",
        "taxonomy_tag",
        ["dictionary_id", "name_norm"],
        unique=True,
        postgresql_where=sa.text("deleted_at IS NULL"),
    )
    op.create_index("ix_tag_dictionary", "taxonomy_tag", ["dictionary_id"])
    op.create_index("ix_tag_org", "taxonomy_tag", ["org_id"])

    op.create_table(
        "taxonomy_tag_alias",
        sa.Column("id", UUID, primary_key=True),
        sa.Column("org_id", UUID, nullable=False),
        sa.Column("site_id", UUID, nullable=False),
        sa.Column(
            "dictionary_id",
            UUID,
            sa.ForeignKey("taxonomy_dictionary.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column(
            "tag_id",
            UUID,
            sa.ForeignKey("taxonomy_tag.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("alias", sa.String(64), nullable=False),
        sa.Column("alias_norm", sa.String(64), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=NOW),
        sa.Column("created_by", sa.String(64), nullable=False, server_default=sa.text("'system'")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=NOW),
        sa.Column("updated_by", sa.String(64), nullable=False, server_default=sa.text("'system'")),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("deleted_by", sa.String(64), nullable=True),
        sa.CheckConstraint("position >= 0", name="ck_alias_position"),
    )
    op.create_index(
        "uq_alias_tag_norm",
        "taxonomy_tag_alias",
        ["tag_id", "alias_norm"],
        unique=True,
        postgresql_where=sa.text("deleted_at IS NULL"),
    )
    op.create_index(
        "ix_alias_tag_active",
        "taxonomy_tag_alias",
        ["tag_id", "position"],
        postgresql_where=sa.text("deleted_at IS NULL"),
    )
    op.create_index("ix_alias_dictionary", "taxonomy_tag_alias", ["dictionary_id"])

    op.create_table(
        "taxonomy_term",
        sa.Column("id", UUID, primary_key=True),
        sa.Column("org_id", UUID, nullable=False),
        sa.Column("site_id", UUID, nullable=False),
        sa.Column(
            "dictionary_id",
            UUID,
            sa.ForeignKey("taxonomy_dictionary.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column(
            "tag_id",
            UUID,
            sa.ForeignKey("taxonomy_tag.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("term_norm", sa.String(128), nullable=False),
        sa.Column("kind", sa.String(16), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=NOW),
        sa.Column("created_by", sa.String(64), nullable=False, server_default=sa.text("'system'")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=NOW),
        sa.Column("updated_by", sa.String(64), nullable=False, server_default=sa.text("'system'")),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("deleted_by", sa.String(64), nullable=True),
        sa.CheckConstraint("kind IN ('name', 'alias')", name="ck_term_kind"),
    )
    op.create_index(
        "uq_term_dictionary_norm",
        "taxonomy_term",
        ["dictionary_id", "term_norm"],
        unique=True,
        postgresql_where=sa.text("deleted_at IS NULL"),
    )
    op.create_index("ix_term_tag", "taxonomy_term", ["dictionary_id", "tag_id"])


def downgrade() -> None:
    op.drop_table("taxonomy_term")
    op.drop_table("taxonomy_tag_alias")
    op.drop_table("taxonomy_tag")
    op.drop_table("taxonomy_dictionary")
