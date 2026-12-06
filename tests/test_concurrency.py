"""并发：两个人同时给不同标签登记同一个别名，必须只有一个成功。

这里用真线程 + 真连接池 + 真 PostgreSQL，不 mock 锁：
服务先锁字典行（同一个加锁顺序），数据库上还有部分唯一索引兜底，
所以要么在应用层检查时看到冲突，要么在提交时撞唯一索引——
两条路径最终都返回 409，库里只会有一份生效别名。
"""

from __future__ import annotations

import threading
from concurrent.futures import ThreadPoolExecutor

from sqlalchemy import func, select

from app.errors import ApiError
from app.models import Term
from app.services import aliases as alias_service
from tests.conftest import ORG_ID, SITE_ID
from tests.helpers import make_dictionary, make_tag


def _run_concurrently(factory, settings, jobs):
    barrier = threading.Barrier(len(jobs), timeout=20)

    def worker(tag_id, aliases):
        db = factory()
        try:
            barrier.wait(timeout=20)
            state = alias_service.set_aliases(
                db,
                settings=settings,
                org_id=ORG_ID,
                site_id=SITE_ID,
                actor="tester",
                tag_id=tag_id,
                raw_aliases=aliases,
            )
            return ("ok", list(state.aliases))
        except ApiError as exc:
            return ("err", exc.status_code, exc.code)
        finally:
            db.close()

    with ThreadPoolExecutor(max_workers=len(jobs)) as pool:
        futures = [pool.submit(worker, tag_id, aliases) for tag_id, aliases in jobs]
        return [future.result(timeout=60) for future in futures]


def test_concurrent_conflicting_alias_only_one_wins(session, factory, settings):
    dictionary = make_dictionary(session)
    first = make_tag(session, dictionary, "场地租赁")
    second = make_tag(session, dictionary, "活动场地")

    results = _run_concurrently(
        factory,
        settings,
        [(first.id, ["路演厅"]), (second.id, ["路演厅"])],
    )

    winners = [r for r in results if r[0] == "ok"]
    losers = [r for r in results if r[0] == "err"]
    assert len(winners) == 1, results
    assert len(losers) == 1, results
    assert losers[0][1] == 409
    assert losers[0][2] == "alias_conflict"

    session.expire_all()
    active_terms = session.execute(
        select(func.count())
        .select_from(Term)
        .where(Term.term_norm == "路演厅", Term.deleted_at.is_(None))
    ).scalar_one()
    assert active_terms == 1


def test_concurrent_identical_writes_are_idempotent(session, factory, settings):
    dictionary = make_dictionary(session)
    tag = make_tag(session, dictionary, "场地租赁")
    payload = ["场地出租", "会议室租赁"]

    results = _run_concurrently(
        factory,
        settings,
        [(tag.id, payload), (tag.id, payload)],
    )

    assert all(r[0] == "ok" for r in results), results
    assert all(r[1] == payload for r in results)

    session.expire_all()
    from app.models import TagAlias

    active_aliases = session.execute(
        select(func.count())
        .select_from(TagAlias)
        .where(TagAlias.tag_id == tag.id, TagAlias.deleted_at.is_(None))
    ).scalar_one()
    assert active_aliases == len(payload)


def test_concurrent_writes_to_different_tags_do_not_deadlock(session, factory, settings):
    dictionary = make_dictionary(session)
    tags = [make_tag(session, dictionary, f"标签{i}") for i in range(4)]

    jobs = [(tag.id, [f"别称{i}"]) for i, tag in enumerate(tags)]
    results = _run_concurrently(factory, settings, jobs)

    assert all(r[0] == "ok" for r in results), results
    session.expire_all()
    active_terms = session.execute(
        select(func.count())
        .select_from(Term)
        .where(Term.dictionary_id == dictionary.id, Term.deleted_at.is_(None))
    ).scalar_one()
    # 4 条标签名 + 4 条别名
    assert active_terms == 8
