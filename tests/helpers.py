"""测试小工具：建字典/标签、调 PUT 别名、取错误码。"""

from __future__ import annotations

import uuid
from typing import Any

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.models import Dictionary, Tag
from app.services import tags as tag_service

from tests.conftest import ORG_ID, SITE_ID


def make_dictionary(
    session: Session,
    *,
    code: str = "SPACE",
    name: str = "空间资源",
    org_id: uuid.UUID = ORG_ID,
) -> Dictionary:
    return tag_service.create_dictionary(
        session,
        org_id=org_id,
        site_id=SITE_ID,
        actor="tester",
        code=code,
        name=name,
    )


def make_tag(
    session: Session,
    dictionary: Dictionary,
    name: str,
    *,
    org_id: uuid.UUID = ORG_ID,
) -> Tag:
    return tag_service.create_tag(
        session,
        org_id=org_id,
        site_id=SITE_ID,
        actor="tester",
        dictionary_id=dictionary.id,
        name=name,
    )


def put_aliases(
    client: TestClient,
    tag_id: uuid.UUID,
    aliases: list[str],
    headers: dict[str, str],
) -> Any:
    return client.put(
        f"/api/taxonomy/tags/{tag_id}/aliases",
        json={"aliases": aliases},
        headers=headers,
    )


def error_code(response: Any) -> str:
    return response.json()["error"]["code"]


def make_space_dictionary(
    session: Session, client: TestClient, headers: dict[str, str]
) -> tuple[uuid.UUID, dict[str, uuid.UUID]]:
    """一套常用底座：一个字典 + 三个标签（场地租赁/政策申报/招商线索）。"""

    dictionary = make_dictionary(session)
    tags = {
        "space": make_tag(session, dictionary, "场地租赁"),
        "policy": make_tag(session, dictionary, "政策申报"),
        "lead": make_tag(session, dictionary, "招商线索"),
    }
    client.put(
        f"/api/taxonomy/tags/{tags['space'].id}/aliases",
        json={"aliases": ["场地出租", "会议室租赁"]},
        headers=headers,
    )
    return dictionary.id, {name: tag.id for name, tag in tags.items()}
