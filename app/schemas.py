"""请求/响应模型。

结构校验（是不是字符串、是不是数组）交给 Pydantic；
业务校验（最多 15 个、每个 ≤20 字、空别名、同批重复）放在 service 里，
因为那里能给出稳定的业务错误码，前端可以按 code 分支处理。
"""

from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field


class AliasUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    aliases: list[str] = Field(
        default_factory=list,
        description="覆盖式别名列表，按顺序保存；传空数组即清空别名",
    )


class DictionaryCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    code: str = Field(min_length=1, max_length=64)
    name: str = Field(min_length=1, max_length=128)


class TagCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    dictionary_id: uuid.UUID
    name: str = Field(min_length=1, max_length=128)


class NormalizeRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    dictionary_id: uuid.UUID
    text: str = Field(max_length=512)


class AliasStateResponse(BaseModel):
    tag_id: uuid.UUID
    dictionary_id: uuid.UUID
    aliases: list[str]
    alias_count: int
    aliases_version: int
    updated_at: datetime


class TagResponse(BaseModel):
    id: uuid.UUID
    dictionary_id: uuid.UUID
    name: str
    status: str
    aliases: list[str]
    updated_at: datetime


class MatchedTagResponse(BaseModel):
    tag_id: uuid.UUID
    name: str
    matched_term: str
    match_kind: str


class NormalizeResponse(BaseModel):
    matched: bool
    tag: MatchedTagResponse | None
    input_text: str


class DictionaryResponse(BaseModel):
    id: uuid.UUID
    code: str
    name: str
    aliases_version: int
