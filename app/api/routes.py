"""HTTP 路由。

本单的接口面刻意收窄：一条写别名的 PUT、一条读别名/标签的 GET、一条归一 POST，
外加建字典/建标签与按名搜索（后三个是给测试和联调用的最小底座）。
"""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.orm import Session

from ..config import Settings
from ..schemas import (
    AliasStateResponse,
    AliasUpdateRequest,
    DictionaryCreateRequest,
    DictionaryResponse,
    MatchedTagResponse,
    NormalizeRequest,
    NormalizeResponse,
    TagCreateRequest,
    TagResponse,
)
from ..services import aliases as alias_service
from ..services import normalize as normalize_service
from ..services import tags as tag_service
from .deps import Tenant, get_session, get_settings, get_tenant

router = APIRouter(prefix="/api/taxonomy", tags=["taxonomy"])


def _tag_payload(session: Session, tag, aliases: list[str]) -> TagResponse:
    return TagResponse(
        id=tag.id,
        dictionary_id=tag.dictionary_id,
        name=tag.name,
        status=tag.status,
        aliases=aliases,
        updated_at=tag.updated_at,
    )


@router.post(
    "/dictionaries",
    response_model=DictionaryResponse,
    status_code=status.HTTP_201_CREATED,
    summary="建字典（测试/联调用）",
)
def create_dictionary(
    payload: DictionaryCreateRequest,
    tenant: Tenant = Depends(get_tenant),
    session: Session = Depends(get_session),
) -> DictionaryResponse:
    row = tag_service.create_dictionary(
        session,
        org_id=tenant.org_id,
        site_id=tenant.site_id,
        actor=tenant.actor,
        code=payload.code,
        name=payload.name,
    )
    return DictionaryResponse(
        id=row.id, code=row.code, name=row.name, aliases_version=row.aliases_version
    )


@router.post(
    "/tags",
    response_model=TagResponse,
    status_code=status.HTTP_201_CREATED,
    summary="建标签（测试/联调用）",
)
def create_tag(
    payload: TagCreateRequest,
    tenant: Tenant = Depends(get_tenant),
    session: Session = Depends(get_session),
) -> TagResponse:
    tag = tag_service.create_tag(
        session,
        org_id=tenant.org_id,
        site_id=tenant.site_id,
        actor=tenant.actor,
        dictionary_id=payload.dictionary_id,
        name=payload.name,
    )
    return _tag_payload(session, tag, [])


@router.get("/tags", response_model=list[TagResponse], summary="按标准名或别名搜索标签")
def search_tags(
    dictionary_id: uuid.UUID = Query(..., description="字典 id"),
    q: str = Query("", max_length=128, description="关键词，命中标准名或别名"),
    limit: int = Query(50, ge=1, le=200),
    tenant: Tenant = Depends(get_tenant),
    session: Session = Depends(get_session),
) -> list[TagResponse]:
    rows = tag_service.search_tags(
        session,
        org_id=tenant.org_id,
        dictionary_id=dictionary_id,
        query=q,
        limit=limit,
    )
    return [
        _tag_payload(session, tag, tag_service.alias_texts(session, tag_id=tag.id))
        for tag in rows
    ]


@router.get("/tags/{tag_id}", response_model=TagResponse, summary="标签详情（含别名）")
def get_tag(
    tag_id: uuid.UUID,
    tenant: Tenant = Depends(get_tenant),
    session: Session = Depends(get_session),
) -> TagResponse:
    tag = tag_service.get_tag(session, org_id=tenant.org_id, tag_id=tag_id)
    return _tag_payload(session, tag, tag_service.alias_texts(session, tag_id=tag.id))


@router.get(
    "/tags/{tag_id}/aliases",
    response_model=AliasStateResponse,
    summary="读别名列表",
)
def get_aliases(
    tag_id: uuid.UUID,
    tenant: Tenant = Depends(get_tenant),
    session: Session = Depends(get_session),
) -> AliasStateResponse:
    state = alias_service.get_state(session, org_id=tenant.org_id, tag_id=tag_id)
    return AliasStateResponse(
        tag_id=state.tag_id,
        dictionary_id=state.dictionary_id,
        aliases=state.aliases,
        alias_count=len(state.aliases),
        aliases_version=state.aliases_version,
        updated_at=state.updated_at,
    )


@router.put(
    "/tags/{tag_id}/aliases",
    response_model=AliasStateResponse,
    summary="覆盖式更新别名列表（≤15 个、每个 ≤20 字、同字典内不与他人名称/别名重复）",
)
def put_aliases(
    tag_id: uuid.UUID,
    payload: AliasUpdateRequest,
    tenant: Tenant = Depends(get_tenant),
    settings: Settings = Depends(get_settings),
    session: Session = Depends(get_session),
) -> AliasStateResponse:
    state = alias_service.set_aliases(
        session,
        settings=settings,
        org_id=tenant.org_id,
        site_id=tenant.site_id,
        actor=tenant.actor,
        tag_id=tag_id,
        raw_aliases=payload.aliases,
    )
    return AliasStateResponse(
        tag_id=state.tag_id,
        dictionary_id=state.dictionary_id,
        aliases=state.aliases,
        alias_count=len(state.aliases),
        aliases_version=state.aliases_version,
        updated_at=state.updated_at,
    )


@router.post(
    "/normalize",
    response_model=NormalizeResponse,
    summary="把一段文本归一成标准标签（匹配不上 matched=false）",
)
def normalize_text(
    payload: NormalizeRequest,
    settings: Settings = Depends(get_settings),
    session: Session = Depends(get_session),
) -> NormalizeResponse:
    matched = normalize_service.normalize(
        payload.dictionary_id, payload.text, session=session, settings=settings
    )
    return NormalizeResponse(
        matched=matched is not None,
        tag=(
            None
            if matched is None
            else MatchedTagResponse(
                tag_id=matched.tag_id,
                name=matched.name,
                matched_term=matched.matched_term,
                match_kind=matched.match_kind,
            )
        ),
        input_text=payload.text,
    )
