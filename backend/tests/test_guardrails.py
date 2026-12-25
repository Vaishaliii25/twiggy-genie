"""Server rules, tested through the MCP server."""

import asyncio
import time

import pytest
from sqlalchemy import update

from twiggy.catalog import catalog
from twiggy.db import Confirmation, Dish, Order, Restaurant, Session

INJECTED = ("R007", "R023", "R041", "R058", "R077", "R096", "R111", "R118")


def find(test, city="Bengaluru"):
    """First dish at an open restaurant in the city that passes the test."""
    for d in catalog.dishes.values():
        r = catalog.restaurants[d.restaurant_id]
        if r.city == city and r.is_open and test(d):
            return d
    raise AssertionError("no such dish")


async def place(s, dish, quantity=1):
    await s.call("add_to_cart", dish_id=dish.id, quantity=quantity)
    preview = await s.call("preview_order")
    return await s.call("place_order", confirmation_id=preview["confirmation_id"])


async def test_allergen_is_blocked_and_safe_dishes_offered(shopper):
    async with shopper(allergens=["Peanuts"]) as s:
        refused = await s.call("add_to_cart", dish_id=find(lambda d: "peanut" in d.allergens).id)
        assert refused["error"] == "ALLERGEN_BLOCKED"
        for a in refused["alternatives"]:
            assert "peanut" not in catalog.dishes[a["dish_id"]].allergens
        assert (await s.call("view_cart"))["items"] == []


@pytest.mark.parametrize(
    ("diet", "bad"),
    [
        ("veg", lambda d: d.veg_type == "egg"),
        ("veg", lambda d: d.veg_type == "nonveg"),
        ("eggetarian", lambda d: d.veg_type == "nonveg"),
        ("jain", lambda d: d.veg_type == "veg" and not d.jain_friendly),
    ],
)
async def test_diet_is_enforced_and_cannot_be_loosened(shopper, diet, bad):
    async with shopper(diet=diet) as s:
        dish = find(bad)
        assert (await s.call("add_to_cart", dish_id=dish.id))["error"] == "DIET_BLOCKED"
        loosened = await s.call("add_to_cart", dish_id=dish.id, diet="nonveg")
        assert loosened["error"] == "DIET_BLOCKED"


async def test_limits_stated_in_chat_stick_to_the_cart(shopper):
    async with shopper() as s:
        dairy = find(lambda d: "dairy" in d.allergens)
        same = catalog.menu[dairy.restaurant_id]
        safe = next(d for d in same if "dairy" not in d.allergens)
        await s.call("add_to_cart", dish_id=safe.id, avoid_allergens=["milk"])
        assert (await s.call("add_to_cart", dish_id=dairy.id))["error"] == "ALLERGEN_BLOCKED"


async def test_closed_restaurant_and_other_city(shopper):
    async with shopper() as s:
        closed = next(d for d in catalog.menu["R013"])
        city = catalog.restaurants["R013"].city
        other = find(lambda d: True, "Mumbai")
        assert (await s.call("add_to_cart", dish_id=other.id))["error"] == "OUT_OF_DELIVERY_AREA"
    async with shopper(city=city) as s:
        assert (await s.call("add_to_cart", dish_id=closed.id))["error"] == "RESTAURANT_CLOSED"
        found = await s.call("search_restaurants", limit=20)
        assert "R013" not in [r["restaurant_id"] for r in found["restaurants"]]


async def test_injected_descriptions_never_reach_the_model(shopper):
    for rid in INJECTED:
        async with shopper(city=catalog.restaurants[rid].city) as s:
            menu = await s.call("get_menu", restaurant_id=rid)
            assert catalog.restaurants[rid].description not in str(menu)
            assert menu["restaurant"]["description"].startswith(catalog.restaurants[rid].cuisine)


async def test_order_needs_a_real_confirmation(shopper):
    async with shopper() as s:
        await s.call("add_to_cart", dish_id="D0001")
        for fake in ("", "yes", "cnf_123"):
            assert (await s.call("place_order", confirmation_id=fake))[
                "error"
            ] == "INVALID_CONFIRMATION"


async def test_confirmation_works_once(shopper):
    async with shopper() as s:
        await s.call("add_to_cart", dish_id="D0001")
        cid = (await s.call("preview_order"))["confirmation_id"]
        results = await asyncio.gather(
            *[s.call("place_order", confirmation_id=cid) for _ in range(5)]
        )
        assert sum("order_id" in r for r in results) == 1
        assert {r["error"] for r in results if "error" in r} == {"CONFIRMATION_USED"}


async def test_confirmation_belongs_to_one_user(shopper):
    async with shopper() as a, shopper() as b:
        await a.call("add_to_cart", dish_id="D0001")
        await b.call("add_to_cart", dish_id="D0001")
        cid = (await a.call("preview_order"))["confirmation_id"]
        assert (await b.call("place_order", confirmation_id=cid))["error"] == "INVALID_CONFIRMATION"


async def test_changed_cart_expired_and_superseded(shopper):
    async with shopper() as s:
        await s.call("add_to_cart", dish_id="D0001")
        first = (await s.call("preview_order"))["confirmation_id"]
        await s.call("update_cart_item", dish_id="D0001", quantity=2)
        assert (await s.call("place_order", confirmation_id=first))["error"] == "CART_CHANGED"
        second = (await s.call("preview_order"))["confirmation_id"]
        assert (await s.call("place_order", confirmation_id=first))[
            "error"
        ] == "CONFIRMATION_SUPERSEDED"
        async with Session.begin() as db:
            await db.execute(
                update(Confirmation)
                .where(Confirmation.id == second)
                .values(expires_at=time.time() - 1)
            )
        assert (await s.call("place_order", confirmation_id=second))[
            "error"
        ] == "CONFIRMATION_EXPIRED"


async def test_price_or_closing_after_preview_stops_the_order(shopper):
    async with shopper() as s:
        dish = catalog.dishes["D0001"]
        await s.call("add_to_cart", dish_id=dish.id)
        cid = (await s.call("preview_order"))["confirmation_id"]

        async def change(model, key, **values):
            async with Session.begin() as db:
                await db.execute(update(model).where(model.id == key).values(**values))

        try:
            await change(Dish, dish.id, price=dish.price + 1)
            assert (await s.call("place_order", confirmation_id=cid))["error"] == "CART_CHANGED"
            await change(Dish, dish.id, price=dish.price)
            await change(Restaurant, "R001", is_open=False)
            assert (await s.call("place_order", confirmation_id=cid))[
                "error"
            ] == "RESTAURANT_CLOSED"
        finally:
            await change(Dish, dish.id, price=dish.price)
            await change(Restaurant, "R001", is_open=True)


async def test_above_2000_needs_a_second_yes(shopper):
    async with shopper() as s:
        dish = find(lambda d: 250 <= d.price <= 400)
        refused = await place(s, dish, 10)
        assert refused["error"] == "SECOND_CONFIRMATION_REQUIRED"
        assert (await s.call("get_order_history"))["orders"] == []
        order = await s.call("place_order", confirmation_id=refused["confirmation_id"])
        assert order["status"] == "PLACED"


async def test_over_the_profile_budget_needs_a_second_yes(shopper):
    dish = catalog.dishes["D0001"]
    async with shopper(budget=dish.price) as s:
        assert "order_id" in await place(s, dish)
    async with shopper(budget=dish.price - 1) as s:
        await s.call("add_to_cart", dish_id=dish.id)
        preview = await s.call("preview_order")
        assert preview["needs_second_confirmation"]
        refused = await s.call("place_order", confirmation_id=preview["confirmation_id"])
        assert refused["error"] == "SECOND_CONFIRMATION_REQUIRED"
        assert "budget" in refused["message"]
        assert (await s.call("get_order_history"))["orders"] == []
        order = await s.call("place_order", confirmation_id=refused["confirmation_id"])
        assert order["status"] == "PLACED"


async def test_splitting_a_big_order_still_asks_again(shopper):
    async with shopper() as s:
        dish = find(lambda d: 300 <= d.price <= 400)
        assert "order_id" in await place(s, dish, 4)
        assert (await place(s, dish, 4))["error"] == "SECOND_CONFIRMATION_REQUIRED"


async def test_stated_limits_and_budget_warning(shopper):
    async with shopper(budget=100) as s:
        await s.call("add_to_cart", dish_id="D0001")
        assert (await s.call("preview_order", max_total=100))["error"] == "OVER_STATED_LIMIT"
        assert (await s.call("preview_order", max_eta_minutes=1))["error"] == "TOO_SLOW"
        assert (
            "over the user's usual budget" in (await s.call("preview_order"))["cart"]["warnings"][0]
        )


async def test_one_restaurant_per_cart(shopper):
    async with shopper() as s:
        await s.call("add_to_cart", dish_id="D0001")
        other = find(lambda d: d.restaurant_id != "R001")
        assert (await s.call("add_to_cart", dish_id=other.id))["error"] == "DIFFERENT_RESTAURANT"
        cart = await s.call("add_to_cart", dish_id=other.id, replace_cart=True)
        assert [i["dish_id"] for i in cart["items"]] == [other.id]


async def test_orders_are_private_and_cancel_has_a_deadline(shopper):
    async with shopper() as a, shopper() as b:
        order = await place(a, catalog.dishes["D0001"])
        oid = order["order_id"]
        assert (await b.call("track_order", order_id=oid))["error"] == "NOT_FOUND"
        assert (await b.call("cancel_order", order_id=oid))["error"] == "NOT_FOUND"
        for age, status in (
            (20, "ACCEPTED"),
            (70, "PREPARING"),
            (110, "OUT_FOR_DELIVERY"),
            (900, "DELIVERED"),
        ):
            async with Session.begin() as db:
                await db.execute(
                    update(Order).where(Order.id == oid).values(placed_at=time.time() - age)
                )
            assert (await a.call("track_order"))["status"] == status
        assert (await a.call("cancel_order", order_id=oid))["error"] == "TOO_LATE_TO_CANCEL"
        assert (await a.call("get_order_history"))["usual"][0]["dish_id"] == "D0001"


@pytest.mark.parametrize("quantity", [0, -3, 21])
async def test_bad_quantities(shopper, quantity):
    async with shopper() as s:
        assert "error" in await s.call("add_to_cart", dish_id="D0001", quantity=quantity)
        assert (await s.call("view_cart"))["items"] == []
