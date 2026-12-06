"""字典与标签中心的数据模型（本单：别名 / 同义词管理）。

平台统一约定落到本模块：
  * 每张业务表都有 id(UUID)、org_id、site_id、created_at、created_by、updated_at、deleted_at；
  * 删除一律软删（只置 deleted_at），查询一律带 `deleted_at IS NULL`；
  * 时间用带时区的 UTC。

本单的关键设计是 `taxonomy_term` 这张「词条索引表」：
标签名和别名都会被登记成一条 term（kind=name / kind=alias），
并对 `(dictionary_id, term_norm)` 建部分唯一索引（仅未删除行）。
这样「同一字典内别名不能与其他标签的名称或别名重复」不只靠应用层查重，
而是数据库层面也拒绝——两个人同时提交互相冲突的别名时，必然有一方拿到 409，
不会出现两边都写进去的脏数据。
"""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Uuid,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from .db import Base, new_id, utcnow


class TimestampMixin:
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )
    created_by: Mapped[str] = mapped_column(String(64), nullable=False, default="system")
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow
    )
    updated_by: Mapped[str] = mapped_column(String(64), nullable=False, default="system")
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    deleted_by: Mapped[str | None] = mapped_column(String(64), nullable=True)


class Dictionary(TimestampMixin, Base):
    """字典：标签与别名的归属容器，也是别名冲突检查的作用域。"""

    __tablename__ = "taxonomy_dictionary"
    __table_args__ = (
        Index(
            "uq_dictionary_org_code",
            "org_id",
            "code",
            unique=True,
            postgresql_where=text("deleted_at IS NULL"),
        ),
        Index("ix_dictionary_org", "org_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=new_id)
    org_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    site_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    code: Mapped[str] = mapped_column(String(64), nullable=False)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    # 别名版本号：每次覆盖式写入 +1。归一函数用它做缓存键，天然不会读到旧快照。
    aliases_version: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )


class Tag(TimestampMixin, Base):
    """标准标签。name 是「标准名」，别名是对它的补充说法。"""

    __tablename__ = "taxonomy_tag"
    __table_args__ = (
        Index(
            "uq_tag_dictionary_name_norm",
            "dictionary_id",
            "name_norm",
            unique=True,
            postgresql_where=text("deleted_at IS NULL"),
        ),
        Index("ix_tag_dictionary", "dictionary_id"),
        Index("ix_tag_org", "org_id"),
        CheckConstraint("status IN ('active', 'deprecated')", name="ck_tag_status"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=new_id)
    org_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    site_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    dictionary_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("taxonomy_dictionary.id", ondelete="RESTRICT"), nullable=False
    )
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    name_norm: Mapped[str] = mapped_column(String(128), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="active")


class TagAlias(TimestampMixin, Base):
    """标签别名。position 保留提交顺序，PUT 覆盖式更新时整组重建。"""

    __tablename__ = "taxonomy_tag_alias"
    __table_args__ = (
        Index(
            "uq_alias_tag_norm",
            "tag_id",
            "alias_norm",
            unique=True,
            postgresql_where=text("deleted_at IS NULL"),
        ),
        Index(
            "ix_alias_tag_active",
            "tag_id",
            "position",
            postgresql_where=text("deleted_at IS NULL"),
        ),
        Index("ix_alias_dictionary", "dictionary_id"),
        CheckConstraint("position >= 0", name="ck_alias_position"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=new_id)
    org_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    site_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    dictionary_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("taxonomy_dictionary.id", ondelete="RESTRICT"), nullable=False
    )
    tag_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("taxonomy_tag.id", ondelete="RESTRICT"), nullable=False
    )
    alias: Mapped[str] = mapped_column(String(64), nullable=False)
    alias_norm: Mapped[str] = mapped_column(String(64), nullable=False)
    position: Mapped[int] = mapped_column(Integer, nullable=False, default=0)


class Term(TimestampMixin, Base):
    """词条索引：标签名与别名的统一唯一性登记表。

    维护规则：
      * 建标签 → 插一条 kind='name'；
      * 覆盖式写别名 → 先软删该标签旧的 kind='alias' 行，再整组插入；
      * 软删标签 → 连同它的 name / alias 行一起软删。

    唯一索引 `uq_term_dictionary_norm` 只约束未删除行，
    所以「撤掉别名后，同一个词可以给别的标签用」是自然成立的。
    """

    __tablename__ = "taxonomy_term"
    __table_args__ = (
        Index(
            "uq_term_dictionary_norm",
            "dictionary_id",
            "term_norm",
            unique=True,
            postgresql_where=text("deleted_at IS NULL"),
        ),
        Index("ix_term_tag", "dictionary_id", "tag_id"),
        CheckConstraint("kind IN ('name', 'alias')", name="ck_term_kind"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=new_id)
    org_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    site_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    dictionary_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("taxonomy_dictionary.id", ondelete="RESTRICT"), nullable=False
    )
    tag_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("taxonomy_tag.id", ondelete="RESTRICT"), nullable=False
    )
    term_norm: Mapped[str] = mapped_column(String(128), nullable=False)
    kind: Mapped[str] = mapped_column(String(16), nullable=False)
