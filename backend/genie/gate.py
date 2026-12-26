"""The gate between the model and the tools.

Adds the user's stated limits to tool calls, caps calls per message, and only lets place_order
through after the user has said yes to a preview.
"""

import asyncio
import json
import logging
from collections import defaultdict
from typing import Annotated, Any, NotRequired

from langchain.agents.middleware import AgentMiddleware
from langchain.agents.middleware.types import AgentState, ModelRequest, ModelResponse
from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage
from langchain_core.messages.ai import add_usage
from langgraph.types import Command

from .language import detect
from .limits import Limits, is_yes, read_limits
from .replies import Problem, drop_own_answer, find_problem, with_preview_details

log = logging.getLogger(__name__)

CART_CHANGES = {"add_to_cart", "update_cart_item"}
# Refusals the user can override with a yes, and the limit each one lifts.
LIFTABLE = {"OVER_STATED_LIMIT": "max_total", "TOO_SLOW": "max_eta_minutes"}


def _latest(_old: Any, new: Any) -> Any:
    return new


class GenieState(AgentState):
    limits: NotRequired[Annotated[Limits, _latest]]
    language: NotRequired[Annotated[str, _latest]]
    # Confirmation id of the preview waiting for an answer.
    pending: NotRequired[Annotated[str | None, _latest]]
    # Confirmation id the user has said yes to.
    approved: NotRequired[Annotated[str | None, _latest]]
    # True when a new limit has just cancelled a preview.
    preview_cancelled: NotRequired[Annotated[bool, _latest]]
    # Limit the user was just asked to lift.
    asked_to_lift: NotRequired[Annotated[str | None, _latest]]


class Gate(AgentMiddleware):
    state_schema = GenieState

    def __init__(self, facts: str, max_tool_calls: int):
        super().__init__()
        self.facts = facts
        self.max_tool_calls = max_tool_calls
        self._finished: dict[str, asyncio.Event] = defaultdict(asyncio.Event)

    async def abefore_agent(self, state: GenieState, runtime) -> dict[str, Any]:
        text = next(m.text for m in reversed(state["messages"]) if isinstance(m, HumanMessage))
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
            "approved": pending if yes else None,
            "asked_to_lift": None,
        }

    async def awrap_model_call(self, request, handler):
        facts = [self.facts]
        if limits := request.state.get("limits"):
            facts.append(
                f"Limits stated in this conversation, already enforced: {json.dumps(limits)}"
            )
        if request.state.get("approved"):
            facts.append("The user has just said yes to the preview. Place that order now.")
        elif request.state.get("pending"):
            facts.append("A preview is waiting for the user's yes. Nothing has been ordered yet.")
        elif request.state.get("preview_cancelled"):
            facts.append(
                "The user just changed their limits, so the last preview no longer counts. "
                "Fix the cart if needed and call preview_order again."
            )
        facts.append(f"Write your whole reply in {request.state['language']}.")
        system = f"{request.system_message.text}\n\n# Right now\n" + "\n".join(facts)
        response = await handler(request.override(system_message=SystemMessage(system)))
        _tidy(response, request)
        problem = _problem_with(response, request)
        if problem is None:
            return response

        log.info("Reply sent back to the model: %s", problem.hint)
        usage = response.result[-1].usage_metadata
        system += f"\nYour last draft was rejected and not sent. {problem.hint}"
        response = await handler(request.override(system_message=SystemMessage(system)))
        _tidy(response, request)
        answer = response.result[-1]
        answer.usage_metadata = add_usage(usage, answer.usage_metadata)
        if problem := _problem_with(response, request):
            log.warning("Reply replaced: %s", problem.hint)
            answer = AIMessage(problem.fallback, usage_metadata=answer.usage_metadata)
            response.result[-1] = answer
        return response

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
        if name == "read_file":
            return await handler(request)
        if self._calls_before(state["messages"], call["id"]) >= self.max_tool_calls:
            return _refuse(
                call, "TOO_MANY_CALLS", "Stop calling tools and answer with what you have."
            )
        if name == "place_order":
            approved = state.get("approved")
            if not approved:
                return _refuse(
                    call,
                    "NEEDS_USER_YES",
                    "Not placed. The user must see the preview and reply with a clear yes first.",
                )
            args["confirmation_id"] = approved
        else:
            args = _with_limits(name, args, state.get("limits") or {})

        result = await handler(request.override(tool_call={**call, "args": args}))
        if not isinstance(result, ToolMessage):
            return result
        body = tool_body(result)
        # Compact JSON, to save tokens.
        result.content = json.dumps(body, ensure_ascii=False, separators=(",", ":"))
        return Command(update={"messages": [result], **_state_after(name, body, state)})

    @staticmethod
    def _calls_before(messages: list, call_id: str) -> int:
        """Tool calls made since the user last spoke, not counting reads of a skill."""
        count = 0
        start = max(i for i, m in enumerate(messages) if isinstance(m, HumanMessage))
        for message in messages[start:]:
            for call in message.tool_calls if isinstance(message, AIMessage) else ():
                if call["id"] == call_id:
                    return count
                count += call["name"] != "read_file"
        return count


def _tidy(response: ModelResponse, request: ModelRequest) -> None:
    """Fix what can be fixed without asking the model again."""
    answer = response.result[-1]
    if not isinstance(answer, AIMessage):
        return
    text = drop_own_answer(answer.text)
    if text and not answer.tool_calls and request.state.get("pending"):
        previews = [m for m in _successes(request) if m.name == "preview_order"]
        if previews:
            text = with_preview_details(text, tool_body(previews[-1])["cart"])
    if text != answer.text:
        log.info("Reply corrected without a new model call")
        response.result[-1] = answer.model_copy(update={"content": text})


def _problem_with(response: ModelResponse, request: ModelRequest) -> Problem | None:
    answer = response.result[-1]
    if not isinstance(answer, AIMessage) or answer.tool_calls:
        return None
    succeeded = {m.name for m in _successes(request)}
    return find_problem(answer.text, succeeded, bool(request.state.get("pending")))


def _successes(request: ModelRequest) -> list[ToolMessage]:
    """Results of the tools that worked since the user's last message."""
    messages = request.messages
    start = max(i for i, m in enumerate(messages) if isinstance(m, HumanMessage))
    return [
        m
        for m in messages[start:]
        if isinstance(m, ToolMessage) and m.name != "read_file" and not tool_body(m).get("error")
    ]


def _with_limits(name: str, args: dict, limits: Limits) -> dict:
    if name in ("search_restaurants", "get_menu", "add_to_cart", "preview_order"):
        if avoid := limits.get("avoid_allergens"):
            args["avoid_allergens"] = sorted({*(args.get("avoid_allergens") or ()), *avoid})
        if diet := limits.get("diet"):
            args["diet"] = diet
    caps = {}
    if name == "search_restaurants":
        dish_cap = limits.get("max_dish_price") or limits.get("max_total")
        caps = {"max_price": dish_cap, "max_eta_minutes": limits.get("max_eta_minutes")}
    elif name == "preview_order":
        # Ignore limits the model made up.
        args = {k: v for k, v in args.items() if k not in ("max_total", "max_eta_minutes")}
        caps = {k: limits.get(k) for k in ("max_total", "max_eta_minutes")}
    for key, cap in caps.items():
        if cap is not None:
            args[key] = min(cap, args.get(key) or cap)
    return args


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


def tool_body(result: ToolMessage) -> dict:
    """Parse a tool result or error into a dict."""
    if result.status != "error" and isinstance(result.artifact, dict):
        return result.artifact["structured_content"]
    text = result.text
    try:
        return json.loads(text[text.index("{") :])
    except ValueError:
        return {"error": "TOOL_FAILED", "message": text[:500]}


def _refuse(call: dict, code: str, message: str) -> ToolMessage:
    body = json.dumps({"error": code, "message": message})
    return ToolMessage(body, tool_call_id=call["id"], name=call["name"], status="error")
