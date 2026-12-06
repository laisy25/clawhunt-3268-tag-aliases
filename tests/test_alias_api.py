"""别名接口主流程：覆盖式更新、读取、幂等、搜索联动。"""

from __future__ import annotations

from sqlalchemy import func, select

from app.models import TagAlias
from tests.conftest import ORG_ID, OTHER_ORG_ID
from tests.helpers import make_dictionary, make_tag, put_aliases


def test_put_aliases_returns_submitted_order(client, session, headers):
    dictionary = make_dictionary(session)
    tag = make_tag(session, dictionary, "场地租赁")

    response = put_aliases(client, tag.id, ["场地出租", "会议室租赁", "工位出租"], headers)

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["aliases"] == ["场地出租", "会议室租赁", "工位出租"]
    assert body["alias_count"] == 3
    assert body["tag_id"] == str(tag.id)
    assert body["dictionary_id"] == str(dictionary.id)


def test_put_aliases_is_overwrite_not_append(client, session, headers):
    dictionary = make_dictionary(session)
    tag = make_tag(session, dictionary, "场地租赁")
    first = put_aliases(client, tag.id, ["场地出租", "会议室租赁"], headers)
    assert first.status_code == 200

    second = put_aliases(client, tag.id, ["场地短租"], headers)

    assert second.status_code == 200, second.text
    assert second.json()["aliases"] == ["场地短租"]
    assert second.json()["aliases_version"] > first.json()["aliases_version"]

    fetched = client.get(f"/api/taxonomy/tags/{tag.id}/aliases", headers=headers)
    assert fetched.json()["aliases"] == ["场地短租"]

    # 被替换掉的别名是软删，不是物理删除：可追溯，而且同一个词能再给别的标签用
    session.expire_all()
    active = session.execute(
        select(func.count()).select_from(TagAlias).where(
            TagAlias.tag_id == tag.id, TagAlias.deleted_at.is_(None)
        )
    ).scalar_one()
    historical = session.execute(
        select(func.count()).select_from(TagAlias).where(
            TagAlias.tag_id == tag.id, TagAlias.deleted_at.is_not(None)
        )
    ).scalar_one()
    assert active == 1
    assert historical == 2


def test_put_empty_list_clears_aliases(client, session, headers):
    dictionary = make_dictionary(session)
    tag = make_tag(session, dictionary, "场地租赁")
    assert put_aliases(client, tag.id, ["场地出租"], headers).status_code == 200

    cleared = put_aliases(client, tag.id, [], headers)

    assert cleared.status_code == 200
    assert cleared.json()["aliases"] == []
    assert cleared.json()["alias_count"] == 0


def test_put_same_payload_twice_keeps_single_set(client, session, headers):
    dictionary = make_dictionary(session)
    tag = make_tag(session, dictionary, "场地租赁")
    payload = ["场地出租", "会议室租赁"]

    first = put_aliases(client, tag.id, payload, headers)
    second = put_aliases(client, tag.id, payload, headers)

    assert first.status_code == 200 and second.status_code == 200
    assert second.json()["aliases"] == payload

    session.expire_all()
    active = session.execute(
        select(func.count()).select_from(TagAlias).where(
            TagAlias.tag_id == tag.id, TagAlias.deleted_at.is_(None)
        )
    ).scalar_one()
    assert active == 2


def test_get_aliases_unknown_tag_is_404(client, headers):
    response = client.get(
        "/api/taxonomy/tags/00000000-0000-0000-0000-000000000000/aliases",
        headers=headers,
    )
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "tag_not_found"


def test_tag_detail_contains_aliases(client, session, headers):
    dictionary = make_dictionary(session)
    tag = make_tag(session, dictionary, "政策申报")
    put_aliases(client, tag.id, ["项目申报"], headers)

    response = client.get(f"/api/taxonomy/tags/{tag.id}", headers=headers)

    assert response.status_code == 200
    assert response.json()["name"] == "政策申报"
    assert response.json()["aliases"] == ["项目申报"]


def test_create_tag_with_existing_name_conflicts(client, session, headers):
    dictionary = make_dictionary(session)
    first = client.post(
        "/api/taxonomy/tags",
        json={"dictionary_id": str(dictionary.id), "name": "场地租赁"},
        headers=headers,
    )
    assert first.status_code == 201

    duplicate = client.post(
        "/api/taxonomy/tags",
        json={"dictionary_id": str(dictionary.id), "name": "场地租赁"},
        headers=headers,
    )
    assert duplicate.status_code == 409
    assert duplicate.json()["error"]["code"] == "tag_name_conflict"


def test_search_matches_alias(client, session, headers):
    dictionary = make_dictionary(session)
    space = make_tag(session, dictionary, "场地租赁")
    make_tag(session, dictionary, "政策申报")
    put_aliases(client, space.id, ["场地出租", "路演厅"], headers)

    by_alias = client.get(
        "/api/taxonomy/tags",
        params={"dictionary_id": str(dictionary.id), "q": "场地出租"},
        headers=headers,
    )
    by_name = client.get(
        "/api/taxonomy/tags",
        params={"dictionary_id": str(dictionary.id), "q": "政策"},
        headers=headers,
    )

    assert [row["name"] for row in by_alias.json()] == ["场地租赁"]
    assert [row["name"] for row in by_name.json()] == ["政策申报"]


def test_search_escapes_like_wildcards(client, session, headers):
    dictionary = make_dictionary(session)
    make_tag(session, dictionary, "A_B 空间")

    literal = client.get(
        "/api/taxonomy/tags",
        params={"dictionary_id": str(dictionary.id), "q": "A_B"},
        headers=headers,
    )
    # 不转义时 %A%B% 会把 "A_B 空间" 也命中；转义后必须只有字面匹配才算
    wildcard = client.get(
        "/api/taxonomy/tags",
        params={"dictionary_id": str(dictionary.id), "q": "A%B"},
        headers=headers,
    )

    assert [row["name"] for row in literal.json()] == ["A_B 空间"]
    assert wildcard.status_code == 200
    assert wildcard.json() == []


def test_other_org_cannot_read_tag(client, session, headers):
    dictionary = make_dictionary(session)
    tag = make_tag(session, dictionary, "场地租赁")

    foreign = client.get(
        f"/api/taxonomy/tags/{tag.id}/aliases",
        headers={**headers, "X-Org-Id": str(OTHER_ORG_ID)},
    )

    assert foreign.status_code == 404


def test_invalid_org_header_is_422(client):
    response = client.get(
        "/api/taxonomy/tags/00000000-0000-0000-0000-000000000000",
        headers={"X-Org-Id": "not-a-uuid"},
    )
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "tenant_header_invalid"


def test_healthz_checks_database(client):
    response = client.get("/healthz")
    assert response.status_code == 200
    assert response.json()["database"] == "ok"
