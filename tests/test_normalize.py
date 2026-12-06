"""归一函数 normalize(dict, text)：别名/标准名 → 标准标签，匹配不上返回 None。"""

from __future__ import annotations

import uuid

import pytest

from app.services import normalize as normalize_service
from app.services import tags as tag_service
from tests.conftest import ORG_ID
from tests.helpers import make_dictionary, make_tag, put_aliases


@pytest.fixture()
def fixture_data(client, session, headers):
    dictionary = make_dictionary(session)
    space = make_tag(session, dictionary, "场地租赁")
    policy = make_tag(session, dictionary, "政策申报")
    put_aliases(client, space.id, ["场地出租", "会议室租赁"], headers)
    put_aliases(client, policy.id, ["项目申报"], headers)
    return dictionary, space, policy


def test_normalize_maps_alias_to_standard_tag(client, session, fixture_data):
    dictionary, space, _ = fixture_data

    matched = normalize_service.normalize(dictionary.id, "场地出租", session=session)

    assert matched is not None
    assert matched.name == "场地租赁"
    assert matched.tag_id == space.id
    assert matched.match_kind == "alias"
    assert matched.matched_term == "场地出租"


def test_normalize_maps_standard_name(client, session, fixture_data):
    dictionary, space, _ = fixture_data

    matched = normalize_service.normalize(dictionary.id, "场地租赁", session=session)

    assert matched is not None
    assert matched.tag_id == space.id
    assert matched.match_kind == "name"


def test_normalize_finds_alias_inside_extracted_phrase(client, session, fixture_data):
    dictionary, space, _ = fixture_data

    matched = normalize_service.normalize(
        dictionary.id, "客户想找 会议室租赁 两周，预算面议", session=session
    )

    assert matched is not None
    assert matched.name == "场地租赁"
    assert matched.match_kind == "substring"


def test_normalize_trims_punctuation_width_and_case(client, session, fixture_data):
    dictionary, space, _ = fixture_data

    for text in ("「场地出租」", "  场地出租，", "场地出租。"):
        matched = normalize_service.normalize(dictionary.id, text, session=session)
        assert matched is not None and matched.tag_id == space.id, text


def test_normalize_returns_none_for_unknown_text(client, session, fixture_data):
    dictionary, _, _ = fixture_data

    assert normalize_service.normalize(dictionary.id, "食堂承包", session=session) is None


def test_normalize_returns_none_for_empty_text(client, session, fixture_data):
    dictionary, _, _ = fixture_data

    for text in ("", "   ", None, "\u3000"):
        assert normalize_service.normalize(dictionary.id, text, session=session) is None


def test_normalize_is_dictionary_scoped(client, session, headers):
    first = make_dictionary(session, code="SPACE", name="空间资源")
    second = make_dictionary(session, code="POLICY", name="政策服务")
    tag = make_tag(session, first, "场地租赁")
    put_aliases(client, tag.id, ["场地出租"], headers)

    assert normalize_service.normalize(first.id, "场地出租", session=session) is not None
    assert normalize_service.normalize(second.id, "场地出租", session=session) is None


def test_normalize_prefers_longest_term(client, session):
    dictionary = make_dictionary(session)
    short = make_tag(session, dictionary, "场地")
    long = make_tag(session, dictionary, "活动场地")
    assert short.id != long.id

    matched = normalize_service.normalize(dictionary.id, "活动场地租赁", session=session)

    assert matched is not None
    assert matched.name == "活动场地"


def test_normalize_returns_none_when_ambiguous(client, session):
    dictionary = make_dictionary(session)
    make_tag(session, dictionary, "会议室")
    make_tag(session, dictionary, "路演厅")

    # 两个三字词同时出现在同一段文本里，长度相同、指向不同标签 → 判为歧义
    matched = normalize_service.normalize(dictionary.id, "会议室和路演厅都要", session=session)

    assert matched is None


def test_normalize_requires_word_boundary_for_ascii(client, session):
    dictionary = make_dictionary(session)
    tag = make_tag(session, dictionary, "公车")
    put_aliases(client, tag.id, ["car"], headers={"X-Org-Id": str(ORG_ID)})

    assert normalize_service.normalize(dictionary.id, "carpet", session=session) is None
    exact = normalize_service.normalize(dictionary.id, "car", session=session)
    assert exact is not None and exact.match_kind == "alias"


def test_normalize_cache_sees_alias_written_after_first_lookup(client, session, headers):
    dictionary = make_dictionary(session)
    tag = make_tag(session, dictionary, "场地租赁")

    assert normalize_service.normalize(dictionary.id, "短租工位", session=session) is None

    response = put_aliases(client, tag.id, ["短租工位"], headers)
    assert response.status_code == 200

    # 版本号变了，缓存必然失效；不需要重启进程
    matched = normalize_service.normalize(dictionary.id, "短租工位", session=session)
    assert matched is not None and matched.tag_id == tag.id


def test_normalize_stops_matching_after_alias_removed(client, session, headers):
    dictionary = make_dictionary(session)
    tag = make_tag(session, dictionary, "场地租赁")
    put_aliases(client, tag.id, ["短租工位"], headers)
    assert normalize_service.normalize(dictionary.id, "短租工位", session=session) is not None

    put_aliases(client, tag.id, [], headers)

    assert normalize_service.normalize(dictionary.id, "短租工位", session=session) is None


def test_normalize_ignores_soft_deleted_tag(client, session, headers):
    dictionary = make_dictionary(session)
    tag = make_tag(session, dictionary, "意向企业")
    put_aliases(client, tag.id, ["意向客户"], headers)
    assert normalize_service.normalize(dictionary.id, "意向客户", session=session) is not None

    tag_service.soft_delete_tag(session, org_id=ORG_ID, actor="tester", tag_id=tag.id)

    assert normalize_service.normalize(dictionary.id, "意向客户", session=session) is None


def test_normalize_many_batches_with_one_snapshot(client, session, fixture_data):
    dictionary, space, policy = fixture_data

    results = normalize_service.normalize_many(
        dictionary.id,
        ["场地出租", "项目申报", "食堂承包"],
        session=session,
    )

    assert [r.name if r else None for r in results] == ["场地租赁", "政策申报", None]


def test_normalize_accepts_dictionary_instance(client, session, fixture_data):
    dictionary, space, _ = fixture_data

    matched = normalize_service.normalize(dictionary, "场地出租", session=session)

    assert matched is not None and matched.tag_id == space.id


def test_normalize_http_endpoint(client, session, fixture_data):
    dictionary, space, _ = fixture_data

    matched = client.post(
        "/api/taxonomy/normalize",
        json={"dictionary_id": str(dictionary.id), "text": "场地出租"},
    )
    assert matched.status_code == 200, matched.text
    body = matched.json()
    assert body["matched"] is True
    assert body["tag"]["tag_id"] == str(space.id)
    assert body["tag"]["name"] == "场地租赁"

    missed = client.post(
        "/api/taxonomy/normalize",
        json={"dictionary_id": str(dictionary.id), "text": "食堂承包"},
    )
    assert missed.status_code == 200
    assert missed.json() == {
        "matched": False,
        "tag": None,
        "input_text": "食堂承包",
    }


def test_normalize_accepts_injected_terms_without_database():
    """离线批处理口径：只给词条、不碰数据库也能归一。"""

    dictionary_id = uuid.uuid4()
    tag_id = uuid.uuid4()
    terms = [
        normalize_service.TermRow(
            term_norm="场地出租", kind="alias", tag_id=tag_id, tag_name="场地租赁"
        ),
        normalize_service.TermRow(
            term_norm="场地租赁", kind="name", tag_id=tag_id, tag_name="场地租赁"
        ),
    ]

    matched = normalize_service.normalize(dictionary_id, "场地出租", terms=terms)

    assert matched is not None
    assert matched.tag_id == tag_id
    assert matched.match_kind == "alias"


def test_normalize_requires_session_or_terms():
    with pytest.raises(ValueError):
        normalize_service.normalize(uuid.uuid4(), "场地出租")
