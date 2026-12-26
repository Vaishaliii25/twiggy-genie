import pytest
from langchain_core.messages import AIMessage

from genie.planner import MealPlan, check_plan
from twiggy.rules import diet_allows

from .test_genie import ORDER, calls, errors, kinds, reply, talk  # noqa: F401


@pytest.fixture
async def menu(shopper):
    async with shopper() as me:
        return await me.call("get_menu", restaurant_id="R085")


def pick(menu, wanted):
    return next(d for d in menu["dishes"] if d["can_order"] and wanted(d))


def is_jain(d):
    return d["veg_type"] == "veg" and d["jain_friendly"]


def plan(menu, *dishes, guests=None):
    guests = guests or [
        {"name": "Jain guests", "people": 2, "diet": "jain", "avoid_allergens": []},
        {"name": "others", "people": 4, "diet": "nonveg", "avoid_allergens": []},
    ]
    dishes = [{"dish_id": d["dish_id"], "quantity": q, "guests": g} for d, q, g in dishes]
    restaurant = menu["restaurant"]["restaurant_id"]
    return {"restaurant_id": restaurant, "guests": guests, "dishes": dishes}


async def check(menu, plan, **limits):
    async def get_menu(_):
        return menu

    return await check_plan(plan and MealPlan.model_validate(plan), limits, get_menu)


async def test_a_good_plan_is_priced(menu):
    jain, other = pick(menu, is_jain), pick(menu, lambda d: not is_jain(d))
    done = await check(menu, plan(menu, (jain, 2, "Jain guests"), (other, 4, "others")))
    assert done["total"] == 2 * jain["price"] + 4 * other["price"]
    assert [d["guests"] for d in done["dishes"]] == ["Jain guests", "others"]


async def test_bad_plans_are_refused(menu):
    jain, other = pick(menu, is_jain), pick(menu, lambda d: not is_jain(d))
    good = plan(menu, (jain, 2, "Jain guests"), (other, 4, "others"))

    async def why(bad, **limits):
        return (await check(menu, bad, **limits))["message"]

    assert "isn't suitable for Jain guests" in await why(plan(menu, (other, 6, "everyone")))
    assert "nothing for Jain guests" in await why(plan(menu, (other, 4, "others")))
    assert "over the limit of ₹100" in await why(good, max_total=100)
    assert "over the limit of 1" in await why(good, max_eta_minutes=1)
    assert "isn't on this restaurant's menu" in await why(
        plan(menu, ({"dish_id": "D9999"}, 1, "others"))
    )
    dish = pick(menu, lambda d: d["allergens"])
    group = [{"name": "Asha", "people": 1, "avoid_allergens": dish["allergens"][:1]}]
    assert "it contains" in await why(plan(menu, (dish, 1, "Asha"), guests=group))
    assert "didn't return a plan" in (await check(menu, None))["message"]


async def test_genie_orders_the_plan(talk, menu):  # noqa: F811
    say = await talk()
    jain, other = pick(menu, is_jain), pick(menu, lambda d: not is_jain(d))
    assert not diet_allows("jain", type("Dish", (), other))
    events = await say(
        "dinner for 3, one is jain",
        calls(("meal_planner", {"request": "3 people, 1 Jain"})),
        # The planner's own calls. It can't see the cart tools.
        calls(("add_to_cart", {"dish_id": jain["dish_id"]})),
        calls(("get_menu", {"restaurant_id": "R085"})),
        calls(("MealPlan", plan(menu, (jain, 1, "Jain guests"), (other, 2, "others")))),
        # Back to Genie.
        calls(
            ("add_to_cart", {"dish_id": jain["dish_id"], "quantity": 1}),
            ("add_to_cart", {"dish_id": other["dish_id"], "quantity": 2}),
            ("preview_order", {}),
        ),
        AIMessage("Shall I place the order?"),
    )
    seen = [s for s in say.model.seen if isinstance(s, set)]
    assert {"search_restaurants", "get_menu"} == seen[1] - {"MealPlan"}
    made = next(
        e["result"] for e in events if e["type"] == "tool_end" and e["name"] == "meal_planner"
    )
    total = jain["price"] + 2 * other["price"]
    assert made["total"] == total and str(total) in reply(events)
    assert [e["data"]["total"] for e in events if e["type"] == "cart"][-1] == total
    assert events[-1]["usage"]["model_calls"] == 6
    assert "order" in kinds(await say("yes"))


async def test_genie_sees_why_a_plan_failed(talk, menu):  # noqa: F811
    say = await talk()
    other = pick(menu, lambda d: not is_jain(d))
    task = ("meal_planner", {"request": "3 people, 1 Jain"})
    bad = calls(("MealPlan", plan(menu, (other, 3, "everyone"))))
    events = await say("dinner for 3", calls(task), bad, calls(task), bad, calls(task))
    assert errors(events) == ["PLAN_INVALID", "PLAN_INVALID", "TOO_MANY_PLANS"]
