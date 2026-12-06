"""配置：全部从环境变量读取，代码里不放 DSN、密钥或租户常量。

本单（S2-TAX-012 同义词与别名管理）只用到四个可调项：
别名数量上限、单个别名长度上限、归一最短词长、词典快照缓存 TTL。
"""

from __future__ import annotations

import os
import uuid
from dataclasses import dataclass, field

DEFAULT_ORG_ID = uuid.UUID("11111111-1111-1111-1111-111111111111")
DEFAULT_SITE_ID = uuid.UUID("22222222-2222-2222-2222-222222222222")


def _env_str(name: str, default: str) -> str:
    value = os.environ.get(name)
    return value if value not in (None, "") else default


def _env_int(name: str, default: int) -> int:
    raw = os.environ.get(name)
    if raw in (None, ""):
        return default
    try:
        return int(raw)
    except ValueError as exc:  # 配置错误要在启动时就炸，不能静默退回默认值
        raise ValueError(f"环境变量 {name} 必须是整数，当前为 {raw!r}") from exc


def _env_float(name: str, default: float) -> float:
    raw = os.environ.get(name)
    if raw in (None, ""):
        return default
    try:
        return float(raw)
    except ValueError as exc:
        raise ValueError(f"环境变量 {name} 必须是数字，当前为 {raw!r}") from exc


def _env_uuid(name: str, default: uuid.UUID) -> uuid.UUID:
    raw = os.environ.get(name)
    if raw in (None, ""):
        return default
    try:
        return uuid.UUID(raw)
    except ValueError as exc:
        raise ValueError(f"环境变量 {name} 必须是 UUID，当前为 {raw!r}") from exc


@dataclass(frozen=True)
class Settings:
    """进程级配置。测试里可以直接构造，不走环境变量。"""

    database_url: str = "postgresql+psycopg://postgres@127.0.0.1:5432/taxonomy"
    default_org_id: uuid.UUID = field(default_factory=lambda: DEFAULT_ORG_ID)
    default_site_id: uuid.UUID = field(default_factory=lambda: DEFAULT_SITE_ID)
    default_actor: str = "system"

    # 本单的三条硬约束
    max_aliases: int = 15
    max_alias_length: int = 20
    max_term_length: int = 128

    # 归一：短语里做包含匹配时，短于一字的词不参与（避免单字噪声误命中）
    normalize_min_term_length: int = 2
    normalize_cache_ttl_s: float = 60.0
    normalize_cache_max: int = 64

    # 数据库侧兜底：任何一条语句都不允许无限悬挂
    statement_timeout_ms: int = 8000
    lock_timeout_ms: int = 3000
    pool_size: int = 5
    max_overflow: int = 5
    echo_sql: bool = False

    @classmethod
    def from_env(cls) -> "Settings":
        return cls(
            database_url=_env_str(
                "TAXONOMY_DATABASE_URL",
                _env_str(
                    "DATABASE_URL",
                    "postgresql+psycopg://postgres@127.0.0.1:5432/taxonomy",
                ),
            ),
            default_org_id=_env_uuid("TAXONOMY_ORG_ID", DEFAULT_ORG_ID),
            default_site_id=_env_uuid("TAXONOMY_SITE_ID", DEFAULT_SITE_ID),
            default_actor=_env_str("TAXONOMY_ACTOR", "system"),
            max_aliases=_env_int("TAXONOMY_MAX_ALIASES", 15),
            max_alias_length=_env_int("TAXONOMY_MAX_ALIAS_LENGTH", 20),
            max_term_length=_env_int("TAXONOMY_MAX_TERM_LENGTH", 128),
            normalize_min_term_length=_env_int("TAXONOMY_NORMALIZE_MIN_TERM_LENGTH", 2),
            normalize_cache_ttl_s=_env_float("TAXONOMY_NORMALIZE_CACHE_TTL", 60.0),
            normalize_cache_max=_env_int("TAXONOMY_NORMALIZE_CACHE_MAX", 64),
            statement_timeout_ms=_env_int("TAXONOMY_STATEMENT_TIMEOUT_MS", 8000),
            lock_timeout_ms=_env_int("TAXONOMY_LOCK_TIMEOUT_MS", 3000),
            pool_size=_env_int("TAXONOMY_POOL_SIZE", 5),
            max_overflow=_env_int("TAXONOMY_POOL_MAX_OVERFLOW", 5),
            echo_sql=os.environ.get("TAXONOMY_ECHO_SQL", "").lower() in ("1", "true", "yes"),
        )
