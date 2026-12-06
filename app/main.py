"""应用装配：settings / engine / session 工厂都可注入，便于测试与私有化部署。"""

from __future__ import annotations

import logging

from fastapi import FastAPI, Request
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy import text

from .api import routes
from .api.deps import get_session
from .config import Settings
from .db import build_session_factory, create_engine_from_url
from .errors import ApiError

logger = logging.getLogger("taxonomy")


def create_app(
    *,
    settings: Settings | None = None,
    engine=None,
    session_factory=None,
) -> FastAPI:
    settings = settings or Settings.from_env()
    if engine is None:
        engine = create_engine_from_url(
            settings.database_url,
            echo=settings.echo_sql,
            statement_timeout_ms=settings.statement_timeout_ms,
            lock_timeout_ms=settings.lock_timeout_ms,
            pool_size=settings.pool_size,
            max_overflow=settings.max_overflow,
        )
    if session_factory is None:
        session_factory = build_session_factory(engine)

    app = FastAPI(
        title="会员空间平台 · 字典与标签中心（别名与同义词）",
        version="1.0.0",
        description=(
            "标签别名覆盖式维护、同字典内名称/别名唯一，"
            "以及把 AI 抽取结果归一为标准标签的 normalize（工单 S2-TAX-012）"
        ),
    )
    app.state.settings = settings
    app.state.engine = engine
    app.state.session_factory = session_factory

    @app.exception_handler(ApiError)
    async def _api_error(_: Request, exc: ApiError) -> JSONResponse:
        return JSONResponse(status_code=exc.status_code, content=exc.to_payload())

    @app.exception_handler(RequestValidationError)
    async def _validation_error(_: Request, exc: RequestValidationError) -> JSONResponse:
        return JSONResponse(
            status_code=422,
            content={
                "error": {
                    "code": "validation_error",
                    "message": "请求参数不合法",
                    "details": {"errors": jsonable_encoder(exc.errors())},
                }
            },
        )

    @app.exception_handler(Exception)
    async def _unhandled(_: Request, exc: Exception) -> JSONResponse:  # pragma: no cover
        logger.exception("未处理异常: %s", exc)
        return JSONResponse(
            status_code=500,
            content={
                "error": {
                    "code": "internal_error",
                    "message": "服务内部错误，请携带 request-id 联系管理员",
                    "details": {},
                }
            },
        )

    app.include_router(routes.router)

    @app.get("/healthz", tags=["ops"], summary="健康检查（含一次数据库连通性查询）")
    def healthz() -> dict[str, str]:
        session = session_factory()
        try:
            session.execute(text("SELECT 1"))
        finally:
            session.close()
        return {"status": "ok", "database": "ok"}

    return app


app = create_app()

# 让 `uvicorn app.main:app` 也能跑；测试里用 create_app 注入夹具。
__all__ = ["create_app", "app", "get_session"]
