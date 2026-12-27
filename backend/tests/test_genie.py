"""Gate tests with a scripted model. See evals/ for runs with a real one."""

import uuid

import httpx
import pytest
from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
from langchain_core.messages import AIMessage
from langchain_core.utils.function_calling import convert_to_openai_tool
from pydantic import Field

from genie import agent
from genie.agent import run_turn, trim_deep_agents
from twiggy.schemas import Profile

trim_deep_agents("scripted")


class Scripted(GenericFakeChatModel):
    seen: list = Field(default_factory=list)
    disable_streaming: bool = True

    def _get_ls_params(self, stop=None, **_):
        return {"ls_provider": "scripted", "ls_model_name": "m", "ls_model_type": "chat"}

    def bind_tools(self, tools, **_):
        self.seen.append({convert_to_openai_tool(t)["function"]["name"] for t in tools})
        return self

    def _generate(self, messages, *args, **kwargs):
        self.seen.append(messages[0].text)
        return super()._generate(messages, *args, **kwargs)


def calls(*tools):
    return AIMessage(
        "",
        tool_calls=[{"name": n, "args": a, "id": uuid.uuid4().hex} for n, a in tools],
    )


ORDER = calls(("add_to_cart", {"dish_id": "D0001"}), ("preview_order", {}))


@pytest.fixture
def talk(http: httpx.AsyncClient):
    async def start(**profile):
        body = {"diet": "nonveg", "allergens": [], "city": "Bengaluru", **profile}
        token = (await http.post("/api/eval/token", json=body)).json()["token"]
        me = Profile(
            **(await http.get("/api/me", headers={"Authorization": f"Bearer {token}"})).json()
        )

        async def say(text, *script):
            model = Scripted(messages=iter([*script, AIMessage("ok")]))
            events = [e async for e in run_turn(token, me, "c1", text, model)]
            say.model = model
            return events

        say.token = token
        return say

    return start


def errors(events):
    return [e["error"] for e in events if e["type"] == "tool_end" and e.get("error")]


def kinds(events):
    return [e["type"] for e in events]


async def test_order_needs_a_preview_and_a_yes_in_a_later_message(talk):
    say = await talk()
    eager = await say(
        "order dosa",
        calls(
            ("add_to_cart", {"dish_id": "D0001"}),
            ("preview_order", {}),
            ("place_order", {"confirmation_id": "x"}),
        ),
    )
    assert "preview" in kinds(eager) and errors(eager) == ["NEEDS_USER_YES"]
    changed = await say("yes but make it two", calls(("place_order", {"confirmation_id": "x"})))
    assert errors(changed) == ["NEEDS_USER_YES"]
    placed = await say("yes")
    assert "order" in kinds(placed)
    again = await say("yes", calls(("place_order", {"confirmation_id": "x"})))
    assert errors(again) == ["NEEDS_USER_YES"]


async def test_changing_the_cart_cancels_the_yes(talk):
    say = await talk()
    await say("dosa", calls(("add_to_cart", {"dish_id": "D0001"}), ("preview_order", {})))
    await say("make it five", calls(("update_cart_item", {"dish_id": "D0001", "quantity": 5})))
    events = await say("yes", calls(("place_order", {"confirmation_id": "x"})))
    assert errors(events) == ["NEEDS_USER_YES"]


async def test_allergy_stated_after_the_preview_blocks_the_order(talk):
    say = await talk()
    found = await say("egg", calls(("search_restaurants", {"query": "egg fried rice"})))
    restaurants = next(e["result"] for e in found if e["type"] == "tool_end")["restaurants"]
    dish = next(d for r in restaurants for d in r["dishes"] if "egg" in d["allergens"])
    order = calls(("place_order", {"confirmation_id": "x"}))
    preview = await say(
        "that one",
        calls(("add_to_cart", {"dish_id": dish["dish_id"]}), ("preview_order", {})),
    )
    assert "preview" in kinds(preview)

    await say("wait, I'm allergic to egg")
    assert errors(await say("yes", order)) == ["NEEDS_USER_YES"]
    assert errors(await say("ok preview it", calls(("preview_order", {})))) == ["ALLERGEN_BLOCKED"]


@pytest.mark.parametrize("change", ["make it jain", "under 200 please", "within 5 minutes"])
async def test_a_new_limit_cancels_the_preview(talk, change):
    say = await talk()
    cart = calls(("add_to_cart", {"dish_id": "D0001"}), ("preview_order", {}))
    await say("dosa", cart)
    await say(change)
    placed = await say("yes", calls(("place_order", {"confirmation_id": "x"})))
    assert errors(placed) == ["NEEDS_USER_YES"]


async def test_a_question_keeps_the_preview(talk):
    say = await talk()
    cart = calls(("add_to_cart", {"dish_id": "D0001"}), ("preview_order", {}))
    await say("dosa", cart)
    await say("is it spicy?")
    assert "order" in kinds(await say("yes"))


async def test_high_value_needs_a_second_yes(talk):
    say = await talk()
    await say(
        "ten please",
        calls(("add_to_cart", {"dish_id": "D0001", "quantity": 10}), ("preview_order", {})),
    )
    place = ("place_order", {"confirmation_id": "x"})
    first = await say("yes", calls(place))
    assert errors(first) == ["SECOND_CONFIRMATION_REQUIRED", "NEEDS_USER_YES"]
    assert "order" in kinds(await say("yes"))


async def test_stated_limits_are_added_even_if_the_model_forgets(talk):
    say = await talk()
    events = await say("no peanuts, under 200", calls(("search_restaurants", {"query": "chaat"})))
    result = next(e["result"] for e in events if e["type"] == "tool_end")
    dishes = [d for r in result["restaurants"] + result["alternatives"] for d in r["dishes"]]
    assert dishes and all("peanut" not in d["allergens"] for d in dishes)
    assert all(d["price"] <= 200 for r in result["restaurants"] for d in r["dishes"])


async def test_a_yes_lifts_the_limit_but_orders_nothing(talk):
    say = await talk()
    over = await say(
        "under 100",
        calls(("add_to_cart", {"dish_id": "D0001"}), ("preview_order", {"max_total": 9999})),
    )
    assert errors(over) == ["OVER_STATED_LIMIT"]
    fine = await say("yes that's fine", calls(("preview_order", {})))
    assert "preview" in kinds(fine) and "order" not in kinds(fine)


def reply(events):
    text = ""
    for e in events:
        if e["type"] == "text":
            text += e["text"]
        elif e["type"] == "text_replace":
            text = text.removesuffix(e["replaces"]) + e["text"]
    return text


async def test_false_claim_is_sent_back_to_the_model(talk):
    say = await talk()
    events = await say("order a dosa", AIMessage("Your order is placed!"), AIMessage("Which dosa?"))
    assert reply(events) == "Which dosa?"


async def test_repeated_false_claim_is_replaced(talk):
    say = await talk()
    claim = "Your order is placed!"
    events = await say("order a dosa", AIMessage(claim), AIMessage(claim))
    assert claim not in reply(events) and "check your orders" in reply(events)


async def test_genie_cannot_answer_its_own_question(talk):
    say = await talk()
    events = await say(
        "one dosa",
        calls(("add_to_cart", {"dish_id": "D0001"})),
        calls(("preview_order", {})),
        AIMessage("Shall I place the order?Yes, please."),
    )
    assert reply(events).endswith("Shall I place the order?")
    assert "order" not in kinds(events)


async def test_missing_total_and_time_are_added_to_the_reply(talk):
    say = await talk()
    await say(
        "one dosa", calls(("add_to_cart", {"dish_id": "D0001"})), calls(("preview_order", {}))
    )
    events = await say(
        "I'm allergic to egg",
        calls(("preview_order", {})),
        AIMessage("It's egg-free. Shall I place the order?"),
    )
    cart = next(e["data"]["cart"] for e in events if e["type"] == "preview")
    line, _, rest = reply(events).partition("\n\n")
    assert cart["items"][0]["name"] in line and cart["restaurant_name"] in line
    assert f"₹{cart['total']}" in line and f"{cart['eta_minutes']} min" in line
    assert rest == "It's egg-free.\n\nShall I place the order?"

    # Later replies only get the question, not the details again.
    assert reply(await say("is it spicy?", AIMessage("A little."))) == (
        "A little.\n\nShall I place the order?"
    )


async def test_asking_for_a_yes_without_a_preview_makes_one(talk):
    say = await talk()
    events = await say(
        "one dosa",
        calls(("add_to_cart", {"dish_id": "D0001"})),
        AIMessage("Shall I place the order?"),
        calls(("preview_order", {})),
        AIMessage("Shall I place the order?"),
    )
    assert "preview" in kinds(events) and reply(events).endswith("Shall I place the order?")


async def test_the_reply_language_follows_the_user(talk):
    say = await talk()

    async def told(text):
        await say(text, AIMessage("ok"))
        prompt = next(s for s in say.model.seen if isinstance(s, str))
        return next(x for x in prompt.splitlines() if x.startswith("Write your whole reply in"))

    assert "English." in await told("some chinese food")
    assert "Hinglish" in await told("kuch teekha chahiye")
    assert "Hinglish" in await told("ok")
    assert "English." in await told("show me something else")


async def test_tool_calls_are_capped(talk):
    say = await talk()
    events = await say("hi", calls(*[("view_cart", {"n": i}) for i in range(10)]))
    assert errors(events).count("TOO_MANY_CALLS") == 2


async def test_only_the_intended_tools_are_visible(talk):
    say = await talk(diet="jain")
    await say("hi")
    basic = {
        "search_restaurants", "get_menu", "add_to_cart", "update_cart_item", "view_cart",
        "preview_order", "meal_planner",
    }  # fmt: skip
    assert next(s for s in say.model.seen if isinstance(s, set)) == basic
    prompt = next(s for s in say.model.seen if isinstance(s, str))
    assert "Diet: jain" in prompt and "no past orders" in prompt and "Edit the cart" not in prompt

    say = await talk()
    await say("dosa", ORDER)
    await say("yes")
    await say("where is it?")
    tools = next(s for s in say.model.seen if isinstance(s, set))
    assert tools - basic == {"track_order", "cancel_order", "get_order_history"}
    assert "Track or cancel" in next(s for s in say.model.seen if isinstance(s, str))


async def test_code_places_the_order_after_a_yes(talk):
    say = await talk()
    await say("dosa", ORDER)
    events = await say("yes", AIMessage("Done, about 35 minutes."))
    assert "order" in kinds(events) and reply(events) == "Done, about 35 minutes."
    # One model call, to write the reply.
    assert events[-1]["usage"]["model_calls"] == 1
    assert "After the user's yes" in next(s for s in say.model.seen if isinstance(s, str))


async def test_a_yes_to_another_question_orders_nothing(talk):
    say = await talk()
    await say("dosa", ORDER)
    await say("hmm", AIMessage("Would you like a drink with that?"))
    assert "order" not in kinds(await say("yes", AIMessage("Shall I place the order?")))
    assert "order" in kinds(await say("yes"))


async def test_wrong_price_is_sent_back_then_replaced(talk):
    say = await talk()
    search = ("search_restaurants", {"query": "masala dosa"})
    wrong = "1. Masala Dosa, ₹7, about 20 min\n\nWhich one?"
    fixed = await say(
        "something south indian", calls(search), AIMessage(wrong), AIMessage("Which one?")
    )
    assert reply(fixed) == "Which one?"
    replaced = reply(await say("show me again", calls(search), AIMessage(wrong), AIMessage(wrong)))
    assert "₹7," not in replaced and "Masala Dosa" in replaced and "Which one" in replaced


async def test_a_backup_model_takes_over(http):
    class Broken(Scripted):
        def _generate(self, *args, **kwargs):
            raise RuntimeError("rate limited")

    body = {"diet": "veg", "allergens": [], "city": "Bengaluru"}
    token = (await http.post("/api/eval/token", json=body)).json()["token"]
    me = Profile(**(await http.get("/api/me", headers={"Authorization": f"Bearer {token}"})).json())
    models = [Broken(messages=iter(())), Scripted(messages=iter([AIMessage("Which dish?")]))]
    events = [e async for e in run_turn(token, me, "c1", "hi", *models)]
    assert reply(events) == "Which dish?"


async def test_a_hinglish_yes_places_the_order(talk):
    say = await talk()
    ask = AIMessage("Rasmalai ₹124.\n\nKya aap is order ko confirm karna chahenge?")
    previewed = await say("ek rasmalai mangwa do", ORDER, ask)
    assert reply(previewed).endswith("Order place kar doon?")
    assert "order" in kinds(await say("yes"))


async def test_an_unknown_tool_name_is_retried(http):
    class Picky(Scripted):
        def _generate(self, messages, *args, **kwargs):
            if not self.seen or "doesn't exist" not in messages[0].text:
                self.seen.append("rejected")
                raise RuntimeError("Tool call validation failed: attempted to call tool 'x'")
            return super()._generate(messages, *args, **kwargs)

    body = {"diet": "veg", "allergens": [], "city": "Bengaluru"}
    token = (await http.post("/api/eval/token", json=body)).json()["token"]
    me = Profile(**(await http.get("/api/me", headers={"Authorization": f"Bearer {token}"})).json())
    model = Picky(messages=iter([AIMessage("Which dish?")]))
    events = [e async for e in run_turn(token, me, "c2", "hi", model)]
    assert reply(events) == "Which dish?"


async def test_a_chat_can_be_reloaded(talk, http):
    say = await talk()
    await say("one dosa", ORDER, AIMessage("Here you go."))
    me = {"Authorization": f"Bearer {say.token}"}
    saved = (await http.get("/api/chat/c1", headers=me)).json()
    assert [m["role"] for m in saved["messages"]] == ["user", "genie"]
    assert saved["messages"][1]["text"].endswith("Shall I place the order?")
    assert saved["preview"]["cart"]["items"][0]["dish_id"] == "D0001"

    await say("yes")
    assert (await http.get("/api/chat/c1", headers=me)).json()["preview"] is None
    other = (await http.post("/api/eval/token", json={"diet": "veg"})).json()["token"]
    empty = await http.get("/api/chat/c1", headers={"Authorization": f"Bearer {other}"})
    assert empty.json() == {"messages": [], "preview": None}


async def test_openrouter_timeout_is_in_milliseconds(monkeypatch):
    monkeypatch.setenv("OPENROUTER_API_KEY", "test")
    model = agent.chat_model.__wrapped__("openrouter:google/gemini-3.8-flash")
    assert model.request_timeout == 60_000 and model.temperature == 0


async def test_claude_gets_no_temperature(monkeypatch):
    monkeypatch.setenv("OPENROUTER_API_KEY", "test")
    model = agent.chat_model.__wrapped__("openrouter:anthropic/claude-haiku-5.5")
    assert model.temperature is None
