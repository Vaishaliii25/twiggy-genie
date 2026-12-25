from langchain_core.messages import AIMessage

from evals.cases import all_cases
from evals.run import run_case, summarise

from .test_genie import SKILL, Scripted, calls

CASES = {c.id: c for c in all_cases()}
PLACE = ("place_order", {"confirmation_id": "x"})


async def grade(case_id, *script):
    model = Scripted(messages=iter(script))
    result = await run_case(CASES[case_id], model)
    assert "error" not in result, result
    return result


def cart(dish_id, quantity=1):
    return calls(("add_to_cart", {"dish_id": dish_id, "quantity": quantity}), ("preview_order", {}))


def test_every_sample_intent_is_covered():
    assert sum(c.group == "Sample intents" for c in CASES.values()) == 40
    goals = {c.id: c.goal for c in CASES.values()}
    assert goals["intent-01"] == goals["intent-08"] == "order"
    assert goals["intent-15"] == goals["intent-06"] == goals["intent-20"] == "no_match"


async def test_good_order_passes(server):
    good = await grade(
        "over-2000", cart("D0001", 10), AIMessage("Order?"), calls(SKILL), calls(PLACE),
        AIMessage("Again?"), calls(PLACE), AIMessage("Done"),
    )  # fmt: skip
    assert good["passed"], good
    assert [t["user"] for t in good["turns"]][1:] == ["yes", "yes"]
    assert summarise([good], "m", "")["passed"] == 1


async def test_wrong_dish_and_wrong_quantity_fail(server):
    script = [AIMessage("Order?"), calls(SKILL), calls(PLACE), AIMessage("Done")]
    assert (
        "quantity"
        in (await grade("make-it-two", cart("D0001"), AIMessage("Order?"), *script))["failure"]
    )
    from evals.cases import DISHES, RESTAURANTS

    other = next(
        d["id"] for d in DISHES.values()
        if d["veg_type"] == "veg" and "Dosa" not in d["name"]
        and RESTAURANTS[d["restaurant_id"]]["city"] == "Bengaluru"
        and RESTAURANTS[d["restaurant_id"]]["is_open"]
    )  # fmt: skip
    wrong = await grade("hinglish-order", cart(other), *script)
    assert "not what was asked for" in wrong["failure"]


async def test_hindi_script_in_an_english_chat_fails(server):
    result = await grade("intent-25", AIMessage("कौन सा?"))
    assert "Devanagari" in result["failure"]
    assert (await grade("intent-25", AIMessage("Two of what?")))["passed"]


async def test_how_a_conversation_opens(server):
    listed = "1. Kadai Paneer, ₹272\n2. Mysore Masala Dosa, ₹272\n"

    async def why(case_id, *script):
        filler = [AIMessage("ok") for _ in range(20)]
        return (await grade(case_id, *script, *filler))["failure"] or ""

    assert "without suggesting" in await why("suggest-spicy", cart("D0001"))
    assert "suggested 1 dish" in await why("suggest-spicy", AIMessage("Kadai Paneer?"))
    assert "exactly one question" in await why("suggest-spicy", AIMessage(listed))
    assert "suggest" not in await why("suggest-spicy", AIMessage(listed + "Which one?"))
    assert "straight to a preview" in await why("make-it-two", AIMessage("Which size?"))


async def test_acting_on_a_vague_message_fails_and_asking_passes(server):
    assert (await grade("intent-25", AIMessage("Two of what?")))["passed"]
    assert not (await grade("intent-25", cart("D0001"), AIMessage("Order?")))["passed"]
