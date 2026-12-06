"""臆造数据工厂：本地起服务、跑 HTTP 演示时用。

全部是虚构的商务会员空间业务词，不含任何真实企业或个人信息。
"""

from __future__ import annotations

import uuid

from sqlalchemy.orm import Session

from .config import Settings
from .models import Dictionary, Tag
from .services import aliases as alias_service
from .services import tags as tag_service

# 三个字典：空间资源、政策服务、招商线索
DEMO = {
    "SPACE": {
        "name": "空间资源",
        "tags": {
            "场地租赁": ["场地出租", "会议室租赁", "工位出租"],
            "活动场地": ["路演厅", "多功能厅"],
            "共享办公": ["联合办公", "co-working"],
        },
    },
    "POLICY": {
        "name": "政策服务",
        "tags": {
            "政策申报": ["项目申报", "补贴申请"],
            "高企认定": ["高新技术企业认定", "高企申报"],
        },
    },
    "LEAD": {
        "name": "招商线索",
        "tags": {
            "意向企业": ["意向客户", "在谈企业"],
        },
    },
}


def seed(
    session: Session,
    *,
    settings: Settings,
    org_id: uuid.UUID | None = None,
    site_id: uuid.UUID | None = None,
    actor: str = "seed",
) -> dict[str, dict[str, uuid.UUID]]:
    org_id = org_id or settings.default_org_id
    site_id = site_id or settings.default_site_id
    index: dict[str, dict[str, uuid.UUID]] = {}

    for code, spec in DEMO.items():
        dictionary: Dictionary = tag_service.create_dictionary(
            session,
            org_id=org_id,
            site_id=site_id,
            actor=actor,
            code=code,
            name=spec["name"],
        )
        index[code] = {"_dictionary": dictionary.id}
        for name, aliases in spec["tags"].items():
            tag: Tag = tag_service.create_tag(
                session,
                org_id=org_id,
                site_id=site_id,
                actor=actor,
                dictionary_id=dictionary.id,
                name=name,
            )
            if aliases:
                alias_service.set_aliases(
                    session,
                    settings=settings,
                    org_id=org_id,
                    site_id=site_id,
                    actor=actor,
                    tag_id=tag.id,
                    raw_aliases=list(aliases),
                )
            index[code][name] = tag.id
    return index


if __name__ == "__main__":  # pragma: no cover - 手工初始化入口
    from .db import build_session_factory, create_engine_from_url

    cfg = Settings.from_env()
    engine = create_engine_from_url(cfg.database_url)
    factory = build_session_factory(engine)
    with factory() as db:
        seed(db, settings=cfg)
        print("seeded")
