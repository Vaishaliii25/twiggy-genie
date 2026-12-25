"""Order lifecycle.

Status is derived from the time since the order was placed, so no background job is needed.
"""

from typing import Literal

from .config import settings

Status = Literal["PLACED", "ACCEPTED", "PREPARING", "OUT_FOR_DELIVERY", "DELIVERED", "CANCELLED"]

TIMELINE: tuple[tuple[Status, int], ...] = (
    ("PLACED", 0),
    ("ACCEPTED", 15),
    ("PREPARING", 60),
    ("OUT_FOR_DELIVERY", 105),
    ("DELIVERED", 165),
)
CANCELLABLE: tuple[Status, ...] = ("PLACED", "ACCEPTED")


def history(placed_at: float, cancelled_at: float | None, now: float) -> list[tuple[Status, float]]:
    until = now if cancelled_at is None else cancelled_at
    events = [
        (status, placed_at + seconds / settings.simulator_speed)
        for status, seconds in TIMELINE
        if placed_at + seconds / settings.simulator_speed <= until
    ] or [("PLACED", placed_at)]
    if cancelled_at is not None:
        events.append(("CANCELLED", cancelled_at))
    return events


def status(placed_at: float, cancelled_at: float | None, now: float) -> Status:
    return history(placed_at, cancelled_at, now)[-1][0]
