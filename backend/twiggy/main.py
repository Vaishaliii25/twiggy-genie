"""The web server: REST at /api, MCP at /mcp, Genie at /api/chat."""

from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from genie.api import router as chat_router
from genie.memory import open_chats

from .api import router
from .catalog import catalog
from .config import settings
from .db import init_db
from .errors import Refusal
from .mcp_server import mcp

mcp_app = mcp.streamable_http_app()


@asynccontextmanager
async def lifespan(_: FastAPI):
    await init_db()
    await catalog.load()
    async with mcp.session_manager.run(), open_chats():
        yield


app = FastAPI(title="Twiggy", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_methods=["*"],
    allow_headers=["Authorization", "Content-Type"],
)


@app.exception_handler(Refusal)
async def on_refusal(_: Request, refusal: Refusal) -> JSONResponse:
    return JSONResponse(refusal.body(), refusal.status)


@app.get("/health")
async def health() -> dict[str, int | str]:
    return {"status": "ok", "restaurants": len(catalog.restaurants), "dishes": len(catalog.dishes)}


app.include_router(router)

app.include_router(chat_router)
app.mount("/", mcp_app)  # must stay last, it catches every other path
