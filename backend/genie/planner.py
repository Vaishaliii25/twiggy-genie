"""The meal planner, a subagent. It can look at menus and propose a plan, but not touch the cart.

Genie decides when to use it. Code checks the plan before Genie sees it.
"""

from collections.abc import Awaitable, Callable
from pathlib import Path
from types import SimpleNamespace
from typing import Annotated, Any, NotRequired

from deepagents import create_deep_agent
from langchain.agents.middleware import AgentMiddleware
from langchain.agents.middleware.types import AgentState
from langchain.agents.structured_output import ToolStrategy
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, ToolMessage
from langchain_core.tools import tool
from pydantic import BaseModel, Field

from twiggy.rules import Diet, allergen_conflicts, canonical_allergens, diet_allows

from .limits import Limits
from .tools import ask_model, calls_before, latest, refuse, shorten, with_limits

PLANNER = "meal_planner"
PROMPT = (Path(__file__).parent / "planner.md").read_text()
EVERYONE = "everyone"


class Guests(BaseModel):
    name: str = Field(description="Short label, such as 'Jain guests'")
    people: int = Field(ge=1)
    diet: Diet = "nonveg"
    avoid_allergens: list[str] = Field(default_factory=list)


class PlannedDish(BaseModel):
    dish_id: str
    quantity: int = Field(ge=1, le=20)
    guests: str = Field(
        description=f"A guest group's name, or '{EVERYONE}' if all of them share it"
    )


class MealPlan(BaseModel):
    """The finished plan. Everything comes from one restaurant."""

    restaurant_id: str = ""
    guests: list[Guests] = Field(default_factory=list)
    # Genie can make 8 tool calls: the plan, up to 5 dishes and the preview fit.
    dishes: list[PlannedDish] = Field(default_factory=list, max_length=5)
    problem: str = Field("", description="Only when no plan works: the reason, in one sentence")


class PlannerState(AgentState):
    limits: NotRequired[Annotated[Limits, latest]]


class PlannerGate(AgentMiddleware):
    """The same limits as Genie's gate, for a subagent that can only read."""

    state_schema = PlannerState

    def __init__(self, facts: str, max_tool_calls: int, count: Callable[[Any], None]):
        super().__init__()
        self.facts = facts
        self.max_tool_calls = max_tool_calls
        self.count = count

    async def awrap_model_call(self, request, handler):
        limits = request.state.get("limits") or {}
        system = f"{request.system_message.text}\n\n# Right now\n{self.facts}\nLimits: {limits}"
        response = await ask_model(handler, request, system)
        self.count(next(m for m in response.result if isinstance(m, AIMessage)))
        return response

    async def awrap_tool_call(self, request, handler):
        call, state = request.tool_call, request.state
        if calls_before(state["messages"], call["id"]) >= self.max_tool_calls:
            return refuse(call, "TOO_MANY_CALLS", "Finish the plan with what you have.")
        args = with_limits(call["name"], dict(call["args"]), state.get("limits") or {})
        result = await handler(request.override(tool_call={**call, "args": args}))
        return shorten(result) if isinstance(result, ToolMessage) else result


@tool(PLANNER)
async def planner_tool(
    request: Annotated[
        str,
        "Number of people, each guest group's diet and allergies, total budget, time limit, wishes",
    ],
) -> str:
    """Plan one order for a group, or for guests with different diets, allergies or tastes.

    Returns dishes from one restaurant that suit every guest, ready for add_to_cart.
    """
    raise NotImplementedError("The gate runs the planner, because it knows the user's limits.")


def build_planner(model: BaseChatModel, tools: list, middleware: list[AgentMiddleware]):
    return create_deep_agent(
        model,
        name=PLANNER,
        system_prompt=PROMPT,
        tools=[t for t in tools if t.name in ("search_restaurants", "get_menu")],
        middleware=middleware,
        response_format=ToolStrategy(MealPlan),
        checkpointer=False,  # only the finished plan is kept
    )


async def check_plan(
    plan: MealPlan | None, limits: Limits, get_menu: Callable[[str], Awaitable[dict]]
) -> dict[str, Any]:
    """Turn the planner's answer into a priced plan, or an error that says what is wrong."""
    if plan is None:
        return _error("PLAN_FAILED", ["the planner didn't return a plan"])
    if plan.problem or not plan.dishes:
        return _error("NO_PLAN", [plan.problem or "the planner found no dishes"])
    menu = await get_menu(plan.restaurant_id)
    if menu.get("error"):
        return _error("PLAN_INVALID", [menu.get("message") or menu["error"]])

    on_menu = {d["dish_id"]: d for d in menu["dishes"]}
    groups = {g.name.lower(): g for g in plan.guests}
    fed, wrong, lines = set(), [], []
    for item in plan.dishes:
        dish = on_menu.get(item.dish_id.upper())
        if dish is None:
            wrong.append(f"{item.dish_id} isn't on this restaurant's menu")
            continue
        if not dish["can_order"]:
            wrong.append(f"{dish['name']} can't be ordered: {dish['blocked_reason']}")
        shared = item.guests.lower() == EVERYONE
        eaters = list(groups.values()) if shared else [groups.get(item.guests.lower())]
        if None in eaters:
            wrong.append(f"{dish['name']} is for {item.guests!r}, which isn't a guest group")
            continue
        for group in eaters:
            if why := _unsuitable(dish, group):
                wrong.append(f"{dish['name']} isn't suitable for {group.name}: {why}")
            fed.add(group.name)
        lines.append(
            {
                "dish_id": dish["dish_id"],
                "name": dish["name"],
                "unit_price": dish["price"],
                "quantity": item.quantity,
                "line_total": dish["price"] * item.quantity,
                "eta_minutes": dish["eta_minutes"],
                "guests": item.guests,
            }
        )
    wrong += [f"nothing for {g.name}" for g in plan.guests if g.name not in fed]
    total = sum(line["line_total"] for line in lines)
    eta = max((line["eta_minutes"] for line in lines), default=0)
    if (cap := limits.get("max_total")) and total > cap:
        wrong.append(f"it costs ₹{total}, over the limit of ₹{cap}")
    if (cap := limits.get("max_eta_minutes")) and eta > cap:
        wrong.append(f"it takes {eta} minutes, over the limit of {cap}")
    if wrong:
        return _error("PLAN_INVALID", wrong)
    return {
        "restaurant_id": menu["restaurant"]["restaurant_id"],
        "restaurant_name": menu["restaurant"]["name"],
        "guests": [g.model_dump() for g in plan.guests],
        "dishes": lines,
        "total": total,
        "eta_minutes": eta,
        "next_step": "Add every dish to the cart, then call preview_order.",
    }


def _unsuitable(dish: dict, group: Guests) -> str | None:
    food = SimpleNamespace(**dish)
    if hits := allergen_conflicts(food, canonical_allergens(group.avoid_allergens)):
        return f"it contains {', '.join(hits)}"
    return None if diet_allows(group.diet, food) else f"it isn't {group.diet}"


def _error(code: str, reasons: list[str]) -> dict[str, Any]:
    return {"error": code, "message": f"No usable plan: {'; '.join(reasons)}."}
