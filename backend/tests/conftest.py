import os
import tempfile

# Set before anything imports the settings. TEST_DATABASE_URL runs the same tests on Postgres.
_dir = tempfile.mkdtemp()
os.environ["DATABASE_URL"] = (
    os.environ.get("TEST_DATABASE_URL") or f"sqlite+aiosqlite:///{_dir}/t.db"
)

import asyncio
import json
from contextlib import asynccontextmanager

import httpx
import pytest_asyncio
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

from twiggy.main import app, lifespan


@pytest_asyncio.fixture(scope="session", loop_scope="session")
async def server():
    # pytest runs setup and teardown in different tasks, which the MCP session manager doesn't
    # allow, so one task holds the server open.
    ready, stop = asyncio.Event(), asyncio.Event()

    async def hold():
        async with lifespan(app):
            ready.set()
            await stop.wait()

    task = asyncio.create_task(hold())
    waiter = asyncio.create_task(ready.wait())
    await asyncio.wait({task, waiter}, return_when=asyncio.FIRST_COMPLETED)
    if task.done():
        task.result()
    yield app
    stop.set()
    await task


@pytest_asyncio.fixture(loop_scope="session")
async def http(server):
    transport = httpx.ASGITransport(app=server)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        yield client


class Shopper:
    """A test user talking to the MCP server with a real MCP client session."""

    def __init__(self, session: ClientSession, token: str):
        self.session, self.token = session, token

    async def call(self, tool: str, **args):
        result = await self.session.call_tool(tool, args)
        if result.isError:
            text = result.content[0].text
            return json.loads(text[text.index("{") :]) if "{" in text else {"error": text}
        return result.structuredContent


@pytest_asyncio.fixture(loop_scope="session")
async def shopper(server, http):
    @asynccontextmanager
    async def connect(token=None, **profile):
        if token is None:
            body = {"diet": "nonveg", "allergens": [], "city": "Bengaluru", **profile}
            token = (await http.post("/api/eval/token", json=body)).json()["token"]
        client = httpx.AsyncClient(
            transport=httpx.ASGITransport(app=server),
            base_url="http://test",
            headers={"Authorization": f"Bearer {token}"},
        )
        async with client, streamable_http_client("http://test/mcp", http_client=client) as streams:
            async with ClientSession(streams[0], streams[1]) as session:
                await session.initialize()
                yield Shopper(session, token)

    return connect
