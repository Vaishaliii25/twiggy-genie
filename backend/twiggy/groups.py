"""Group orders: friends open a link and add their own dishes to the host's cart.

Friends need no account and can't order. A dish has to suit the friend who adds it and the host.
"""

import secrets
import time

from sqlalchemy import func, select

from . import service
from .auth import hash_token
from .catalog import Diner, blocked_reason, catalog
from .db import Cart, CartItem, Group, Guest, Order, Pick, Session, User, new_id
from .errors import Refusal
from .geo import CITIES
from .picks import open_group, picks_of
from .rules import canonical_allergens
from .schemas import GroupDish, GroupMember, GroupMenu, GroupView, HostGroup

OPEN_SECONDS = 3 * 60 * 60
MAX_GUESTS = 20


async def share(user_id: str) -> HostGroup:
    """Open the cart to friends, or return the group that is already open."""
    async with Session.begin() as db:
        cart = await service.locked_cart(db, user_id)
        if await open_group(db, user_id) is None:
            if not cart.restaurant_id:
                raise Refusal("CART_EMPTY", "Add a dish first, so friends know the restaurant.")
            now = time.time()
            db.add(
                Group(
                    id=secrets.token_urlsafe(12),
                    host_id=user_id,
                    restaurant_id=cart.restaurant_id,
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


async def menu(code: str, token: str) -> GroupMenu:
    """Dishes that suit both this friend and the host."""
    async with Session() as db:
        group = await _find(db, code)
        guest = await _guest(db, group, token)
        host = await db.get_one(User, group.host_id)
        cart = await db.get_one(Cart, group.host_id)
    restaurant_id = cart.restaurant_id or group.restaurant_id
    diners = [service.diner_for(host, cart), _diner(guest, host)]
    dishes = catalog.menu[restaurant_id]
    suitable = [d for d in dishes if not any(blocked_reason(d, diner) for diner in diners)]
    return GroupMenu(
        dishes=[catalog.dish_view(d, diners[0]) for d in suitable],
        hidden=len(dishes) - len(suitable),
    )


async def set_dish(code: str, token: str, dish_id: str, quantity: int) -> GroupView:
    """Set how many of a dish this friend wants."""
    dish = catalog.dish(dish_id)
    async with Session.begin() as db:
        group = await _find(db, code)
        guest = await _guest(db, group, token)
        cart = await service.locked_cart(db, group.host_id)
        await _must_be_open(db, group)
        host = await db.get_one(User, group.host_id)
        restaurant = catalog.restaurants[cart.restaurant_id or group.restaurant_id]
        if quantity:
            if dish.restaurant_id != restaurant.id:
                raise Refusal("WRONG_RESTAURANT", f"This order is from {restaurant.name}.")
            service.check_restaurant(restaurant, host)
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
        left = await db.scalar(select(func.count(CartItem.id)).where(CartItem.user_id == host.id))
        # Limits the host stated for this order stay, even while the cart is empty.
        cart.restaurant_id = restaurant.id if left else None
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
    cart = await db.get_one(Cart, group.host_id)
    guests = await db.scalars(
        select(Guest).where(Guest.group_id == group.id).order_by(Guest.joined_at, Guest.id)
    )
    members = {g.id: GroupMember(guest_id=g.id, name=g.name) for g in guests}
    left: dict[str, int] = {}
    restaurant_id = group.restaurant_id
    order = None
    if group.order_id:
        placed = await db.get_one(Order, group.order_id)
        order = (await service.order_views(db, [placed]))[0]
        restaurant_id = order.restaurant_id
        left = {i.dish_id: i.quantity for i in order.items}
    elif not group.closed:
        restaurant_id = cart.restaurant_id or restaurant_id
        rows = await db.scalars(select(CartItem).where(CartItem.user_id == host.id))
        left = {i.dish_id: i.quantity for i in rows}
    if order or not group.closed:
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
        state="ordered" if order else "closed" if over else "open",
        host=owner.name,
        restaurant_name=catalog.restaurants[restaurant_id].name,
        members=everyone,
        total=sum(m.total for m in everyone),
        order_status=order.status if order else None,
        eta_minutes=order.eta_minutes if order else None,
    )


def _add(member: GroupMember, dish_id: str, quantity: int) -> None:
    dish = catalog.dishes[dish_id]
    line = GroupDish(
        dish_id=dish_id, name=dish.name, quantity=quantity, line_total=dish.price * quantity
    )
    member.dishes.append(line)
    member.total += line.line_total
