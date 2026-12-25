"""The Genie agent. It reaches Twiggy only through the MCP server."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import datetime
from functools import lru_cache
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import httpx
from deepagents import (
    GeneralPurposeSubagentProfile,
    HarnessProfile,
    create_deep_agent,
    register_harness_profile,
)
from deepagents.backends import FilesystemBackend
from deepagents.middleware.filesystem import FilesystemMiddleware
from deepagents.middleware.skills import SkillsMiddleware
from langchain.chat_models import init_chat_model
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langchain_mcp_adapters.tools import load_mcp_tools
from langgraph.checkpoint.memory import InMemorySaver
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

from twiggy.config import settings
from twiggy.schemas import Profile

from .gate import Gate, tool_body

HERE = Path(__file__).parent
PROMPT = (HERE / "prompt.md").read_text()
# Hidden from the model until it reads the skill that lists them.
SKILL_TOOLS = {"place_order", "track_order", "cancel_order", "get_order_history"}
# TODO: use a persistent checkpointer once this is deployed.
checkpointer = InMemorySaver()


def without_subagents(provider: str) -> None:
    """Turn off the general-purpose subagent that Deep Agents adds by default."""
    register_harness_profile(
        provider,
        HarnessProfile(general_purpose_subagent=GeneralPurposeSubagentProfile(enabled=False)),
    )


@lru_cache
def chat_model(name: str) -> BaseChatModel:
    provider = name.partition(":")[0]
    without_subagents(provider)
    if provider == "ollama":
        # The default context (4096) silently truncates the prompt and tool schemas.
        return init_chat_model(name, temperature=0, num_ctx=16384, reasoning=False)
    # Groq's free tier has a low tokens-per-minute limit.
    retries = 10 if provider == "groq" else 3
    return init_chat_model(name, temperature=0, max_retries=retries, timeout=60)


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
    budget = f"₹{profile.budget}" if profile.budget else "not set"
    return "\n".join(
        [
            f"Time in India: {now:%A %H:%M}",
            f"User: {profile.name or 'name not given'}, in {profile.city}",
            f"Diet: {profile.diet}",
            f"Allergic to: {', '.join(profile.allergens) or 'nothing'}",
            f"Usual budget: {budget}",
            f"Cart at the start of this turn: {in_cart}",
        ]
    )


async def _build(session: ClientSession, profile: Profile, model: BaseChatModel):
    cart = (await session.call_tool("view_cart", {})).structuredContent
    tools = await load_mcp_tools(session)
    files = FilesystemBackend(root_dir=HERE, virtual_mode=True)
    return create_deep_agent(
        model,
        tools=[t for t in tools if t.name not in SKILL_TOOLS],
        system_prompt=PROMPT,
        backend=files,
        checkpointer=checkpointer,
        middleware=[
            Gate(
                _facts(profile, cart, datetime.now(ZoneInfo("Asia/Kolkata"))),
                settings.max_tool_calls,
            ),
            FilesystemMiddleware(backend=files, tools=["read_file"]),
            SkillsMiddleware(
                backend=files,
                sources=["/skills/"],
                tools=[t for t in tools if t.name in SKILL_TOOLS],
            ),
        ],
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
) -> AsyncIterator[dict[str, Any]]:
    """Answer one message.

    Yields events: text, text_replace, tool_start, tool_end, cart, preview, order, done.
    text_replace means the gate rejected text that was already streamed.
    """
    # Include the user id so a conversation id can't be reused by someone else.
    config = {
        "configurable": {"thread_id": f"{profile.user_id}:{conversation_id}"},
        "recursion_limit": 60,
    }
    streamed = ""
    usage = {"input_tokens": 0, "output_tokens": 0, "cached_tokens": 0, "model_calls": 0}
    async with _twiggy(token) as session:
        agent = await _build(session, profile, model or chat_model(settings.genie_model))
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
                    if message.name == "read_file":
                        yield {"type": "tool_end", "id": message.tool_call_id, "name": "read_file"}
                        continue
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


def _new_messages(update: dict[str, Any]) -> list:
    messages = []
    for change in update.values():
        for part in change if isinstance(change, list) else [change]:
            found = part.get("messages") if isinstance(part, dict) else None
            messages += found if isinstance(found, list) else []
    return messages


def _count(usage: dict[str, int], message: AIMessage) -> None:
    usage["model_calls"] += 1
    if seen := message.usage_metadata:
        usage["input_tokens"] += seen["input_tokens"]
        usage["output_tokens"] += seen["output_tokens"]
        usage["cached_tokens"] += (seen.get("input_token_details") or {}).get("cache_read", 0) or 0
