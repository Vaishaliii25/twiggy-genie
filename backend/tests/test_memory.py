"""Chats have to outlive the process that started them."""

from langchain_core.messages import HumanMessage, ToolMessage
from langgraph.checkpoint.base import empty_checkpoint

from genie import memory
from genie.compact import DROPPED, drop_old_menus
from twiggy.config import settings


async def test_a_chat_survives_a_restart(server, tmp_path):
    postgres = settings.database_url.startswith("postgres")
    url = settings.database_url if postgres else f"sqlite+aiosqlite:///{tmp_path}/t.db"
    config = {"configurable": {"thread_id": "restart", "checkpoint_ns": ""}}
    chat = empty_checkpoint() | {"channel_values": {"language": "English"}}
    chat["channel_versions"] = {"language": "1"}
    async with memory.connect(url) as chats:
        await chats.setup()
        await chats.aput(config, chat, {}, {"language": "1"})
    async with memory.connect(url) as chats:
        saved = await chats.aget(config)
    assert saved["channel_values"] == {"language": "English"}


def test_only_the_latest_menus_are_kept():
    menus = [
        ToolMessage(f"menu {i}", name="get_menu", tool_call_id=str(i), artifact={"i": i})
        for i in range(5)
    ]
    seen = drop_old_menus([HumanMessage("hi"), *menus])
    assert [m.text for m in seen] == ["hi", DROPPED, DROPPED, "menu 2", "menu 3", "menu 4"]
    assert menus[0].text == "menu 0"  # the saved chat is unchanged
