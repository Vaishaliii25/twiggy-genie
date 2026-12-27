"""Group orders: friends open a link and add their own dishes to the host's cart.

Friends need no account and can't order. A dish has to suit the friend who adds it and the host. It can
come from any restaurant, and each restaurant becomes its own order.
"""

import secrets
import time
from dataclasses import replace

from sqlalchemy import func, select

from . import service
from .auth import hash_token
from .catalog import Diner, Filters, blocked_reason, catalog
from .db import Cart, CartItem, Group, Guest, Order, Pick, Session, User, new_id
from .errors import Refusal
from .geo import CITIES
from .picks import open_group, picks_of
from .rules import canonical_allergens
from .schemas import (
    GroupDish,
    GroupMember,
    GroupMenu,
    GroupOrder,
    GroupView,
    HostGroup,
    RestaurantHit,
)

OPEN_SECONDS = 3 * 60 * 60
MAX_GUESTS = 20
SEARCH_RESULTS = 8  # restaurants


async def share(user_id: str) -> HostGroup:
    """Open the cart to friends, or return the group that is already open."""
    async with Session.begin() as db:
        await service.locked_cart(db, user_id)
        if await open_group(db, user_id) is None:
            now = time.time()
            db.add(
                Group(
                    id=secrets.token_urlsafe(12),
                    host_id=user_id,
                    order_ids=[],
                    created_at=now,
                    expires_at=now + OPEN_SECONDS,
                )
            )
    return await for_host(user_id)


async def for_host(user_id: str) -> HostGroup:
    async with Session() as db:
        group = await open_group(db, user_id)
        view = await _view(db, group) if group else None
    return HostGroup(group=view, cart=await service.view_cart(user_id))


async def stop(user_id: str) -> None:
    """Close the link. Dishes that friends added stay in the cart."""
    async with Session.begin() as db:
        await service.locked_cart(db, user_id)
        if group := await open_group(db, user_id):
            group.closed = True


async def join(code: str, name: str, diet: str, allergens: list[str]) -> dict[str, str]:
    token = f"twgg_{secrets.token_urlsafe(32)}"
    async with Session.begin() as db:
        group = await _find(db, code)
        await service.locked_cart(db, group.host_id)
        await _must_be_open(db, group)
        joined = await db.scalar(select(func.count(Guest.id)).where(Guest.group_id == group.id))
        if joined >= MAX_GUESTS:
            raise Refusal("GROUP_FULL", f"This group already has {MAX_GUESTS} friends.")
        guest = Guest(
            id=new_id("gst"),
            group_id=group.id,
            name=name,
            diet=diet,
            allergens=canonical_allergens(allergens),
            token_hash=hash_token(token),
        )
        db.add(guest)
        await db.flush()
        return {"guest_id": guest.id, "token": token}


async def for_friends(code: str) -> GroupView:
    async with Session() as db:
        return await _view(db, await _find(db, code))


async def menu(code: str, token: str, query: str = "", restaurant_id: str = "") -> GroupMenu:
    """Dishes that suit both this friend and the host.

    Searches every restaurant, or shows one restaurant's menu. With neither, it shows the menus of
    the restaurants already in the order, or good places to start.
    """
    async with Session() as db:
        group = await _find(db, code)
        guest = await _guest(db, group, token)
        host = await db.get_one(User, group.host_id)
        limits = service.diner_for(host, await db.get_one(Cart, group.host_id))
        rows = await db.scalars(
            select(CartItem.dish_id).where(CartItem.user_id == host.id).order_by(CartItem.id)
        )
        in_order = dict.fromkeys(catalog.dishes[dish_id].restaurant_id for dish_id in rows)
    both = replace(
        limits,
        diets=tuple(sorted({*limits.diets, guest.diet})),
        avoid=tuple(sorted({*limits.avoid, *guest.allergens})),
    )
    shown = [catalog.restaurant(restaurant_id).id] if restaurant_id else list(in_order)
    if query.strip() or not shown:
        found = catalog.search(Filters(query, limit=SEARCH_RESULTS), both)
        # The reason nothing matched could give away the host's allergies, so it isn't passed on.
        return GroupMenu(
            restaurants=found.restaurants or found.alternatives,
            nothing_matched=not found.match_count,
        )
    restaurants, hidden = [], 0
    for r in map(catalog.restaurants.get, shown):
        dishes = [
            catalog.dish_view(d, both) for d in catalog.menu[r.id] if not blocked_reason(d, both)
        ]
        hidden += len(catalog.menu[r.id]) - len(dishes)
        view = catalog.restaurant_view(r, both).model_dump()
        restaurants.append(RestaurantHit(**view, dishes=dishes))
    return GroupMenu(restaurants=restaurants, hidden=hidden)


async def set_dish(code: str, token: str, dish_id: str, quantity: int) -> GroupView:
    """Set how many of a dish this friend wants."""
    dish = catalog.dish(dish_id)
    async with Session.begin() as db:
        group = await _find(db, code)
        guest = await _guest(db, group, token)
        cart = await service.locked_cart(db, group.host_id)
        await _must_be_open(db, group)
        host = await db.get_one(User, group.host_id)
        restaurant = catalog.restaurants[dish.restaurant_id]
        if quantity:
            service.check_restaurant(restaurant, host)
            await service.check_restaurant_fits(db, host.id, restaurant)
            service.check_dish(dish, _diner(guest, host))
            # The host's allergies are theirs to share, so this doesn't say why.
            if blocked_reason(dish, service.diner_for(host, cart)):
                raise Refusal("NOT_FOR_HOST", f"{dish.name} doesn't suit everyone in this order.")

        pick = await db.scalar(
            select(Pick).where(Pick.guest_id == guest.id, Pick.dish_id == dish.id)
        )
        item = await db.scalar(
            select(CartItem).where(CartItem.user_id == host.id, CartItem.dish_id == dish.id)
        )
        change = quantity - (pick.quantity if pick else 0)
        total = (item.quantity if item else 0) + change
        if total > 0:
            service.check_quantity(total)
        if item is None and total > 0:
            db.add(CartItem(user_id=host.id, dish_id=dish.id, quantity=total))
        elif item and total > 0:
            item.quantity = total
        elif item:
            await db.delete(item)
        if pick is None and quantity:
            db.add(Pick(guest_id=guest.id, dish_id=dish.id, quantity=quantity))
        elif pick and quantity:
            pick.quantity = quantity
        elif pick:
            await db.delete(pick)
        await db.flush()
        return await _view(db, group)


async def _find(db, code: str) -> Group:
    group = await db.get(Group, code)
    if group is None:
        raise Refusal("NOT_FOUND", "This group link doesn't work. Ask for a new one.", 404)
    return group


async def _must_be_open(db, group: Group) -> None:
    """Call this after locking the cart, as the host may have just ordered."""
    await db.refresh(group)
    if group.closed or group.expires_at <= time.time():
        raise Refusal("GROUP_CLOSED", "This group order is closed.")


async def _guest(db, group: Group, token: str) -> Guest:
    guest = await db.scalar(
        select(Guest).where(Guest.group_id == group.id, Guest.token_hash == hash_token(token))
    )
    if guest is None:
        raise Refusal("NOT_IN_GROUP", "Join this group order first.", 401)
    return guest


def _diner(guest: Guest, host: User) -> Diner:
    lat, lng = CITIES[host.city]
    return Diner(host.city, lat, lng, (guest.diet,), tuple(guest.allergens))


async def _view(db, group: Group) -> GroupView:
    """What everyone with the link can see. It leaves out the address, diets and allergies."""
    host = await db.get_one(User, group.host_id)
    guests = await db.scalars(
        select(Guest).where(Guest.group_id == group.id).order_by(Guest.joined_at, Guest.id)
    )
    members = {g.id: GroupMember(guest_id=g.id, name=g.name) for g in guests}
    left: dict[str, int] = {}
    orders = []
    if group.order_ids:
        placed = [await db.get_one(Order, order_id) for order_id in group.order_ids]
        orders = await service.order_views(db, placed)
        left = {i.dish_id: i.quantity for order in orders for i in order.items}
    elif not group.closed:
        rows = await db.scalars(select(CartItem).where(CartItem.user_id == host.id))
        left = {i.dish_id: i.quantity for i in rows}
    if orders or not group.closed:
        for guest, pick in await picks_of(db, group):
            _add(members[guest.id], pick.dish_id, pick.quantity)
            left[pick.dish_id] = left.get(pick.dish_id, 0) - pick.quantity
    owner = GroupMember(guest_id=None, name=host.name or "The host")
    for dish_id, quantity in left.items():
        if quantity > 0:
            _add(owner, dish_id, quantity)
    everyone = [owner, *members.values()]
    over = group.closed or group.expires_at <= time.time()
    return GroupView(
        code=group.id,
        state="ordered" if orders else "closed" if over else "open",
        host=owner.name,
        members=everyone,
        total=sum(m.total for m in everyone),
        orders=[GroupOrder(**o.model_dump(include=set(GroupOrder.model_fields))) for o in orders],
    )


def _add(member: GroupMember, dish_id: str, quantity: int) -> None:
    dish = catalog.dishes[dish_id]
    line = GroupDish(
        dish_id=dish_id,
        name=dish.name,
        restaurant_name=catalog.restaurants[dish.restaurant_id].name,
        quantity=quantity,
        line_total=dish.price * quantity,
    )
    member.dishes.append(line)
    member.total += line.line_total
