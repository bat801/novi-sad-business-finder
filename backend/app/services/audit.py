"""Audit-trail helpers for manual edits, discovery updates and merges."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any

from sqlalchemy.orm import Session

from app.models import Company, VerificationHistory


def stringify_value(value: Any) -> str | None:
    if value is None:
        return None
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, str):
        return value
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, (int, float)):
        return str(value)
    try:
        return json.dumps(value, ensure_ascii=False, default=str)
    except TypeError:
        return str(value)


def record_history(
    session: Session,
    company: Company,
    field_name: str,
    old_value: Any,
    new_value: Any,
    *,
    source: str,
    verification_status: str | None = None,
    note: str | None = None,
) -> VerificationHistory:
    entry = VerificationHistory(
        company_id=company.id,
        field_name=field_name,
        old_value=stringify_value(old_value),
        new_value=stringify_value(new_value),
        verification_status=verification_status or company.verification_status,
        verification_source=source,
        note=note,
        checked_at=datetime.now(timezone.utc),
    )
    session.add(entry)
    return entry


def mark_manual_field(company: Company, field_name: str) -> None:
    current = list(company.manual_fields or [])
    if field_name not in current:
        current.append(field_name)
        company.manual_fields = current


def is_manual_field(company: Company, field_name: str) -> bool:
    return field_name in set(company.manual_fields or [])


def utcnow() -> datetime:
    return datetime.now(timezone.utc)
