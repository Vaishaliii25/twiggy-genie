"""The gate between the model and the tools.

Adds the user's stated limits to tool calls, caps calls per message, places the order itself once
the user has said yes to a preview, and checks every reply before it goes out.
"""

import asyncio
import json
import logging
import uuid
from collections import defaultdict
from collections.abc import Awaitable, Callable
from typing import Annotated, Any, NotRequired

from langchain.agents.middleware import AgentMiddleware
from langchain.agents.middleware.types import AgentState, ModelRequest, ModelResponse
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langchain_core.messages.ai import add_usage
from langgraph.types import Command

from .compact import drop_old_menus
from .facts import known_facts, wrong_fact
from .language import detect
from .limits import Limits, is_yes, read_limits
from .planner import PLANNER
from .replies import (
    Problem,
    drop_own_answer,
    find_problem,
    order_question,
    with_order_question,
    with_preview_details,
    wrong_fact_problem,
    yes_means_order,
)
from .skills import skill
from .tools import (
    ask_model,
    calls_before,
    latest,
    refuse,
    shorten,
    this_turn,
    tool_body,
    with_limits,
)

log = logging.getLogger(__name__)

CART_CHANGES = {"add_to_cart", "update_cart_item"}
# Only useful to someone who has ordered before.
ORDER_TOOLS = {"track_order", "cancel_order", "get_order_history"}
MAX_PLANS = 2
# Refusals the user can override with a yes, and the limit each one lifts.
LIFTABLE = {"OVER_STATED_LIMIT": "max_total", "TOO_SLOW": "max_eta_minutes"}
# Marks messages written by the gate, not the model.
BY_GATE = "gate-"

Planner = Callable[[str, Limits], Awaitable[dict[str, Any]]]


class GenieState(AgentState):
    limits: NotRequired[Annotated[Limits, latest]]
    language: NotRequired[Annotated[str, latest]]
    # Confirmation id of the preview waiting for an answer.
    pending: NotRequired[Annotated[str | None, latest]]
    # Confirmation id the user has said yes to.
    approved: NotRequired[Annotated[str | None, latest]]
    # True when a new limit has just cancelled a preview.
    preview_cancelled: NotRequired[Annotated[bool, latest]]
    # Limit the user was just asked to lift.
    asked_to_lift: NotRequired[Annotated[str | None, latest]]


class Gate(AgentMiddleware):
    state_schema = GenieState

    def __init__(
        self,
        facts: str,
        max_tool_calls: int,
        planner: Planner,
        has_cart: bool = False,
        has_orders: bool = False,
    ):
        super().__init__()
        self.facts = facts
        self.max_tool_calls = max_tool_calls
        self.planner = planner
        self.has_cart = has_cart
        self.has_orders = has_orders
        self._finished: dict[str, asyncio.Event] = defaultdict(asyncio.Event)

    async def abefore_agent(self, state: GenieState, runtime) -> dict[str, Any]:
        messages = state["messages"]
        text = next(m.text for m in reversed(messages) if isinstance(m, HumanMessage))
        asked = next((m.text for m in reversed(messages) if isinstance(m, AIMessage)), "")
        before, pending = state.get("limits") or {}, state.get("pending")
        limits = read_limits(text, before)
        yes = is_yes(text)
        if yes and (lifted := state.get("asked_to_lift")):
            limits.pop(lifted, None)
        # The preview was checked against the old limits, so it no longer counts.
        cancelled = bool(pending) and limits != before
        if cancelled:
            pending = None
        return {
            "limits": limits,
            "language": detect(text, state.get("language")),
            "pending": pending,
            "preview_cancelled": cancelled,
            # A yes to "want a drink with that?" doesn't place the order.
            "approved": pending if yes and yes_means_order(asked) else None,
            "asked_to_lift": None,
        }

    async def awrap_model_call(self, request, handler):
        if approved := request.state.get("approved"):
            return ModelResponse(result=[_place_order(approved)])
        system = self._system(request)
        hidden = {"place_order"} if self.has_orders else {"place_order", *ORDER_TOOLS}
        request = request.override(
            messages=drop_old_menus(request.messages),
            tools=[t for t in request.tools if getattr(t, "name", None) not in hidden],
        )
        response = await ask_model(handler, request, system)
        _tidy(response, request)
        problem = self._problem_with(response, request)
        if problem is None:
            return response

        log.info("Reply sent back to the model: %s", problem.hint)
        usage = response.result[-1].usage_metadata
        system += f"\nYour last draft was rejected and not sent. {problem.hint}"
        response = await ask_model(handler, request, system)
        _tidy(response, request)
        answer = response.result[-1]
        answer.usage_metadata = add_usage(usage, answer.usage_metadata)
        if problem := self._problem_with(response, request):
            log.warning("Reply replaced: %s", problem.hint)
            answer = AIMessage(problem.fallback, usage_metadata=answer.usage_metadata)
            response.result[-1] = answer
            _tidy(response, request)
        return response

    def _system(self, request: ModelRequest) -> str:
        state, facts = request.state, [self.facts]
        if limits := state.get("limits"):
            facts.append(
                f"Limits stated in this conversation, already enforced: {json.dumps(limits)}"
            )
        if state.get("pending"):
            facts.append(
                "A preview is waiting and nothing has been ordered yet. The app asks the user to "
                "confirm and places the order after their yes. You can't place it."
            )
        elif state.get("preview_cancelled"):
            facts.append(
                "The user just changed their limits, so the last preview no longer counts. "
                "Fix the cart if needed and call preview_order again."
            )
        if not self.has_orders:
            facts.append("The user has no past orders, so there is no usual and nothing to track.")
        facts.append(f"Write your whole reply in {state['language']}.")
        parts = [request.system_message.text, "# Right now\n" + "\n".join(facts)]
        return "\n\n".join([*parts, *map(skill, self._skills(request))])

    def _skills(self, request: ModelRequest) -> list[str]:
        results = [m for m in this_turn(request.messages) if isinstance(m, ToolMessage)]
        if any(m.name == "place_order" for m in results):
            return ["confirm-order"]
        names = []
        if self.has_cart or request.state.get("pending"):
            names.append("edit-cart")
        if any((b := tool_body(m)).get("error") or b.get("match_count") == 0 for m in results):
            names.append("handle-no-match")
        if self.has_orders:
            names += ["track-and-cancel", "usual-order"]
        return names

    async def awrap_tool_call(self, request, handler):
        # Run parallel calls in order, so a preview sent along with add_to_cart sees the new cart.
        call_id = request.tool_call["id"]
        batch = next(m for m in reversed(request.state["messages"]) if isinstance(m, AIMessage))
        for earlier in batch.tool_calls:
            if earlier["id"] == call_id:
                break
            await self._finished[earlier["id"]].wait()
        try:
            return await self._call(request, handler)
        finally:
            self._finished[call_id].set()

    async def _call(self, request, handler):
        call, state = request.tool_call, request.state
        name, args = call["name"], dict(call["args"])
        limits = state.get("limits") or {}
        if calls_before(state["messages"], call["id"]) >= self.max_tool_calls:
            return refuse(
                call, "TOO_MANY_CALLS", "Stop calling tools and answer with what you have."
            )
        if name == PLANNER:
            return await self._plan(request, limits)
        if name == "place_order":
            approved = state.get("approved")
            if not approved:
                return refuse(
                    call,
                    "NEEDS_USER_YES",
                    "Not placed. The user must see the preview and reply with a clear yes first.",
                )
            args["confirmation_id"] = approved
        else:
            args = with_limits(name, args, limits)

        result = await handler(request.override(tool_call={**call, "args": args}))
        if not isinstance(result, ToolMessage):
            return result
        body = tool_body(result)
        return Command(update={"messages": [shorten(result)], **_state_after(name, body, state)})

    async def _plan(self, request, limits: Limits) -> ToolMessage:
        call = request.tool_call
        if calls_before(request.state["messages"], call["id"], PLANNER) >= MAX_PLANS:
            return refuse(call, "TOO_MANY_PLANS", "Tell the user what didn't work and ask them.")
        body = await self.planner(call["args"].get("request", ""), limits)
        if body.get("error"):
            return refuse(call, body["error"], body["message"])
        artifact = {"structured_content": body}
        return shorten(ToolMessage("", name=PLANNER, tool_call_id=call["id"], artifact=artifact))

    def _problem_with(self, response: ModelResponse, request: ModelRequest) -> Problem | None:
        answer = response.result[-1]
        if not isinstance(answer, AIMessage) or answer.tool_calls:
            return None
        latest_results = {m.name: tool_body(m) for m in _successes(request)}
        waiting = bool(request.state.get("pending"))
        if problem := find_problem(answer.text, set(latest_results), waiting):
            return problem
        said = [m.text for m in request.messages if isinstance(m, HumanMessage)]
        known = known_facts(
            (tool_body(m) for m in request.messages if isinstance(m, ToolMessage)),
            [*said, self.facts, json.dumps(request.state.get("limits") or {})],
        )
        if detail := wrong_fact(answer.text, known):
            return wrong_fact_problem(detail, latest_results, waiting)
        return None


def _place_order(confirmation_id: str) -> AIMessage:
    call_id = f"{BY_GATE}{uuid.uuid4().hex}"
    args = {"confirmation_id": confirmation_id}
    return AIMessage(
        "", id=call_id, tool_calls=[{"name": "place_order", "args": args, "id": call_id}]
    )


def _tidy(response: ModelResponse, request: ModelRequest) -> None:
    """Fix what can be fixed without asking the model again."""
    answer, pending = response.result[-1], request.state.get("pending")
    if not isinstance(answer, AIMessage):
        return
    text = drop_own_answer(answer.text)
    if text and pending and not answer.tool_calls:
        bodies = [tool_body(m) for m in this_turn(request.messages) if isinstance(m, ToolMessage)]
        # The preview, or the refusal asking for a second yes, if it came in this turn.
        new = next((b for b in bodies if b.get("confirmation_id") == pending), None) or {}
        question = order_question(request.state["language"], new.get("total"))
        text = with_order_question(text, question, new_preview=bool(new))
        if cart := new.get("cart"):
            text = with_preview_details(text, cart)
    if text != answer.text:
        log.info("Reply corrected without a new model call")
        response.result[-1] = answer.model_copy(update={"content": text})


def _successes(request: ModelRequest) -> list[ToolMessage]:
    """Results of the tools that worked in this turn."""
    return [
        m
        for m in this_turn(request.messages)
        if isinstance(m, ToolMessage) and not tool_body(m).get("error")
    ]


def _state_after(name: str, body: dict, state: GenieState) -> dict[str, Any]:
    error = body.get("error")
    if name == "preview_order":
        if error:
            return {"pending": None, "asked_to_lift": LIFTABLE.get(error)}
        return {"pending": body["confirmation_id"], "approved": None}
    if name == "place_order":
        if error:
            # High-value orders come back with a new id that needs a second yes.
            return {"pending": body.get("confirmation_id"), "approved": None}
        # Allergies and diet carry over to the next order, price and time limits don't.
        kept = {
            k: v for k, v in (state.get("limits") or {}).items() if k in ("avoid_allergens", "diet")
        }
        return {"pending": None, "approved": None, "limits": kept}
    if name in CART_CHANGES and not error:
        return {"pending": None, "approved": None}
    return {}
