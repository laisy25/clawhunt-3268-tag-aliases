"""请求级依赖：会话、租户上下文、操作人。"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from typing import Iterator

from fastapi import Request
from sqlalchemy.orm import Session

from ..config import Settings
from ..errors import unprocessable


@dataclass(frozen=True)
class Tenant:
    org_id: uuid.UUID
    site_id: uuid.UUID
    actor: str


def get_settings(request: Request) -> Settings:
    return request.app.state.settings


def get_session(request: Request) -> Iterator[Session]:
    factory = request.app.state.session_factory
    session: Session = factory()
    try:
        yield session
    finally:
        session.close()


def _uuid_header(request: Request, name: str, default: uuid.UUID) -> uuid.UUID:
    raw = request.headers.get(name)
    if not raw:
        return default
    try:
        return uuid.UUID(raw)
    except ValueError as exc:
        raise unprocessable(
            "tenant_header_invalid",
            f"请求头 {name} 不是合法 UUID",
            header=name,
            value=raw,
        ) from exc


def get_tenant(request: Request) -> Tenant:
    """租户/站点/操作人来自网关注入的请求头，缺省用部署配置。

    生产上由网关按登录态写入 X-Org-Id / X-Site-Id / X-Actor，
    应用自身不信任前端直传的值（网关会覆盖）。
    """

    settings: Settings = request.app.state.settings
    return Tenant(
        org_id=_uuid_header(request, "X-Org-Id", settings.default_org_id),
        site_id=_uuid_header(request, "X-Site-Id", settings.default_site_id),
        actor=request.headers.get("X-Actor") or settings.default_actor,
    )
