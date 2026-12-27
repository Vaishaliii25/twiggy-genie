import asyncio

import pytest

from twiggy.catalog import catalog


def bearer(token):
    return {"Authorization": f"Bearer {token}"}


def dishes_where(restaurant_id, test):
    return [d.id for d in catalog.menu[restaurant_id] if test(d)]


def find_restaurant(*tests):
    """An open restaurant in Bengaluru that has a dish for each test."""
    for r in catalog.restaurants.values():
        found = [dishes_where(r.id, t) for t in tests]
        if r.city == "Bengaluru" and r.is_open and all(found):
            return [dishes[0] for dishes in found]
    raise AssertionError("no such restaurant")


def veg(d):
    return d.veg_type == "veg" and "peanut" not in d.allergens and d.price < 600


class Party:
    """A host with one dish in the cart and an open group link."""

    def __init__(self, http, host):
        self.http, self.host = http, host

    async def start(self, dish_id, quantity=1):
        await self.host.call("add_to_cart", dish_id=dish_id, quantity=quantity)
        self.code = (await self.as_host("POST"))["group"]["code"]
        return self

    async def as_host(self, method="GET"):
        answer = await self.http.request(method, "/api/group", headers=bearer(self.host.token))
        return answer.json() if answer.content else None

    async def join(self, name="Ravi", diet="nonveg", allergens=()):
        body = {"name": name, "diet": diet, "allergens": list(allergens)}
        answer = await self.http.post(f"/api/groups/{self.code}/guests", json=body)
        return answer.json().get("token") if answer.status_code == 201 else answer.json()

    async def set(self, token, dish_id, quantity):
        url = f"/api/groups/{self.code}/dishes/{dish_id}"
        answer = await self.http.put(url, json={"quantity": quantity}, headers=bearer(token))
        return answer.json()

    async def view(self):
        return (await self.http.get(f"/api/groups/{self.code}")).json()

    async def shares(self):
        return {
            m["name"]: {d["dish_id"]: d["quantity"] for d in m["dishes"]}
            for m in (await self.view())["members"]
        }


async def test_friends_add_dishes_and_the_host_orders(shopper, http):
    async with shopper() as host:
        first, second = find_restaurant(veg, lambda d: veg(d) and d.name.startswith("P"))
        party = await Party(http, host).start(first)
        ravi, meera = await party.join("Ravi"), await party.join("Meera", "veg")
        await party.set(ravi, second, 2)
        view = await party.set(meera, first, 1)
        assert await party.shares() == {
            "The host": {first: 1},
            "Ravi": {second: 2},
            "Meera": {first: 1},
        }
        cart = await host.call("view_cart")
        assert {i["dish_id"]: i["quantity"] for i in cart["items"]} == {first: 2, second: 2}
        assert view["total"] == cart["total"]
        assert "Friends added 3" in cart["warnings"][-1]

        order = await place(host)
        assert order["status"] == "PLACED"
        done = await party.view()
        assert (done["state"], done["order_status"]) == ("ordered", "PLACED")
        assert (await party.shares())["Ravi"] == {second: 2}
        assert (await party.set(ravi, second, 3))["error"] == "GROUP_CLOSED"
        assert (await host.call("view_cart"))["items"] == []


async def place(host):
    answer = await host.call("preview_order")
    while "order_id" not in answer:
        answer = await host.call("place_order", confirmation_id=answer["confirmation_id"])
    return answer


async def test_a_friends_dish_cancels_the_preview(shopper, http):
    async with shopper() as host:
        first, second = find_restaurant(veg, lambda d: veg(d) and d.name.startswith("P"))
        party = await Party(http, host).start(first)
        ravi = await party.join()
        preview = await host.call("preview_order")
        await party.set(ravi, second, 1)
        refused = await host.call("place_order", confirmation_id=preview["confirmation_id"])
        assert refused["error"] == "CART_CHANGED"


async def test_a_dish_must_suit_the_friend_and_the_host(shopper, http):
    async with shopper(diet="veg", allergens=["peanut"]) as host:
        first, meat, dairy = find_restaurant(
            lambda d: veg(d) and "dairy" not in d.allergens,
            lambda d: d.veg_type == "nonveg",
            lambda d: veg(d) and "dairy" in d.allergens,
        )
        party = await Party(http, host).start(first)
        ravi = await party.join("Ravi", "nonveg", ["milk"])
        assert (await party.set(ravi, meat, 1))["error"] == "NOT_FOR_HOST"
        assert (await party.set(ravi, dairy, 1))["error"] == "ALLERGEN_BLOCKED"
        menu = await http.get(f"/api/groups/{party.code}/menu", headers=bearer(ravi))
        offered = {d["dish_id"] for d in menu.json()["dishes"]}
        assert first in offered and not {meat, dairy} & offered
        assert menu.json()["hidden"] >= 2


async def test_limits_stated_for_the_order_apply_to_friends(shopper, http):
    async with shopper() as host:
        first, dairy = find_restaurant(
            lambda d: veg(d) and "dairy" not in d.allergens,
            lambda d: veg(d) and "dairy" in d.allergens,
        )
        party = Party(http, host)
        await host.call("add_to_cart", dish_id=first, avoid_allergens=["dairy"])
        await party.start(first)
        ravi = await party.join()
        await party.set(ravi, first, 1)
        assert (await party.set(ravi, dairy, 1))["error"] == "NOT_FOR_HOST"


async def test_friends_only_change_their_own_dishes(shopper, http):
    async with shopper() as host:
        first, second = find_restaurant(veg, lambda d: veg(d) and d.name.startswith("P"))
        party = await Party(http, host).start(first, 2)
        ravi, meera = await party.join("Ravi"), await party.join("Meera")
        await party.set(ravi, first, 1)
        await party.set(meera, first, 0)
        await party.set(meera, second, 0)
        assert (await party.shares()) == {"The host": {first: 2}, "Ravi": {first: 1}, "Meera": {}}
        await party.set(ravi, first, 0)
        assert (await party.shares())["The host"] == {first: 2}


async def test_the_host_can_remove_a_friends_dish(shopper, http):
    async with shopper() as host:
        first, second = find_restaurant(veg, lambda d: veg(d) and d.name.startswith("P"))
        party = await Party(http, host).start(first)
        ravi, meera = await party.join("Ravi"), await party.join("Meera")
        await party.set(ravi, second, 2)
        await party.set(meera, second, 2)
        await host.call("update_cart_item", dish_id=second, quantity=3)
        assert (await party.shares()) == {
            "The host": {first: 1}, "Ravi": {second: 2}, "Meera": {second: 1}
        }  # fmt: skip
        assert (await host.call("add_to_cart", dish_id=first, replace_cart=True))[
            "error"
        ] == "FRIENDS_ADDED_DISHES"
        for dish_id in (first, second):
            await host.call("update_cart_item", dish_id=dish_id, quantity=0)
        assert (await party.view())["total"] == 0
        # The link still knows its restaurant.
        assert (await party.set(ravi, second, 1))["total"] > 0


async def test_who_can_do_what(shopper, http):
    async with shopper() as host, shopper() as stranger:
        first, other = find_restaurant(veg)[0], None
        assert (await Party(http, host).as_host("POST"))["error"] == "CART_EMPTY"
        party = await Party(http, host).start(first)
        ravi = await party.join()
        assert (await Party(http, host).as_host("POST"))["group"]["code"] == party.code
        # A friend's token isn't a sign-in, and a sign-in isn't a friend's token.
        assert (await http.get("/api/cart", headers=bearer(ravi))).status_code == 401
        assert (await http.get("/api/orders", headers=bearer(ravi))).status_code == 401
        assert (await party.set(stranger.token, first, 1))["error"] == "NOT_IN_GROUP"
        # Another group's friend can't use this link.
        elsewhere = await Party(http, stranger).start(first)
        assert (await party.set(await elsewhere.join(), first, 1))["error"] == "NOT_IN_GROUP"
        # Nothing private is shared.
        shown = await party.view()
        assert not {"address", "allergens", "diet", "email"} & {*shown, *shown["members"][0]}
        other = next(
            d.id
            for d in catalog.dishes.values()
            if d.restaurant_id != catalog.dishes[first].restaurant_id
        )
        assert (await party.set(ravi, other, 1))["error"] == "WRONG_RESTAURANT"
        assert (await party.set(ravi, first, 20))["error"] == "BAD_QUANTITY"
        assert (await http.get("/api/groups/nope")).status_code == 404

        await party.as_host("DELETE")
        assert (await party.view())["state"] == "closed"
        assert (await party.join())["error"] == "GROUP_CLOSED"
        assert (await party.set(ravi, first, 1))["error"] == "GROUP_CLOSED"
        assert len((await host.call("view_cart"))["items"]) == 1


@pytest.mark.parametrize("name", ["", "   ", "x" * 31])
async def test_names_are_checked(shopper, http, name):
    async with shopper() as host:
        party = await Party(http, host).start(find_restaurant(veg)[0])
        assert "detail" in await party.join(name)


async def test_friends_adding_at_the_same_time(shopper, http):
    async with shopper() as host:
        first = find_restaurant(veg)[0]
        party = await Party(http, host).start(first)
        friends = [await party.join(f"Friend {n}") for n in range(6)]
        await asyncio.gather(*[party.set(f, first, 2) for f in friends])
        assert (await host.call("view_cart"))["items"][0]["quantity"] == 13
