"""Administrator-managed settings, stored in ``app_settings`` with defaults from the
environment."""

from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.db.models import AppSetting


def current_threshold(db: Session) -> int:
    """Overrun risk (0..100) at or above which open tasks are e-mailed."""
    stored = db.get(AppSetting, "alert_threshold")
    return int(stored.value) if stored else get_settings().alert_threshold


def current_capacity(db: Session) -> float:
    """Productive hours one person spends on planned work per working day."""
    stored = db.get(AppSetting, "capacity_hours_per_day")
    return float(stored.value) if stored else get_settings().capacity_hours_per_day


def save_setting(db: Session, key: str, value: object) -> None:
    row = db.get(AppSetting, key)
    if row is None:
        db.add(AppSetting(key=key, value=str(value)))
    else:
        row.value = str(value)
