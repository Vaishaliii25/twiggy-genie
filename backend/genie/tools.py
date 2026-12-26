"""Helpers for tool calls and results, shared by Genie's gate and the meal planner's."""

import json
from typing import Any

from langchain.agents.middleware.types import ModelRequest, ModelResponse
from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage

from .compact import compact
from .limits import Limits


def latest(_old: Any, new: Any) -> Any:
    """State reducer: the newest value wins."""
    return new


def tool_body(result: ToolMessage) -> dict:
    """Parse a tool result or error into a dict."""
    if result.status != "error" and isinstance(result.artifact, dict):
        return result.artifact["structured_content"]
    text = result.text
    try:
        return json.loads(text[text.index("{") :])
    except ValueError:
        return {"error": "TOOL_FAILED", "message": text[:500]}


def shorten(result: ToolMessage) -> ToolMessage:
    result.content = compact(result.name, tool_body(result))
    return result


def refuse(call: dict, code: str, message: str) -> ToolMessage:
    body = json.dumps({"error": code, "message": message})
    return ToolMessage(body, tool_call_id=call["id"], name=call["name"], status="error")


def this_turn(messages: list) -> list:
    """Messages since the user last spoke, starting with theirs."""
    return messages[max(i for i, m in enumerate(messages) if isinstance(m, HumanMessage)) :]


def calls_before(messages: list, call_id: str, name: str | None = None) -> int:
    """Tool calls made in this turn before this one."""
    count = 0
    for message in this_turn(messages):
        for call in message.tool_calls if isinstance(message, AIMessage) else ():
            if call["id"] == call_id:
                return count
            count += name is None or call["name"] == name
    return count


def with_limits(name: str, args: dict, limits: Limits) -> dict:
    """Add the limits the user stated to a tool call."""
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


async def ask_model(handler, request: ModelRequest, system: str) -> ModelResponse:
    """Call the model. Some providers fail the whole call over a wrong tool name, so retry once."""
    try:
        return await handler(request.override(system_message=SystemMessage(system)))
    except Exception as error:
        if "tool call validation failed" not in str(error).lower():
            raise
        names = ", ".join(t.name for t in request.tools)
    system += (
        f"\nYou just called a tool that doesn't exist, or with wrong arguments. Tools: {names}."
    )
    return await handler(request.override(system_message=SystemMessage(system)))
