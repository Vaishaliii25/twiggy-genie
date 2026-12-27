"""POST /api/chat: one message in, a stream of server-sent events out."""

import json
import logging

from fastapi import APIRouter
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from twiggy.api import Credentials, CurrentUser
from twiggy.service import profile_view

from .agent import run_turn, saved_chat

router = APIRouter(prefix="/api")
log = logging.getLogger(__name__)


class ChatMessage(BaseModel):
    conversation_id: str = Field(min_length=1, max_length=64)
    message: str = Field(min_length=1, max_length=2000)


@router.post("/chat")
async def chat(user: CurrentUser, credentials: Credentials, body: ChatMessage) -> StreamingResponse:
    async def events():
        try:
            async for event in run_turn(
                credentials.credentials, profile_view(user), body.conversation_id, body.message
            ):
                yield f"data: {json.dumps(event, ensure_ascii=False)}\n\n"
        except Exception:
            log.exception("Chat turn failed")
            message = "Something went wrong on our side. Check your orders before you try again."
            yield f"data: {json.dumps({'type': 'error', 'message': message})}\n\n"

    return StreamingResponse(
        events(), media_type="text/event-stream", headers={"Cache-Control": "no-cache"}
    )


@router.get("/chat/{conversation_id}")
async def history(user: CurrentUser, conversation_id: str) -> dict:
    """The conversation so far, so the app can show it again after a reload."""
    return await saved_chat(user.id, conversation_id)
