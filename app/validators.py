"""Input validation shared by the application and the tests.

All user input is validated here before it is sent to PostgreSQL as a bound
parameter.
"""
from __future__ import annotations

import re
from datetime import date

PRICE_FLAGS = ("actual", "aggregate", "actual,aggregate")
DECISIONS = ("keep", "follow_up", "insufficient_evidence")
DECISION_LABELS = {
    "keep": "Keep",
    "follow_up": "Follow up",
    "insufficient_evidence": "Insufficient evidence",
}
PRIORITIES = ("normal", "high")

_MONTH_RE = re.compile(r"^(\d{4})-(\d{2})$")


class ValidationError(ValueError):
    """Raised when user input is not valid."""


def validate_nonempty(text: str, field: str) -> str:
    value = (text or "").strip()
    if not value:
        raise ValidationError(f"{field} must not be empty")
    return value


def validate_month(text: str, field: str = "month") -> date:
    """Accept YYYY-MM and return the first day of that month."""
    value = (text or "").strip()
    match = _MONTH_RE.match(value)
    if not match:
        raise ValidationError(f"{field} must have the form YYYY-MM, got {text!r}")
    year, month = int(match.group(1)), int(match.group(2))
    if not 1 <= month <= 12:
        raise ValidationError(f"{field} has an invalid month: {text!r}")
    if not 2000 <= year <= 2100:
        raise ValidationError(f"{field} has an invalid year: {text!r}")
    return date(year, month, 1)


def validate_period(start_text: str, end_text: str) -> tuple[date, date]:
    start = validate_month(start_text, "start month")
    end = validate_month(end_text, "end month")
    if start > end:
        raise ValidationError("start month must not be after end month")
    return start, end


def validate_positive_int(text: str, field: str = "value") -> int:
    try:
        value = int(str(text).strip())
    except ValueError as exc:
        raise ValidationError(f"{field} must be a whole number, got {text!r}") from exc
    if value <= 0:
        raise ValidationError(f"{field} must be greater than zero")
    return value


def validate_price_flag(flag: str) -> str:
    value = (flag or "").strip()
    if value not in PRICE_FLAGS:
        raise ValidationError(f"price flag must be one of {', '.join(PRICE_FLAGS)}")
    return value


def validate_price_flags(flags: list[str] | tuple[str, ...]) -> list[str]:
    cleaned: list[str] = []
    for flag in flags:
        value = validate_price_flag(flag)
        if value not in cleaned:
            cleaned.append(value)
    if not cleaned:
        raise ValidationError("select at least one price flag")
    return cleaned


def validate_priority(priority: str) -> str:
    value = (priority or "").strip()
    if value not in PRIORITIES:
        raise ValidationError("priority must be 'normal' or 'high'")
    return value


def validate_decision(decision: str) -> str:
    value = (decision or "").strip()
    if value not in DECISIONS:
        raise ValidationError("decision must be keep, follow_up or insufficient_evidence")
    return value


def validate_threshold_pct(text: str | float | int) -> float:
    try:
        value = float(text)
    except (TypeError, ValueError) as exc:
        raise ValidationError(f"threshold must be a number, got {text!r}") from exc
    if not 0 < value <= 1000:
        raise ValidationError("threshold must be greater than 0 and at most 1000 percent")
    return value
