"""Who added which dish to a shared cart. See groups.py for sharing it."""

import time

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from .db import Group, Guest, Order, Pick


async def open_group(db: AsyncSession, host_id: str) -> Group | None:
    return await db.scalar(
        select(Group)
        .where(Group.host_id == host_id, Group.closed.is_(False), Group.expires_at > time.time())
        .order_by(Group.created_at.desc())
        .limit(1)
    )


async def picks_of(db: AsyncSession, group: Group) -> list[tuple[Guest, Pick]]:
    """Every friend's dishes, oldest first."""
    rows = await db.execute(
        select(Guest, Pick)
        .join(Pick, Pick.guest_id == Guest.id)
        .where(Guest.group_id == group.id)
        .order_by(Pick.id)
    )
    return [tuple(row) for row in rows]


async def friends_dishes(db: AsyncSession, host_id: str) -> int:
    """How many dishes in this user's cart were added by friends."""
    group = await open_group(db, host_id)
    return sum(p.quantity for _, p in await picks_of(db, group)) if group else 0


async def host_changed(db: AsyncSession, host_id: str, dish_id: str, quantity: int) -> None:
    """The host lowered a dish's quantity. Take the difference from the newest picks."""
    if (group := await open_group(db, host_id)) is None:
        return
    picks = [p for _, p in await picks_of(db, group) if p.dish_id == dish_id]
    extra = sum(p.quantity for p in picks) - quantity
    for pick in reversed(picks):
        if extra <= 0:
            return
        taken = min(extra, pick.quantity)
        extra -= taken
        if taken == pick.quantity:
            await db.delete(pick)
        else:
            pick.quantity -= taken


async def ordered(db: AsyncSession, host_id: str, orders: list[Order]) -> None:
    """The cart has been ordered, so friends can follow it but not add to it."""
    if group := await open_group(db, host_id):
        group.closed, group.order_ids = True, [o.id for o in orders]
