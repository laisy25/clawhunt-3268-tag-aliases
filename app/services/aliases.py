"""别名管理：`PUT /api/taxonomy/tags/{id}/aliases` 的服务层。

语义是「覆盖式」：请求里的列表就是标签的全部别名，没出现在列表里的旧别名会被软删。
重复提交同一份列表结果不变（幂等），不会产生重复行。

校验顺序（与错误码一一对应）：
  1. 数量 > 15            → 422 too_many_aliases
  2. 去空白后为空          → 422 empty_alias
  3. 单个别名 > 20 字      → 422 alias_too_long
  4. 同一请求内重复        → 422 duplicate_alias_in_payload
  5. 与本标签标准名相同的别名直接丢弃（既不报错也不占额度）
  6. 与本字典内其他标签的名称/别名冲突 → 409 alias_conflict

并发：先 `SELECT ... FOR UPDATE` 锁字典行，再锁标签行（全库只有这一个加锁顺序，不会死锁）。
即使两个进程同时写不同标签的同一别名，数据库上的 `uq_term_dictionary_norm` 部分唯一索引
也会让后提交的那个失败，服务捕获后回滚并返回 409，而不是让两份别名同时生效。
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass

from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..config import Settings
from ..db import utcnow
from ..errors import conflict, not_found, unprocessable
from ..models import Dictionary, Tag, TagAlias, Term
from ..textutil import char_length, display, fold
from . import normalize as normalize_service


@dataclass
class AliasState:
    tag_id: uuid.UUID
    dictionary_id: uuid.UUID
    aliases: list[str]
    aliases_version: int
    updated_at: object


def _lock_dictionary(session: Session, *, org_id: uuid.UUID, dictionary_id: uuid.UUID) -> Dictionary:
    row = session.execute(
        select(Dictionary)
        .where(
            Dictionary.id == dictionary_id,
            Dictionary.deleted_at.is_(None),
        )
        .with_for_update()
    ).scalar_one_or_none()
    if row is None or row.org_id != org_id:
        raise not_found("dictionary_not_found", "字典不存在或已删除", dictionary_id=str(dictionary_id))
    return row


def _lock_tag(session: Session, *, org_id: uuid.UUID, tag_id: uuid.UUID) -> Tag:
    row = session.execute(
        select(Tag)
        .where(Tag.id == tag_id, Tag.deleted_at.is_(None))
        .with_for_update()
    ).scalar_one_or_none()
    if row is None or row.org_id != org_id:
        raise not_found("tag_not_found", "标签不存在或已删除", tag_id=str(tag_id))
    return row


def validate_aliases(
    raw_aliases: list[str],
    *,
    tag_name_norm: str,
    settings: Settings,
) -> list[tuple[str, str]]:
    """校验并返回 [(可读形式, 折叠形式), ...]，已保序去重、已剔掉与标准名相同的项。"""

    if len(raw_aliases) > settings.max_aliases:
        raise unprocessable(
            "too_many_aliases",
            f"同一标签最多 {settings.max_aliases} 个别名",
            max_aliases=settings.max_aliases,
            received=len(raw_aliases),
        )

    cleaned: list[tuple[str, str]] = []
    seen: dict[str, str] = {}
    for index, raw in enumerate(raw_aliases):
        text = display(raw)
        norm = fold(raw)
        if not norm:
            raise unprocessable(
                "empty_alias",
                f"第 {index + 1} 个别名为空",
                index=index,
            )
        if char_length(text) > settings.max_alias_length:
            raise unprocessable(
                "alias_too_long",
                f"第 {index + 1} 个别名超过 {settings.max_alias_length} 字",
                index=index,
                alias=text,
                max_length=settings.max_alias_length,
                length=char_length(text),
            )
        if norm in seen:
            raise unprocessable(
                "duplicate_alias_in_payload",
                f"第 {index + 1} 个别名与第 {list(seen).index(norm) + 1} 个重复",
                index=index,
                alias=text,
                duplicate_of=seen[norm],
            )
        seen[norm] = text
        if norm == tag_name_norm:
            # 别名和自己的标准名相同没有意义，静默丢弃
            continue
        cleaned.append((text, norm))
    return cleaned


def _find_conflicts(
    session: Session,
    *,
    dictionary_id: uuid.UUID,
    tag_id: uuid.UUID,
    norms: list[str],
) -> list[dict[str, object]]:
    """找出被别的标签占用的词（标签名或别名）。"""

    if not norms:
        return []
    rows = session.execute(
        select(Term.term_norm, Term.kind, Tag.id, Tag.name)
        .join(Tag, Tag.id == Term.tag_id)
        .where(
            Term.dictionary_id == dictionary_id,
            Term.term_norm.in_(norms),
            Term.tag_id != tag_id,
            Term.deleted_at.is_(None),
            Tag.deleted_at.is_(None),
        )
    ).all()
    return [
        {
            "alias": norm,
            "conflict_kind": kind,  # 'name' 表示撞了别人的标准名
            "conflict_tag_id": str(other_tag_id),
            "conflict_tag_name": other_name,
        }
        for norm, kind, other_tag_id, other_name in rows
    ]


def _state(session: Session, *, tag: Tag, version: int) -> AliasState:
    from .tags import alias_texts

    return AliasState(
        tag_id=tag.id,
        dictionary_id=tag.dictionary_id,
        aliases=alias_texts(session, tag_id=tag.id),
        aliases_version=version,
        updated_at=tag.updated_at,
    )


def set_aliases(
    session: Session,
    *,
    settings: Settings,
    org_id: uuid.UUID,
    site_id: uuid.UUID,
    actor: str,
    tag_id: uuid.UUID,
    raw_aliases: list[str],
) -> AliasState:
    # 先不带锁读一次拿 dictionary_id，再按「字典→标签」的固定顺序加锁。
    peek = session.execute(
        select(Tag.dictionary_id, Tag.org_id).where(
            Tag.id == tag_id, Tag.deleted_at.is_(None)
        )
    ).one_or_none()
    if peek is None or peek.org_id != org_id:
        raise not_found("tag_not_found", "标签不存在或已删除", tag_id=str(tag_id))

    dictionary = _lock_dictionary(session, org_id=org_id, dictionary_id=peek.dictionary_id)
    tag = _lock_tag(session, org_id=org_id, tag_id=tag_id)

    cleaned = validate_aliases(
        raw_aliases, tag_name_norm=tag.name_norm, settings=settings
    )
    norms = [norm for _, norm in cleaned]

    conflicts = _find_conflicts(
        session, dictionary_id=dictionary.id, tag_id=tag.id, norms=norms
    )
    if conflicts:
        session.rollback()
        raise conflict(
            "alias_conflict",
            "别名与本字典内其他标签的名称或别名重复",
            conflicts=conflicts,
        )

    now = utcnow()
    # 覆盖式更新：旧别名与旧词条整体软删，再按请求顺序插入新的一组。
    session.execute(
        update(TagAlias)
        .where(TagAlias.tag_id == tag.id, TagAlias.deleted_at.is_(None))
        .values(deleted_at=now, deleted_by=actor, updated_at=now, updated_by=actor)
    )
    session.execute(
        update(Term)
        .where(
            Term.tag_id == tag.id,
            Term.kind == "alias",
            Term.deleted_at.is_(None),
        )
        .values(deleted_at=now, deleted_by=actor, updated_at=now, updated_by=actor)
    )
    session.flush()

    for position, (text, norm) in enumerate(cleaned):
        session.add(
            TagAlias(
                org_id=org_id,
                site_id=site_id,
                dictionary_id=dictionary.id,
                tag_id=tag.id,
                alias=text,
                alias_norm=norm,
                position=position,
                created_by=actor,
                updated_by=actor,
            )
        )
        session.add(
            Term(
                org_id=org_id,
                site_id=site_id,
                dictionary_id=dictionary.id,
                tag_id=tag.id,
                term_norm=norm,
                kind="alias",
                created_by=actor,
                updated_by=actor,
            )
        )

    tag.updated_at = now
    tag.updated_by = actor
    dictionary.aliases_version = dictionary.aliases_version + 1
    version = dictionary.aliases_version
    session.flush()

    try:
        session.commit()
    except IntegrityError:
        # 并发下唯一索引先于应用层检查生效：回滚后重新查一次冲突明细，给前端可读的 409。
        session.rollback()
        conflicts = _find_conflicts(
            session, dictionary_id=dictionary.id, tag_id=tag.id, norms=norms
        )
        raise conflict(
            "alias_conflict",
            "别名与并发提交的其他标签名称或别名重复",
            conflicts=conflicts,
        ) from None

    normalize_service.clear_cache(dictionary.id)
    return _state(session, tag=tag, version=version)


def get_state(
    session: Session, *, org_id: uuid.UUID, tag_id: uuid.UUID
) -> AliasState:
    from .tags import get_tag

    tag = get_tag(session, org_id=org_id, tag_id=tag_id)
    version = normalize_service.current_version(session, tag.dictionary_id)
    return _state(session, tag=tag, version=version)
