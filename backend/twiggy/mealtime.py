"""Which meal it is now. All six cities share India's time zone."""

from dataclasses import dataclass
from datetime import datetime
from zoneinfo import ZoneInfo

INDIA = ZoneInfo("Asia/Kolkata")


@dataclass(frozen=True)
class Meal:
    name: str
    search: str  # a word the search understands


_BREAKFAST = Meal("breakfast", "breakfast")
_LUNCH = Meal("lunch", "lunch")
_SNACK = Meal("an evening snack", "snack")
_DINNER = Meal("dinner", "dinner")
_LATE = Meal("a late-night bite", "light")


def now_in_india() -> datetime:
    return datetime.now(INDIA)


def meal_at(now: datetime) -> Meal:
    hour = now.astimezone(INDIA).hour
    if hour < 5 or hour >= 23:
        return _LATE
    if hour < 11:
        return _BREAKFAST
    if hour < 16:
        return _LUNCH
    return _SNACK if hour < 19 else _DINNER
