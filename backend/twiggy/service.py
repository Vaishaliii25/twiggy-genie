"""Search, cart, preview and orders, with the diet, allergen and confirmation rules."""

import hashlib
import json
import time
from collections import Counter
from datetime import datetime

from sqlalchemy import delete, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from . import simulator
from .catalog import Diner, Filters, blocked_reason, catalog
from .config import settings
from .db import Cart, CartItem, Confirmation, Dish, Order, OrderItem, Restaurant, Session, User
from .errors import Refusal
from .geo import travel_minutes
from .mealtime import meal_at
from .picks import friends_dishes, host_changed, open_group, ordered
from .rules import canonical_allergens
from .schemas import (
    CartLine,
    CartView,
    Menu,
    MenuDish,
    OrderHistory,
    OrderPreview,
    OrderView,
    Outlet,
    PlacedOrder,
    Profile,
    SearchResult,
    StatusEvent,
    Suggestion,
    Suggestions,
    UsualDish,
)

MAX_QUANTITY = 20
MAX_RESTAURANTS = 5  # in a cart shared with friends
ROLLING_WINDOW_SECONDS = 30 * 60


def profile_view(user: User) -> Profile:
    fields = ("name", "email", "city", "address", "diet", "allergens", "budget")
    return Profile(user_id=user.id, **{f: getattr(user, f) for f in fields})


def diner_for(
    user: User, cart: Cart | None = None, avoid: list[str] | None = None, diet: str | None = None
) -> Diner:
    """Combine the profile with extra limits. Extra limits can only make it stricter."""
    allergens = {
        *user.allergens,
        *canonical_allergens(avoid),
        *(cart.avoid_allergens if cart else ()),
    }
    diets = {user.diet, diet, cart.diet if cart else None} - {None}
    return Diner(user.city, user.lat, user.lng, tuple(sorted(diets)), tuple(sorted(allergens)))


async def _user(db: AsyncSession, user_id: str) -> User:
    return await db.get_one(User, user_id)


async def locked_cart(db: AsyncSession, user_id: str) -> Cart:
    return await db.get_one(Cart, user_id, with_for_update=True)


async def _items(db: AsyncSession, user_id: str) -> list[tuple[CartItem, Dish]]:
    rows = await db.execute(
        select(CartItem, Dish)
        .join(Dish, Dish.id == CartItem.dish_id)
        .where(CartItem.user_id == user_id)
        .order_by(CartItem.id)
    )
    return [tuple(row) for row in rows]


def _by_restaurant(items: list[tuple[CartItem, Dish]]) -> dict[str, list[tuple[CartItem, Dish]]]:
    groups: dict[str, list[tuple[CartItem, Dish]]] = {}
    for item, dish in items:
        groups.setdefault(dish.restaurant_id, []).append((item, dish))
    return groups


def _outlet(restaurant_id: str, items: list[tuple[CartItem, Dish]], user: User) -> Outlet:
    restaurant = catalog.restaurants[restaurant_id]
    travel = travel_minutes(restaurant.lat, restaurant.lng, user.lat, user.lng)
    return Outlet(
        restaurant_id=restaurant.id,
        restaurant_name=restaurant.name,
        total=sum(d.price * i.quantity for i, d in items),
        eta_minutes=max(d.prep_minutes for _, d in items) + travel,
    )


async def _cart_view(db: AsyncSession, user: User) -> CartView:
    items = await _items(db, user.id)
    if not items:
        return CartView()
    outlets = [_outlet(rid, lines, user) for rid, lines in _by_restaurant(items).items()]
    total = sum(o.total for o in outlets)
    warnings = []
    if user.budget and total > user.budget:
        warnings.append(
            f"₹{total} is ₹{total - user.budget} over the user's usual budget of ₹{user.budget}."
        )
    if await open_group(db, user.id):
        added = await friends_dishes(db, user.id)
        warnings.append(
            f"This cart is shared with friends, who added {added} of its dishes. "
            "It can have dishes from several restaurants."
        )
    if len(outlets) > 1:
        warnings.append(f"This will be placed as {len(outlets)} orders, one for each restaurant.")
    names = [o.restaurant_name for o in outlets]
    return CartView(
        restaurant_id=outlets[0].restaurant_id,
        restaurant_name=" and ".join([", ".join(names[:-1]), names[-1]] if names[1:] else names),
        items=[
            CartLine(
                dish_id=d.id,
                restaurant_id=d.restaurant_id,
                name=d.name,
                unit_price=d.price,
                quantity=i.quantity,
                line_total=d.price * i.quantity,
                spice_level=d.spice_level,
            )
            for i, d in items
        ],
        total=total,
        eta_minutes=max(o.eta_minutes for o in outlets),
        outlets=outlets if len(outlets) > 1 else [],
        warnings=warnings,
    )


async def _reset_cart(db: AsyncSession, cart: Cart) -> None:
    await db.execute(delete(CartItem).where(CartItem.user_id == cart.user_id))
    cart.diet, cart.avoid_allergens = None, []


def check_restaurant(restaurant: Restaurant, user: User) -> None:
    if restaurant.city != user.city:
        raise Refusal(
            "OUT_OF_DELIVERY_AREA",
            f"{restaurant.name} is in {restaurant.city}. The user's address is in {user.city}.",
        )
    if not restaurant.is_open:
        raise Refusal("RESTAURANT_CLOSED", f"{restaurant.name} is closed and can't take orders.")


def check_dish(dish: Dish, diner: Diner) -> None:
    if reason := blocked_reason(dish, diner):
        raise Refusal(
            "ALLERGEN_BLOCKED" if "contains" in reason else "DIET_BLOCKED",
            f"{dish.name} can't be ordered: {reason}. This can't be overridden.",
            alternatives=[
                {"dish_id": d.dish_id, "name": d.name, "price": d.price}
                for d in catalog.safe_dishes(dish.restaurant_id, diner)
            ],
        )


async def search(
    user_id: str,
    filters: Filters,
    avoid_allergens: list[str] | None = None,
    diet: str | None = None,
) -> SearchResult:
    async with Session() as db:
        user = await _user(db, user_id)
    return catalog.search(filters, diner_for(user, None, avoid_allergens, diet))


async def suggestions(user_id: str, now: datetime) -> Suggestions:
    """Dishes for this time of day, within the user's profile and budget."""
    async with Session() as db:
        user = await _user(db, user_id)
    meal = meal_at(now)
    return Suggestions(
        meal=meal.name,
        dishes=[
            Suggestion(**dish.model_dump(), restaurant_name=restaurant.name)
            for restaurant, dish in catalog.suggest(meal.search, user.budget, diner_for(user))
        ],
    )


async def get_menu(
    user_id: str,
    restaurant_id: str,
    avoid_allergens: list[str] | None = None,
    diet: str | None = None,
) -> Menu:
    async with Session() as db:
        user = await _user(db, user_id)
    diner = diner_for(user, None, avoid_allergens, diet)
    restaurant = catalog.restaurant(restaurant_id)
    unavailable = None
    try:
        check_restaurant(restaurant, user)
    except Refusal as refusal:
        unavailable = refusal.message
    dishes = []
    for d in catalog.menu[restaurant.id]:
        reason = unavailable or blocked_reason(d, diner)
        view = catalog.dish_view(d, diner).model_dump()
        dishes.append(MenuDish(**view, can_order=reason is None, blocked_reason=reason))
    return Menu(restaurant=catalog.restaurant_view(restaurant, diner), dishes=dishes)


async def view_cart(user_id: str) -> CartView:
    async with Session() as db:
        return await _cart_view(db, await _user(db, user_id))


async def add_to_cart(
    user_id: str,
    dish_id: str,
    quantity: int = 1,
    restaurant_id: str | None = None,
    avoid_allergens: list[str] | None = None,
    diet: str | None = None,
    replace_cart: bool = False,
) -> CartView:
    dish_id = catalog.dish(dish_id).id
    async with Session.begin() as db:
        user, cart = await _user(db, user_id), await locked_cart(db, user_id)
        dish = await db.get_one(Dish, dish_id)
        restaurant = await db.get_one(Restaurant, dish.restaurant_id)
        if restaurant_id and restaurant_id.strip().upper() != restaurant.id:
            raise Refusal(
                "WRONG_RESTAURANT", f"{dish.name} ({dish.id}) is sold by {restaurant.id}."
            )
        check_restaurant(restaurant, user)
        if replace_cart and await friends_dishes(db, user_id):
            raise Refusal(
                "FRIENDS_ADDED_DISHES",
                "Friends have added dishes to this cart, so it can't be replaced. Retry without "
                "replace_cart. To start over, the user has to stop the group order in the app.",
            )
        if replace_cart:  # keeps the limits stated for this order
            await db.execute(delete(CartItem).where(CartItem.user_id == user_id))
        diner = diner_for(user, cart, avoid_allergens, diet)
        check_dish(dish, diner)
        await check_restaurant_fits(db, user_id, restaurant)
        item = await db.scalar(
            select(CartItem).where(CartItem.user_id == user_id, CartItem.dish_id == dish.id)
        )
        check_quantity((item.quantity if item else 0) + quantity)
        if item:
            item.quantity += quantity
        else:
            db.add(CartItem(user_id=user_id, dish_id=dish.id, quantity=quantity))
        cart.avoid_allergens = sorted(
            {*cart.avoid_allergens, *canonical_allergens(avoid_allergens)}
        )
        cart.diet = diet or cart.diet
        await db.flush()
        return await _cart_view(db, user)


async def check_restaurant_fits(db: AsyncSession, user_id: str, restaurant: Restaurant) -> None:
    """A cart has one restaurant, unless it is shared with friends."""
    in_cart = _by_restaurant(await _items(db, user_id))
    if not in_cart or restaurant.id in in_cart:
        return
    if await open_group(db, user_id) is None:
        raise Refusal(
            "DIFFERENT_RESTAURANT",
            "An order comes from one restaurant, and the cart has another one's dishes. "
            "Ask the user, then retry with replace_cart=true to start over.",
            cart_restaurant=catalog.restaurants[next(iter(in_cart))].name,
        )
    if len(in_cart) >= MAX_RESTAURANTS:
        raise Refusal(
            "TOO_MANY_RESTAURANTS",
            f"A shared cart can have {MAX_RESTAURANTS} restaurants. Choose from one already in it.",
        )


def check_quantity(quantity: int) -> None:
    if not 1 <= quantity <= MAX_QUANTITY:
        raise Refusal(
            "BAD_QUANTITY", f"Quantity per dish must be between 1 and {MAX_QUANTITY}.", 422
        )


async def update_cart_item(user_id: str, dish_id: str, quantity: int) -> CartView:
    dish_id = catalog.dish(dish_id).id
    async with Session.begin() as db:
        user, cart = await _user(db, user_id), await locked_cart(db, user_id)
        item = await db.scalar(
            select(CartItem).where(CartItem.user_id == user_id, CartItem.dish_id == dish_id)
        )
        if item is None:
            raise Refusal("NOT_IN_CART", "That dish isn't in the cart. Use add_to_cart.", 404)
        if quantity == 0:
            await db.delete(item)
        else:
            check_quantity(quantity)
            item.quantity = quantity
        await host_changed(db, user_id, dish_id, quantity)
        await db.flush()
        if not await _items(db, user_id):
            await _reset_cart(db, cart)
        return await _cart_view(db, user)


def _fingerprint(items: list[tuple[CartItem, Dish]], user: User) -> str:
    content = [sorted((d.id, i.quantity, d.price) for i, d in items), user.address, user.city]
    return hashlib.sha256(json.dumps(content).encode()).hexdigest()


async def _recheck(db: AsyncSession, user: User, diner: Diner):
    """Check the cart again using current database rows."""
    items = await _items(db, user.id)
    if not items:
        raise Refusal("CART_EMPTY", "The cart is empty. Add a dish first.")
    for restaurant_id in _by_restaurant(items):
        check_restaurant(await db.get_one(Restaurant, restaurant_id), user)
    for _, dish in items:
        check_dish(dish, diner)
    return items


async def _second_yes_reason(db: AsyncSession, user: User, total: int) -> str | None:
    """Why this total needs a second confirmation, or None if it doesn't.

    The high-value limit counts recent orders too, so a large order can't be split to avoid it.
    """
    recent = await db.scalar(
        select(func.coalesce(func.sum(Order.total), 0)).where(
            Order.user_id == user.id,
            Order.cancelled_at.is_(None),
            Order.placed_at > time.time() - ROLLING_WINDOW_SECONDS,
        )
    )
    if total + recent > settings.high_value_rupees:
        return f"takes this user over ₹{settings.high_value_rupees}"
    if user.budget and total > user.budget:
        return f"is over the user's usual budget of ₹{user.budget}"
    return None


async def _confirmation(
    db: AsyncSession, user_id: str, fingerprint: str, total: int, step: int
) -> Confirmation:
    await db.execute(
        update(Confirmation)
        .where(Confirmation.user_id == user_id, Confirmation.state == "active")
        .values(state="superseded")
    )
    confirmation = Confirmation(
        user_id=user_id,
        fingerprint=fingerprint,
        total=total,
        step=step,
        expires_at=time.time() + settings.confirmation_minutes * 60,
    )
    db.add(confirmation)
    await db.flush()
    return confirmation


async def preview_order(
    user_id: str,
    max_total: int | None = None,
    max_eta_minutes: int | None = None,
    avoid_allergens: list[str] | None = None,
    diet: str | None = None,
) -> OrderPreview:
    async with Session.begin() as db:
        user, cart = await _user(db, user_id), await locked_cart(db, user_id)
        items = await _recheck(db, user, diner_for(user, cart, avoid_allergens, diet))
        view = await _cart_view(db, user)
        if max_total is not None and view.total > max_total:
            raise Refusal(
                "OVER_STATED_LIMIT",
                f"The cart is ₹{view.total}, over the ₹{max_total} the user asked for. "
                "Change the cart, or ask the user whether to go over.",
                total=view.total,
            )
        if max_eta_minutes is not None and view.eta_minutes > max_eta_minutes:
            raise Refusal(
                "TOO_SLOW",
                f"Delivery takes {view.eta_minutes} minutes, over the {max_eta_minutes} the user "
                "asked for. Change the cart, or ask the user whether that's fine.",
                eta_minutes=view.eta_minutes,
            )
        second = await _second_yes_reason(db, user, view.total)
        confirmation = await _confirmation(db, user_id, _fingerprint(items, user), view.total, 1)
        return OrderPreview(
            confirmation_id=confirmation.id,
            expires_in_seconds=settings.confirmation_minutes * 60,
            cart=view,
            delivery_address=user.address,
            needs_second_confirmation=second is not None,
            next_step="Show this to the user and wait for a clear yes. Only then call place_order "
            "with this confirmation_id.",
        )


async def place_order(user_id: str, confirmation_id: str) -> OrderView:
    async with Session.begin() as db:
        user, cart = await _user(db, user_id), await locked_cart(db, user_id)
        confirmation = await db.get(Confirmation, confirmation_id.strip())
        if confirmation is None or confirmation.user_id != user_id:
            raise Refusal(
                "INVALID_CONFIRMATION", "Unknown confirmation id. Call preview_order first.", 404
            )
        if confirmation.state != "active":
            raise Refusal(
                "CONFIRMATION_" + confirmation.state.upper(),
                "This confirmation id can't be used again. Call preview_order for a new one.",
            )
        if confirmation.expires_at <= time.time():
            raise Refusal(
                "CONFIRMATION_EXPIRED", "The preview has expired. Call preview_order again."
            )

        items = await _recheck(db, user, diner_for(user, cart))
        if _fingerprint(items, user) != confirmation.fingerprint:
            raise Refusal(
                "CART_CHANGED",
                "The cart or a price changed after the preview. Call preview_order again.",
            )
        total = confirmation.total
        reason = await _second_yes_reason(db, user, total) if confirmation.step == 1 else None
        if reason:
            second = await _confirmation(db, user_id, confirmation.fingerprint, total, 2)
            # Raised after the transaction, otherwise the new confirmation is rolled back.
            refusal = Refusal(
                "SECOND_CONFIRMATION_REQUIRED",
                f"NOT placed. ₹{total} {reason}, so it needs a second yes. Ask the user "
                "again, and only after that new yes call place_order with the new confirmation_id.",
                confirmation_id=second.id,
                total=total,
            )
        else:
            refusal = None
            confirmation.state = "used"
            orders = await _split_into_orders(db, user, confirmation, items)
            await ordered(db, user_id, orders)
            await _reset_cart(db, cart)
            await db.flush()
            placed, *others = await order_views(db, orders)
            placed.also_placed = [PlacedOrder(**o.model_dump(include=_PLACED)) for o in others]
    if refusal:
        raise refusal
    return placed


_PLACED = set(PlacedOrder.model_fields)


async def _split_into_orders(
    db: AsyncSession, user: User, confirmation: Confirmation, items: list[tuple[CartItem, Dish]]
) -> list[Order]:
    """One order for each restaurant, all in the caller's transaction, so it's all or none."""
    orders, now = [], time.time()
    for restaurant_id, lines in _by_restaurant(items).items():
        outlet = _outlet(restaurant_id, lines, user)
        if orders:  # every order has its own confirmation, so the same one can't be used twice
            confirmation = Confirmation(
                user_id=user.id,
                fingerprint=confirmation.fingerprint,
                total=outlet.total,
                step=confirmation.step,
                state="used",
                expires_at=now,
            )
            db.add(confirmation)
            await db.flush()
        order = Order(
            user_id=user.id,
            restaurant_id=restaurant_id,
            confirmation_id=confirmation.id,
            address=user.address,
            total=outlet.total,
            eta_minutes=outlet.eta_minutes,
            placed_at=now,
        )
        db.add(order)
        await db.flush()
        for item, dish in lines:
            db.add(
                OrderItem(
                    order_id=order.id,
                    dish_id=dish.id,
                    name=dish.name,
                    price=dish.price,
                    quantity=item.quantity,
                )
            )
        orders.append(order)
    return orders


async def order_views(db: AsyncSession, orders: list[Order]) -> list[OrderView]:
    now = time.time()
    lines: dict[str, list[CartLine]] = {o.id: [] for o in orders}
    rows = await db.scalars(
        select(OrderItem).where(OrderItem.order_id.in_(lines)).order_by(OrderItem.id)
    )
    for i in rows:
        lines[i.order_id].append(
            CartLine(
                dish_id=i.dish_id,
                restaurant_id=catalog.dishes[i.dish_id].restaurant_id,
                name=i.name,
                unit_price=i.price,
                quantity=i.quantity,
                line_total=i.price * i.quantity,
                spice_level=catalog.dishes[i.dish_id].spice_level,
            )
        )
    views = []
    for o in orders:
        events = simulator.history(o.placed_at, o.cancelled_at, now)
        views.append(
            OrderView(
                order_id=o.id,
                status=events[-1][0],
                restaurant_id=o.restaurant_id,
                restaurant_name=catalog.restaurants[o.restaurant_id].name,
                items=lines[o.id],
                total=o.total,
                delivery_address=o.address,
                placed_at=o.placed_at,
                eta_minutes=o.eta_minutes,
                can_cancel=events[-1][0] in simulator.CANCELLABLE,
                history=[StatusEvent(status=s, at=at) for s, at in events],
            )
        )
    return views


async def _find_order(db: AsyncSession, user_id: str, order_id: str | None, lock=False) -> Order:
    query = select(Order).where(Order.user_id == user_id).order_by(Order.placed_at.desc()).limit(1)
    if order_id:
        query = query.where(Order.id == order_id.strip())
    order = await db.scalar(query.with_for_update() if lock else query)
    if order is None:
        raise Refusal("NOT_FOUND", "No such order for this user.", 404)
    return order


async def track_order(user_id: str, order_id: str | None = None) -> OrderView:
    async with Session() as db:
        return (await order_views(db, [await _find_order(db, user_id, order_id)]))[0]


async def cancel_order(user_id: str, order_id: str) -> OrderView:
    async with Session.begin() as db:
        order = await _find_order(db, user_id, order_id, lock=True)
        now = time.time()
        status = simulator.status(order.placed_at, order.cancelled_at, now)
        if status not in simulator.CANCELLABLE:
            raise Refusal("TOO_LATE_TO_CANCEL", f"The order is {status} and can't be cancelled.")
        order.cancelled_at = now
        await db.flush()
        return (await order_views(db, [order]))[0]


async def order_history(user_id: str, limit: int = 5) -> OrderHistory:
    async with Session() as db:
        user = await _user(db, user_id)
        orders = list(
            await db.scalars(
                select(Order)
                .where(Order.user_id == user_id)
                .order_by(Order.placed_at.desc())
                .limit(50)
            )
        )
        views = await order_views(db, orders)
    diner = diner_for(user)
    counts: Counter[str] = Counter()
    for view in views:
        if view.status != "CANCELLED":
            counts.update({line.dish_id: line.quantity for line in view.items})
    usual = []
    for dish_id, times in counts.most_common(3):
        dish = catalog.dishes[dish_id]
        restaurant = catalog.restaurants[dish.restaurant_id]
        usual.append(
            UsualDish(
                dish_id=dish_id,
                name=dish.name,
                restaurant_name=restaurant.name,
                times_ordered=times,
                can_order=restaurant.is_open
                and restaurant.city == user.city
                and blocked_reason(dish, diner) is None,
            )
        )
    return OrderHistory(orders=views[:limit], usual=usual)
