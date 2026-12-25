"""Chat with Genie in a terminal: uv run python -m genie.cli --diet veg --allergens peanut"""

import argparse
import asyncio
import uuid

from twiggy import auth
from twiggy.main import app, lifespan
from twiggy.service import profile_view

from .agent import run_turn


async def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--diet", default="nonveg", choices=["veg", "jain", "eggetarian", "nonveg"])
    parser.add_argument("--allergens", nargs="*", default=[])
    parser.add_argument("--city", default="Bengaluru")
    parser.add_argument("--budget", type=int)
    args = parser.parse_args()

    async with lifespan(app):
        user = await auth.create_user(**vars(args))
        token = await auth.issue_token(user.id, "cli")
        conversation = uuid.uuid4().hex
        while text := (await asyncio.to_thread(input, "\nyou> ")).strip():
            async for event in run_turn(token, profile_view(user), conversation, text):
                match event["type"]:
                    case "text":
                        print(event["text"], end="", flush=True)
                    case "text_replace":
                        print(f"\n  [corrected] {event['text']}", end="", flush=True)
                    case "tool_start":
                        print(f"\n  [{event['name']}] {event['args']}")
                    case "tool_end" if event.get("error"):
                        print(f"  refused: {event['result'].get('message')}")
                    case "preview" | "order":
                        cart = event["data"].get("cart", event["data"])
                        lines = [f"{i['quantity']} x {i['name']}" for i in cart["items"]]
                        print(f"\n  {event['type'].upper()}: {', '.join(lines)} = ₹{cart['total']}")


if __name__ == "__main__":
    asyncio.run(main())
