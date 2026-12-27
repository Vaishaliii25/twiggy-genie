"""The Genie agent. It reaches Twiggy only through the MCP server."""

from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from datetime import datetime
from functools import lru_cache, partial
from pathlib import Path
from typing import Any

import httpx
from deepagents import (
    GeneralPurposeSubagentProfile,
    HarnessProfile,
    create_deep_agent,
    register_harness_profile,
)
from deepagents.graph import DeepAgentState
from deepagents.middleware.filesystem import FilesystemMiddleware
from langchain.agents.middleware import AgentMiddleware, ModelFallbackMiddleware
from langchain.chat_models import init_chat_model
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langchain_mcp_adapters.tools import load_mcp_tools
from langgraph.graph import StateGraph
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

from twiggy.config import settings
from twiggy.mealtime import meal_at, now_in_india
from twiggy.schemas import Profile

from . import memory
from .gate import BY_GATE, Gate
from .limits import Limits
from .planner import PlannerGate, build_planner, check_plan, planner_tool
from .tools import tool_body, with_limits

PROMPT = (Path(__file__).parent / "prompt.md").read_text()


def trim_deep_agents(provider: str) -> None:
    """Turn off the parts of Deep Agents that an ordering agent doesn't need."""
    register_harness_profile(
        provider,
        HarnessProfile(
            general_purpose_subagent=GeneralPurposeSubagentProfile(enabled=False),
            excluded_tools=frozenset({"read_file"}),
        ),
    )


@lru_cache
def chat_model(name: str) -> BaseChatModel:
    provider = name.partition(":")[0]
    trim_deep_agents(provider)
    if provider == "ollama":
        # The default context (4096) silently truncates the prompt and tool schemas.
        return init_chat_model(name, temperature=0, num_ctx=16384, reasoning=False)
    if settings.genie_backup_model:
        retries = 1  # switch to the backup instead of making the user wait
    else:
        # Groq's free tier has a low tokens-per-minute limit.
        retries = 10 if provider == "groq" else 3
    timeout = 60_000 if provider == "openrouter" else 60  # OpenRouter's is in milliseconds
    temperature = None if "claude" in name else 0  # newer Claude models reject it
    return init_chat_model(name, temperature=temperature, max_retries=retries, timeout=timeout)


@asynccontextmanager
async def _twiggy(token: str) -> AsyncIterator[ClientSession]:
    """An MCP session as this user, over HTTP. In-process when no MCP_URL is set."""
    transport = None
    if not settings.mcp_url:
        from twiggy.main import app

        transport = httpx.ASGITransport(app=app)
    client = httpx.AsyncClient(
        transport=transport, headers={"Authorization": f"Bearer {token}"}, timeout=30
    )
    url = settings.mcp_url or "http://twiggy/mcp"
    async with client, streamable_http_client(url, http_client=client) as (read, write, *_):
        async with ClientSession(read, write) as session:
            await session.initialize()
            yield session


def _facts(profile: Profile, cart: dict, now: datetime) -> str:
    items = ", ".join(f"{i['quantity']} x {i['name']} ({i['dish_id']})" for i in cart["items"])
    in_cart = f"{items} from {cart['restaurant_name']}, ₹{cart['total']}" if items else "empty"
    meal = meal_at(now)
    budget = f"₹{profile.budget}" if profile.budget else "not set"
    return "\n".join(
        [
            f"Time in India: {now:%A %H:%M}",
            f"Usual food at this time: {meal.name} (search for {meal.search!r})",
            f"User: {profile.name or 'name not given'}, in {profile.city}",
            f"Diet: {profile.diet}",
            f"Allergic to: {', '.join(profile.allergens) or 'nothing'}",
            f"Usual budget: {budget}",
            f"Cart at the start of this turn: {in_cart}",
            *cart["warnings"],
        ]
    )


def _middleware(gate: AgentMiddleware, backup: BaseChatModel | None) -> list[AgentMiddleware]:
    # Deep Agents always adds file tools. read_file is the fewest it allows, and it is excluded.
    middleware = [gate, FilesystemMiddleware(tools=["read_file"])]
    return [*middleware, ModelFallbackMiddleware(backup)] if backup else middleware


async def _build(
    session: ClientSession,
    profile: Profile,
    model: BaseChatModel,
    backup: BaseChatModel | None,
    count: Callable[[AIMessage], None],
):
    async def call(tool: str, **args) -> dict:
        return (await session.call_tool(tool, args)).structuredContent

    cart, history = await call("view_cart"), await call("get_order_history", limit=1)
    tools = await load_mcp_tools(session)
    facts = _facts(profile, cart, now_in_india())
    cap = settings.max_tool_calls
    planner = build_planner(model, tools, _middleware(PlannerGate(facts, cap, count), backup))

    async def plan(request: str, limits: Limits) -> dict:
        async def get_menu(restaurant_id: str) -> dict:
            args = with_limits("get_menu", {"restaurant_id": restaurant_id}, limits)
            return await call("get_menu", **args) or {"error": "NOT_FOUND"}

        done = await planner.ainvoke({"messages": [HumanMessage(request)], "limits": limits})
        return await check_plan(done.get("structured_response"), limits, get_menu)

    gate = Gate(facts, cap, plan, bool(cart["items"]), bool(history["orders"]))
    return create_deep_agent(
        model,
        tools=[*tools, planner_tool],
        system_prompt=PROMPT,
        checkpointer=memory.saver(),
        middleware=_middleware(gate, backup),
    )


# Tool results the UI shows as cards.
CARDS = {
    "add_to_cart": "cart",
    "update_cart_item": "cart",
    "view_cart": "cart",
    "preview_order": "preview",
    "place_order": "order",
    "track_order": "order",
    "cancel_order": "order",
}


async def run_turn(
    token: str,
    profile: Profile,
    conversation_id: str,
    text: str,
    model: BaseChatModel | None = None,
    backup: BaseChatModel | None = None,
) -> AsyncIterator[dict[str, Any]]:
    """Answer one message.

    Yields events: text, text_replace, tool_start, tool_end, cart, preview, order, done.
    text_replace means the gate rejected text that was already streamed.
    """
    config = {
        "configurable": {"thread_id": _thread(profile.user_id, conversation_id)},
        "recursion_limit": 60,
    }
    streamed = ""
    usage = {"input_tokens": 0, "output_tokens": 0, "cached_tokens": 0, "model_calls": 0}
    async with _twiggy(token) as session:
        if model is None:
            model = chat_model(settings.genie_model)
            backup = chat_model(name) if (name := settings.genie_backup_model) else None
        agent = await _build(session, profile, model, backup, partial(_count, usage))
        stream = agent.astream(
            {"messages": [HumanMessage(text)]}, config, stream_mode=["messages", "updates"]
        )
        async for mode, data in stream:
            if mode == "messages":
                chunk = data[0]
                if isinstance(chunk, AIMessage) and chunk.text:
                    streamed += chunk.text
                    yield {"type": "text", "text": chunk.text}
                continue
            for message in _new_messages(data):
                if isinstance(message, AIMessage):
                    _count(usage, message)
                    if streamed != message.text:
                        yield {"type": "text_replace", "replaces": streamed, "text": message.text}
                    streamed = ""
                    for call in message.tool_calls:
                        yield {
                            "type": "tool_start",
                            "id": call["id"],
                            "name": call["name"],
                            "args": call["args"],
                        }
                elif isinstance(message, ToolMessage):
                    body = tool_body(message)
                    yield {
                        "type": "tool_end",
                        "id": message.tool_call_id,
                        "name": message.name,
                        "error": body.get("error"),
                        "result": body,
                    }
                    if message.name in CARDS and not body.get("error"):
                        yield {"type": CARDS[message.name], "data": body}
    yield {"type": "done", "usage": usage}


class SavedChat(DeepAgentState):
    pending: str | None


async def saved_chat(user_id: str, conversation_id: str) -> dict[str, Any]:
    """What was said, and the preview that still waits for a yes."""
    config = {"configurable": {"thread_id": _thread(user_id, conversation_id)}}
    # Messages are stored as changes, so they have to be read through a graph.
    reader = StateGraph(SavedChat).add_node("reader", lambda _: {}).set_entry_point("reader")
    state = (await reader.compile(checkpointer=memory.saver()).aget_state(config)).values
    said, preview = [], None
    for message in state.get("messages", []):
        if isinstance(message, HumanMessage | AIMessage) and message.text:
            role = "user" if isinstance(message, HumanMessage) else "genie"
            said.append({"role": role, "text": message.text})
        elif isinstance(message, ToolMessage) and message.name == "preview_order":
            body = tool_body(message)
            preview = body if body.get("confirmation_id") == state.get("pending") else None
    return {"messages": said, "preview": preview}


def _thread(user_id: str, conversation_id: str) -> str:
    # Includes the user id, so a conversation id can't be reused by someone else.
    return f"{user_id}:{conversation_id}"


def _new_messages(update: dict[str, Any]) -> list:
    messages = []
    for change in update.values():
        for part in change if isinstance(change, list) else [change]:
            found = part.get("messages") if isinstance(part, dict) else None
            messages += found if isinstance(found, list) else []
    return messages


def _count(usage: dict[str, int], message: AIMessage) -> None:
    if (message.id or "").startswith(BY_GATE):
        return  # written by code, no model was called
    usage["model_calls"] += 1
    if seen := message.usage_metadata:
        usage["input_tokens"] += seen["input_tokens"]
        usage["output_tokens"] += seen["output_tokens"]
        usage["cached_tokens"] += (seen.get("input_token_details") or {}).get("cache_read", 0) or 0
