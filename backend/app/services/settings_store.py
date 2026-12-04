from __future__ import annotations

from sqlalchemy.orm import Session

from ..config import settings
from ..models import AppSetting

DEFAULTS = {
    "company_name": "Your Company",
    "currency": settings.default_currency,
    "fiscal_year_start_month": "1",
}


def get_setting(db: Session, key: str) -> str:
    row = db.get(AppSetting, key)
    return row.value if row else DEFAULTS.get(key, "")


def set_setting(db: Session, key: str, value: str) -> None:
    db.merge(AppSetting(key=key, value=value))


def get_currency(db: Session) -> str:
    return get_setting(db, "currency") or "BDT"


def all_settings(db: Session) -> dict:
    return {k: get_setting(db, k) for k in DEFAULTS}
