"""Shared error types and small numeric validation helpers."""

from __future__ import annotations

import math
from typing import Any


class ValidationError(ValueError):
    """An input problem that should be returned as HTTP 400 with field details."""

    def __init__(self, message: str, fields: dict[str, str] | None = None):
        super().__init__(message)
        self.message = message
        self.fields = fields or {}

    def to_dict(self) -> dict[str, Any]:
        return {
            "error": {
                "code": "VALIDATION_ERROR",
                "message": self.message,
                "fields": self.fields,
            }
        }


def _bound_text(*, gt: float | None, ge: float | None, lt: float | None, le: float | None) -> str:
    parts: list[str] = []
    if gt is not None:
        parts.append(f"> {gt:g}")
    elif ge is not None:
        parts.append(f"≥ {ge:g}")
    if lt is not None:
        parts.append(f"< {lt:g}")
    elif le is not None:
        parts.append(f"≤ {le:g}")
    return " 且 ".join(parts)


def read_number(
    value: Any,
    path: str,
    errors: dict[str, str],
    *,
    gt: float | None = None,
    ge: float | None = None,
    lt: float | None = None,
    le: float | None = None,
) -> float | None:
    """Read a finite JSON number and record a Chinese field error if invalid.

    Booleans and numeric strings are deliberately rejected so an API caller cannot
    accidentally rely on Python's permissive ``bool``/``str`` coercion.
    """

    if isinstance(value, bool) or not isinstance(value, (int, float)):
        errors[path] = "必填，且必须是数字"
        return None
    number = float(value)
    if not math.isfinite(number):
        errors[path] = "必须是有限数字"
        return None
    invalid = (
        (gt is not None and number <= gt)
        or (ge is not None and number < ge)
        or (lt is not None and number >= lt)
        or (le is not None and number > le)
    )
    if invalid:
        errors[path] = f"超出允许范围（{_bound_text(gt=gt, ge=ge, lt=lt, le=le)}）"
        return None
    return number


def validation_summary(fields: dict[str, str]) -> str:
    """Make a short, useful top-level message from field errors."""

    items = list(fields.items())
    if not items:
        return "输入校验失败"
    head = "；".join(f"{key}: {message}" for key, message in items[:3])
    suffix = f"；另有 {len(items) - 3} 项" if len(items) > 3 else ""
    return f"输入校验失败 — {head}{suffix}"

