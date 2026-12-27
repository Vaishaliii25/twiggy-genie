from datetime import UTC, datetime
from itertools import product

import pytest

from genie.agent import _facts
from twiggy import auth, service
from twiggy.catalog import CONCEPTS, MEALS, VARIANT, catalog
from twiggy.mealtime import INDIA, meal_at
from twiggy.rules import diet_allows

pytestmark = pytest.mark.asyncio(loop_scope="session")


def at(hour: int, minute: int = 0) -> datetime:
    return datetime(2026, 12, 27, hour, minute, tzinfo=INDIA)


@pytest.mark.parametrize(
    "now, search",
    [
        (at(4, 59), "light"),
        (at(5), "breakfast"),
        (at(10, 59), "breakfast"),
        (at(11), "lunch"),
        (at(16), "snack"),
        (at(19), "dinner"),
        (at(22, 59), "dinner"),
        (at(23), "light"),
        (datetime(2026, 12, 27, 3, 0, tzinfo=UTC), "breakfast"),  # 08:30 in India
    ],
)
async def test_meal_follows_india_time(now, search):
    assert meal_at(now).search == search


async def user_with(http, **profile):
    body = {"diet": "veg", "allergens": [], "city": "Bengaluru", "budget": 500, **profile}
    token = (await http.post("/api/eval/token", json=body)).json()["token"]
    return token, await auth.user_for_token(token)


async def test_suggestions_are_safe_at_every_hour(http):
    people = product(("veg", "jain", "eggetarian", "nonveg"), ([], ["dairy", "peanut"]))
    for diet, allergens in people:
        _, user = await user_with(http, diet=diet, allergens=allergens, budget=450)
        for hour in (3, 8, 13, 17, 21):
            meal = meal_at(at(hour)).search
            found = (await service.suggestions(user.id, at(hour))).dishes
            assert found, (diet, allergens, hour)
            assert len({VARIANT.sub("", d.name) for d in found}) == len(found)
            assert len({d.restaurant_name for d in found}) == len(found)
            for d in found:
                dish = catalog.dish(d.dish_id)
                assert diet_allows(diet, dish) and not {*allergens} & {*dish.allergens}
                assert catalog.restaurant(dish.restaurant_id).is_open and d.price <= 450
                assert VARIANT.sub("", d.name) in (CONCEPTS.get(meal) or MEALS[meal])


async def test_api_needs_a_user(http):
    assert (await http.get("/api/suggestions")).status_code == 401
    token, _ = await user_with(http)
    got = await http.get("/api/suggestions", headers={"Authorization": f"Bearer {token}"})
    assert got.status_code == 200 and len(got.json()["dishes"]) == 3


async def test_dinner_puts_dinner_dishes_first(shopper):
    async with shopper(diet="nonveg") as me:
        found = await me.call("search_restaurants", query="dinner tonight")
    names = [VARIANT.sub("", r["dishes"][0]["name"]) for r in found["restaurants"]]
    assert names and set(names) <= set(MEALS["dinner"])


async def test_genie_is_told_the_meal(http):
    _, user = await user_with(http)
    cart = {"items": [], "warnings": []}
    facts = _facts(service.profile_view(user), cart, at(8, 30))
    assert "Usual food at this time: breakfast (search for 'breakfast')" in facts
