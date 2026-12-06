"""别名冲突：同一字典内不能与其他标签的标准名或别名重复。"""

from __future__ import annotations

from sqlalchemy import func, select

from app.models import Term
from app.services import tags as tag_service
from tests.conftest import ORG_ID
from tests.helpers import error_code, make_dictionary, make_tag, put_aliases


def test_alias_matching_other_tag_name_returns_409(client, session, headers):
    dictionary = make_dictionary(session)
    occupied = make_tag(session, dictionary, "政策申报")
    target = make_tag(session, dictionary, "场地租赁")

    response = put_aliases(client, target.id, ["政策申报"], headers)

    assert response.status_code == 409, response.text
    body = response.json()
    assert body["error"]["code"] == "alias_conflict"
    conflict = body["error"]["details"]["conflicts"][0]
    assert conflict["alias"] == "政策申报"
    assert conflict["conflict_kind"] == "name"
    assert conflict["conflict_tag_id"] == str(occupied.id)
    assert conflict["conflict_tag_name"] == "政策申报"


def test_alias_matching_other_tag_alias_returns_409(client, session, headers):
    dictionary = make_dictionary(session)
    occupied = make_tag(session, dictionary, "场地租赁")
    target = make_tag(session, dictionary, "活动场地")
    assert put_aliases(client, occupied.id, ["路演厅"], headers).status_code == 200

    response = put_aliases(client, target.id, ["路演厅"], headers)

    assert response.status_code == 409
    conflict = response.json()["error"]["details"]["conflicts"][0]
    assert conflict["conflict_kind"] == "alias"
    assert conflict["conflict_tag_id"] == str(occupied.id)


def test_conflict_is_case_and_width_insensitive(client, session, headers):
    dictionary = make_dictionary(session)
    make_tag(session, dictionary, "IBM 咨询")
    target = make_tag(session, dictionary, "场地租赁")

    response = put_aliases(client, target.id, ["ｉｂｍ　咨询"], headers)

    assert response.status_code == 409
    assert response.json()["error"]["code"] == "alias_conflict"


def test_rejected_write_leaves_target_without_aliases(client, session, headers):
    dictionary = make_dictionary(session)
    make_tag(session, dictionary, "政策申报")
    target = make_tag(session, dictionary, "场地租赁")

    failed = put_aliases(client, target.id, ["场地出租", "政策申报"], headers)
    assert failed.status_code == 409

    fetched = client.get(f"/api/taxonomy/tags/{target.id}/aliases", headers=headers)
    assert fetched.json()["aliases"] == []

    session.expire_all()
    active_terms = session.execute(
        select(func.count()).select_from(Term).where(
            Term.tag_id == target.id, Term.deleted_at.is_(None)
        )
    ).scalar_one()
    # 只剩标签自己的 kind='name' 词条，别名一条都没落库
    assert active_terms == 1


def test_own_name_as_alias_does_not_conflict(client, session, headers):
    dictionary = make_dictionary(session)
    tag = make_tag(session, dictionary, "场地租赁")

    response = put_aliases(client, tag.id, ["场地租赁"], headers)

    assert response.status_code == 200
    assert response.json()["aliases"] == []


def test_same_alias_in_other_dictionary_is_allowed(client, session, headers):
    first = make_dictionary(session, code="SPACE", name="空间资源")
    second = make_dictionary(session, code="POLICY", name="政策服务")
    tag_a = make_tag(session, first, "场地租赁")
    tag_b = make_tag(session, second, "补贴申请")

    assert put_aliases(client, tag_a.id, ["共享办公"], headers).status_code == 200
    response = put_aliases(client, tag_b.id, ["共享办公"], headers)

    assert response.status_code == 200, response.text


def test_removing_alias_frees_the_term_for_another_tag(client, session, headers):
    dictionary = make_dictionary(session)
    holder = make_tag(session, dictionary, "场地租赁")
    other = make_tag(session, dictionary, "活动场地")
    assert put_aliases(client, holder.id, ["路演厅"], headers).status_code == 200

    assert put_aliases(client, holder.id, [], headers).status_code == 200
    response = put_aliases(client, other.id, ["路演厅"], headers)

    assert response.status_code == 200, response.text


def test_soft_deleted_tag_releases_its_name(client, session, headers):
    dictionary = make_dictionary(session)
    old = make_tag(session, dictionary, "意向企业")
    tag_service.soft_delete_tag(
        session, org_id=ORG_ID, actor="tester", tag_id=old.id
    )

    response = client.post(
        "/api/taxonomy/tags",
        json={"dictionary_id": str(dictionary.id), "name": "意向企业"},
        headers=headers,
    )

    assert response.status_code == 201, response.text


def test_conflict_details_list_every_offending_alias(client, session, headers):
    dictionary = make_dictionary(session)
    first = make_tag(session, dictionary, "政策申报")
    second = make_tag(session, dictionary, "招商线索")
    put_aliases(client, first.id, ["项目申报"], headers)
    target = make_tag(session, dictionary, "场地租赁")

    response = put_aliases(client, target.id, ["项目申报", "招商线索", "场地出租"], headers)

    assert response.status_code == 409
    returned = {c["alias"] for c in response.json()["error"]["details"]["conflicts"]}
    assert returned == {"项目申报", "招商线索"}
