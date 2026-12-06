"""归一（normalize）：把 AI 抽取或搜索输入里的说法映射到标准标签。

对外只有一个函数：

    normalize(dictionary, text, session=db) -> MatchedTag | None

`dictionary` 接受 Dictionary 实例或 uuid；`text` 是任意短语；返回 `None` 表示没匹配上。
匹配顺序固定为「先精确、后包含」，同一层里最长者优先，长度相同且指向不同标签时
判定为歧义并返回 `None`（宁可让 AI 反问，也不要乱归一）。

性能：每次归一要读一次字典版本号（主键查询），只有版本变了才重新加载词条。
所以别处提交别名后，本进程下一次归一就能看到新别名，不需要重启。
"""

from __future__ import annotations

import threading
import time
import uuid
from dataclasses import dataclass
from typing import Iterable

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from ..config import Settings
from ..models import Dictionary, Tag, Term
from ..textutil import contains_term, fold


@dataclass(frozen=True)
class MatchedTag:
    """归一结果：标准标签本身 + 命中的那个说法，便于上游解释「为什么是它」。"""

    tag_id: uuid.UUID
    name: str
    matched_term: str
    match_kind: str  # 'name' | 'alias' | 'substring'
    dictionary_id: uuid.UUID

    def as_dict(self) -> dict[str, object]:
        return {
            "tag_id": self.tag_id,
            "name": self.name,
            "matched_term": self.matched_term,
            "match_kind": self.match_kind,
        }


@dataclass(frozen=True)
class TermRow:
    term_norm: str
    kind: str
    tag_id: uuid.UUID
    tag_name: str


@dataclass
class _Snapshot:
    version: int
    loaded_at: float
    terms: tuple[TermRow, ...]
    index: dict[str, TermRow]


_CACHE: dict[uuid.UUID, _Snapshot] = {}
_CACHE_LOCK = threading.Lock()


def clear_cache(dictionary_id: uuid.UUID | None = None) -> None:
    """测试与运维用：清空词典快照缓存。"""

    with _CACHE_LOCK:
        if dictionary_id is None:
            _CACHE.clear()
        else:
            _CACHE.pop(dictionary_id, None)


def _dictionary_id_of(dictionary: Dictionary | uuid.UUID | str) -> uuid.UUID:
    if isinstance(dictionary, Dictionary):
        return dictionary.id
    if isinstance(dictionary, uuid.UUID):
        return dictionary
    return uuid.UUID(str(dictionary))


def current_version(session: Session, dictionary_id: uuid.UUID) -> int:
    version = session.execute(
        select(Dictionary.aliases_version).where(
            Dictionary.id == dictionary_id,
            Dictionary.deleted_at.is_(None),
        )
    ).scalar_one_or_none()
    return int(version or 0)


def load_terms(session: Session, dictionary_id: uuid.UUID) -> tuple[TermRow, ...]:
    rows = session.execute(
        select(Term.term_norm, Term.kind, Term.tag_id, Tag.name)
        .join(Tag, Tag.id == Term.tag_id)
        .where(
            Term.dictionary_id == dictionary_id,
            Term.deleted_at.is_(None),
            Tag.deleted_at.is_(None),
        )
    ).all()
    return tuple(TermRow(term_norm=r[0], kind=r[1], tag_id=r[2], tag_name=r[3]) for r in rows)


def snapshot(
    session: Session,
    dictionary_id: uuid.UUID,
    *,
    settings: Settings,
    use_cache: bool = True,
) -> _Snapshot:
    version = current_version(session, dictionary_id)
    if use_cache:
        with _CACHE_LOCK:
            cached = _CACHE.get(dictionary_id)
        if (
            cached is not None
            and cached.version == version
            and (time.monotonic() - cached.loaded_at) < settings.normalize_cache_ttl_s
        ):
            return cached

    terms = load_terms(session, dictionary_id)
    index = {row.term_norm: row for row in terms}
    fresh = _Snapshot(version=version, loaded_at=time.monotonic(), terms=terms, index=index)
    if use_cache:
        with _CACHE_LOCK:
            if len(_CACHE) >= settings.normalize_cache_max and dictionary_id not in _CACHE:
                oldest = min(_CACHE, key=lambda key: _CACHE[key].loaded_at)
                _CACHE.pop(oldest, None)
            _CACHE[dictionary_id] = fresh
    return fresh


def _match(q: str, terms: Iterable[TermRow], *, min_length: int) -> TermRow | None:
    """在一组词条里找最长命中；同长度且指向不同标签时判定歧义，返回 None。"""

    best: TermRow | None = None
    ambiguous = False
    for row in terms:
        if len(row.term_norm) < min_length:
            continue
        if not contains_term(q, row.term_norm):
            continue
        if best is None or len(row.term_norm) > len(best.term_norm):
            best = row
            ambiguous = False
        elif len(row.term_norm) == len(best.term_norm) and row.tag_id != best.tag_id:
            ambiguous = True
    return None if ambiguous else best


def _to_matched(row: TermRow, *, dictionary_id: uuid.UUID, kind: str) -> MatchedTag:
    return MatchedTag(
        tag_id=row.tag_id,
        name=row.tag_name,
        matched_term=row.term_norm,
        match_kind=kind,
        dictionary_id=dictionary_id,
    )


def _snapshot_from_terms(terms: Iterable[TermRow]) -> _Snapshot:
    """不查库的用法：把调用方已经拿到的词条直接喂进来（离线批处理、单测）。

    这样 `normalize(dict, text)` 在批量口径下可以完全脱离数据库与缓存，
    适合把一天的 AI 抽取结果放进一次 Spark/批处理任务里归一。
    """

    rows = tuple(terms)
    return _Snapshot(
        version=0,
        loaded_at=time.monotonic(),
        terms=rows,
        index={row.term_norm: row for row in rows},
    )


def normalize(
    dictionary: Dictionary | uuid.UUID | str,
    text: str | None,
    *,
    session: Session | None = None,
    terms: Iterable[TermRow] | None = None,
    settings: Settings | None = None,
    use_cache: bool = True,
) -> MatchedTag | None:
    """`normalize(dict, text)`：返回匹配到的标准标签，匹配不上返回 None。

    参数：
      dictionary  字典实例或 UUID（别名冲突与匹配都限定在同一字典内）
      text        待归一文本，可以是一整段抽取结果，如「场地出租（含会议室）」
      session     可选：SQLAlchemy 会话；传了才会读库并走版本化缓存
      terms       可选：调用方自带词条，离线批处理时用（与 session 二选一）
      settings    可选配置；不传则用默认值（不经环境变量）

    日常在线调用只需 `normalize(dict_id, text, session=db)`；
    批量离线场景 `normalize(dict_id, text, terms=rows)` 完全不碰数据库。
    """

    settings = settings or Settings()
    dictionary_id = _dictionary_id_of(dictionary)
    q = fold(text)
    if not q:
        return None
    if session is None and terms is None:
        raise ValueError("normalize 需要 session 或 terms 之一，二者都为空无法取词条")

    snap = (
        _snapshot_from_terms(terms)
        if terms is not None
        else snapshot(session, dictionary_id, settings=settings, use_cache=use_cache)
    )

    exact = snap.index.get(q)
    if exact is not None:
        return _to_matched(exact, dictionary_id=dictionary_id, kind=exact.kind)

    hit = _match(q, snap.terms, min_length=settings.normalize_min_term_length)
    if hit is None:
        return None
    return _to_matched(hit, dictionary_id=dictionary_id, kind="substring")


def normalize_many(
    dictionary: Dictionary | uuid.UUID | str,
    texts: Iterable[str | None],
    *,
    session: Session,
    settings: Settings | None = None,
    use_cache: bool = True,
) -> list[MatchedTag | None]:
    """批量归一：一次加载快照，给 AI 抽取结果整批兜底时用。"""

    settings = settings or Settings()
    dictionary_id = _dictionary_id_of(dictionary)
    snap = snapshot(session, dictionary_id, settings=settings, use_cache=use_cache)
    results: list[MatchedTag | None] = []
    for text in texts:
        q = fold(text)
        if not q:
            results.append(None)
            continue
        exact = snap.index.get(q)
        if exact is not None:
            results.append(_to_matched(exact, dictionary_id=dictionary_id, kind=exact.kind))
            continue
        hit = _match(q, snap.terms, min_length=settings.normalize_min_term_length)
        results.append(
            None
            if hit is None
            else _to_matched(hit, dictionary_id=dictionary_id, kind="substring")
        )
    return results


def bump_version(
    session: Session,
    dictionary_id: uuid.UUID,
    *,
    org_id: uuid.UUID,
    actor: str,
    commit: bool = True,
) -> int:
    """别名/词条变更后 +1，让所有进程的归一快照在下一跳失效。"""

    session.execute(
        update(Dictionary)
        .where(Dictionary.id == dictionary_id, Dictionary.org_id == org_id)
        .values(aliases_version=Dictionary.aliases_version + 1)
    )
    if commit:
        session.commit()
    version = current_version(session, dictionary_id)
    clear_cache(dictionary_id)
    return version
