"""统一错误结构：`{"error": {"code", "message", "details"}}`。

错误码是给前端和 AI 工具链用的稳定契约，文案才给人看。
本单会稳定产出的错误码：
  404 dictionary_not_found / tag_not_found
  409 alias_conflict / tag_name_conflict / dictionary_code_conflict
  422 too_many_aliases / alias_too_long / empty_alias / duplicate_alias_in_payload
"""

from __future__ import annotations

from typing import Any


class ApiError(Exception):
    def __init__(
        self,
        status_code: int,
        code: str,
        message: str,
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message
        self.details = details or {}

    def to_payload(self) -> dict[str, Any]:
        return {
            "error": {
                "code": self.code,
                "message": self.message,
                "details": self.details,
            }
        }


def not_found(code: str, message: str, **details: Any) -> ApiError:
    return ApiError(404, code, message, details)


def conflict(code: str, message: str, **details: Any) -> ApiError:
    return ApiError(409, code, message, details)


def unprocessable(code: str, message: str, **details: Any) -> ApiError:
    return ApiError(422, code, message, details)
