"""别名校验：最多 15 个、每个最多 20 字、空值、批内重复、与标准名相同。"""

from __future__ import annotations

import pytest

from tests.helpers import make_dictionary, make_tag, put_aliases, error_code


@pytest.fixture()
def tag(session):
    dictionary = make_dictionary(session)
    return make_tag(session, dictionary, "场地租赁")


def test_sixteen_aliases_returns_422(client, tag, headers):
    response = put_aliases(client, tag.id, [f"别名{i}" for i in range(16)], headers)

    assert response.status_code == 422
    assert error_code(response) == "too_many_aliases"
    assert response.json()["error"]["details"]["max_aliases"] == 15
    assert response.json()["error"]["details"]["received"] == 16


def test_fifteen_aliases_is_allowed(client, tag, headers):
    response = put_aliases(client, tag.id, [f"场地别称{i}" for i in range(15)], headers)

    assert response.status_code == 200, response.text
    assert response.json()["alias_count"] == 15


def test_alias_longer_than_20_chars_returns_422(client, tag, headers):
    too_long = "场地" * 10 + "租"  # 21 个汉字
    response = put_aliases(client, tag.id, ["场地出租", too_long], headers)

    assert response.status_code == 422
    assert error_code(response) == "alias_too_long"
    details = response.json()["error"]["details"]
    assert details["length"] == 21
    assert details["max_length"] == 20


def test_alias_of_exactly_20_chars_is_allowed(client, tag, headers):
    boundary = "场" * 20
    response = put_aliases(client, tag.id, [boundary], headers)

    assert response.status_code == 200, response.text
    assert response.json()["aliases"] == [boundary]


def test_empty_alias_returns_422(client, tag, headers):
    for empty in ("", "   ", "\u3000"):
        response = put_aliases(client, tag.id, ["场地出租", empty], headers)
        assert response.status_code == 422, empty
        assert error_code(response) == "empty_alias"


def test_duplicate_alias_in_payload_returns_422(client, tag, headers):
    response = put_aliases(client, tag.id, ["场地出租", "会议室租赁", "场地出租"], headers)

    assert response.status_code == 422
    assert error_code(response) == "duplicate_alias_in_payload"
    assert response.json()["error"]["details"]["duplicate_of"] == "场地出租"


def test_duplicate_after_folding_returns_422(client, tag, headers):
    # 全角 IBM 与半角 IBM 折叠后是同一个词，不应都能存进去
    response = put_aliases(client, tag.id, ["ＩＢＭ", "IBM"], headers)

    assert response.status_code == 422
    assert error_code(response) == "duplicate_alias_in_payload"


def test_alias_equal_to_own_name_is_dropped(client, tag, headers):
    response = put_aliases(client, tag.id, ["场地租赁", "场地出租"], headers)

    assert response.status_code == 200, response.text
    assert response.json()["aliases"] == ["场地出租"]


def test_missing_aliases_field_clears_aliases(client, tag, headers):
    assert put_aliases(client, tag.id, ["场地出租"], headers).status_code == 200

    response = client.put(
        f"/api/taxonomy/tags/{tag.id}/aliases", json={}, headers=headers
    )

    assert response.status_code == 200
    assert response.json()["aliases"] == []


def test_non_string_alias_is_rejected_by_schema(client, tag, headers):
    response = client.put(
        f"/api/taxonomy/tags/{tag.id}/aliases",
        json={"aliases": [123]},
        headers=headers,
    )
    assert response.status_code == 422
    assert error_code(response) == "validation_error"


def test_unknown_field_is_rejected(client, tag, headers):
    response = client.put(
        f"/api/taxonomy/tags/{tag.id}/aliases",
        json={"aliases": ["场地出租"], "mode": "append"},
        headers=headers,
    )
    assert response.status_code == 422
    assert error_code(response) == "validation_error"


def test_validation_failure_keeps_previous_aliases(client, tag, headers):
    assert put_aliases(client, tag.id, ["场地出租"], headers).status_code == 200

    failed = put_aliases(client, tag.id, [f"别名{i}" for i in range(16)], headers)
    assert failed.status_code == 422

    fetched = client.get(f"/api/taxonomy/tags/{tag.id}/aliases", headers=headers)
    assert fetched.json()["aliases"] == ["场地出租"]
