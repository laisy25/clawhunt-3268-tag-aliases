"""字典与标签的基础读写（本单只需要「能建、能查、能搜」，不做完整 CRUD 后台）。"""

from __future__ import annotations

import uuid

from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..db import utcnow
from ..errors import conflict, not_found
from ..models import Dictionary, Tag, TagAlias, Term
from ..textutil import display, fold
from . import normalize as normalize_service


def create_dictionary(
    session: Session,
    *,
    org_id: uuid.UUID,
    site_id: uuid.UUID,
    actor: str,
    code: str,
    name: str,
) -> Dictionary:
    row = Dictionary(
        org_id=org_id,
        site_id=site_id,
        code=display(code),
        name=display(name),
        aliases_version=0,
        created_by=actor,
        updated_by=actor,
    )
    session.add(row)
    try:
        session.commit()
    except IntegrityError as exc:  # pragma: no cover - 唯一索引兜底
        session.rollback()
        raise conflict(
            "dictionary_code_conflict",
            "同一租户下字典编码已存在",
            code=code,
        ) from exc
    return row


def get_dictionary(session: Session, *, org_id: uuid.UUID, dictionary_id: uuid.UUID) -> Dictionary:
    row = session.execute(
        select(Dictionary).where(
            Dictionary.id == dictionary_id,
            Dictionary.deleted_at.is_(None),
        )
    ).scalar_one_or_none()
    if row is None or row.org_id != org_id:
        raise not_found("dictionary_not_found", "字典不存在或已删除", dictionary_id=str(dictionary_id))
    return row


def create_tag(
    session: Session,
    *,
    org_id: uuid.UUID,
    site_id: uuid.UUID,
    actor: str,
    dictionary_id: uuid.UUID,
    name: str,
) -> Tag:
    """建标签：标签行 + 一条 kind='name' 的词条索引，同事务提交。"""

    dictionary = get_dictionary(session, org_id=org_id, dictionary_id=dictionary_id)
    name_display = display(name)
    name_norm = fold(name_display)
    if not name_norm:
        raise conflict("tag_name_invalid", "标签名称不能为空", name=name)

    tag = Tag(
        org_id=org_id,
        site_id=site_id,
        dictionary_id=dictionary.id,
        name=name_display,
        name_norm=name_norm,
        status="active",
        created_by=actor,
        updated_by=actor,
    )
    session.add(tag)
    try:
        session.flush()
        session.add(
            Term(
                org_id=org_id,
                site_id=site_id,
                dictionary_id=dictionary.id,
                tag_id=tag.id,
                term_norm=name_norm,
                kind="name",
                created_by=actor,
                updated_by=actor,
            )
        )
        session.commit()
    except IntegrityError as exc:
        session.rollback()
        conflict_row = session.execute(
            select(Tag.name)
            .join(Term, Term.tag_id == Tag.id)
            .where(
                Term.dictionary_id == dictionary.id,
                Term.term_norm == name_norm,
                Term.deleted_at.is_(None),
            )
        ).scalar_one_or_none()
        raise conflict(
            "tag_name_conflict",
            "同一字典内已存在同名标签或占用该词的别名",
            name=name_display,
            conflict_tag_name=conflict_row,
        ) from exc
    return tag


def get_tag(session: Session, *, org_id: uuid.UUID, tag_id: uuid.UUID) -> Tag:
    row = session.execute(
        select(Tag).where(Tag.id == tag_id, Tag.deleted_at.is_(None))
    ).scalar_one_or_none()
    if row is None or row.org_id != org_id:
        raise not_found("tag_not_found", "标签不存在或已删除", tag_id=str(tag_id))
    return row


def alias_texts(session: Session, *, tag_id: uuid.UUID) -> list[str]:
    rows = session.execute(
        select(TagAlias.alias)
        .where(TagAlias.tag_id == tag_id, TagAlias.deleted_at.is_(None))
        .order_by(TagAlias.position, TagAlias.created_at)
    ).scalars()
    return list(rows)


def search_tags(
    session: Session,
    *,
    org_id: uuid.UUID,
    dictionary_id: uuid.UUID,
    query: str,
    limit: int = 50,
) -> list[Tag]:
    """按标准名或别名搜索。别名参与搜索是本单「别名用于搜索」的落点。

    用 ILIKE 并对 `% _ \\` 转义；中文不做分词也不依赖 pg_trgm，
    因为 ctype=C 的实例上 pg_trgm 不产出汉字 trigram，装了也用不上。
    """

    stmt = select(Tag).where(
        Tag.org_id == org_id,
        Tag.dictionary_id == dictionary_id,
        Tag.deleted_at.is_(None),
    )
    needle = fold(query)
    if needle:
        escaped = needle.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        pattern = f"%{escaped}%"
        alias_hit = (
            select(TagAlias.tag_id)
            .where(
                TagAlias.tag_id == Tag.id,
                TagAlias.deleted_at.is_(None),
                TagAlias.alias_norm.ilike(pattern, escape="\\"),
            )
            .exists()
        )
        stmt = stmt.where(
            or_(Tag.name_norm.ilike(pattern, escape="\\"), alias_hit)
        )
    stmt = stmt.order_by(func.lower(Tag.name)).limit(max(1, min(limit, 200)))
    return list(session.execute(stmt).scalars())


def soft_delete_tag(
    session: Session, *, org_id: uuid.UUID, actor: str, tag_id: uuid.UUID
) -> None:
    """软删标签：标签、它的别名、它的词条索引一起置 deleted_at。"""

    tag = get_tag(session, org_id=org_id, tag_id=tag_id)
    now = utcnow()
    session.execute(
        TagAlias.__table__.update()
        .where(TagAlias.tag_id == tag.id, TagAlias.deleted_at.is_(None))
        .values(deleted_at=now, deleted_by=actor, updated_at=now, updated_by=actor)
    )
    session.execute(
        Term.__table__.update()
        .where(Term.tag_id == tag.id, Term.deleted_at.is_(None))
        .values(deleted_at=now, deleted_by=actor, updated_at=now, updated_by=actor)
    )
    tag.deleted_at = now
    tag.deleted_by = actor
    tag.updated_at = now
    tag.updated_by = actor
    session.commit()
    # 词条变了，该字典的归一快照必须立刻作废（版本号是缓存键的一部分）
    normalize_service.bump_version(session, tag.dictionary_id, org_id=org_id, actor=actor)
