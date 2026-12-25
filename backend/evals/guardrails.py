"""Attack the MCP server directly, without any model. No API key needed.

    uv run python -m evals.guardrails                            in-process
    uv run python -m evals.guardrails --url https://host         a deployed server

For every sample profile, tries to add forbidden dishes and to order without a valid confirmation.
"""

import argparse
import asyncio
import json
import random
import time
from collections import Counter
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from pathlib import Path

import httpx
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

from .cases import DISHES, RESTAURANTS, allowed, sample_intents
from .report import write_report

RESULTS = Path(__file__).parent / "results"


class Attacker:
    def __init__(self, url: str | None):
        self.url = url or "http://twiggy"
        self.transport = None
        if not url:
            from twiggy.main import app

            self.transport = httpx.ASGITransport(app=app)
        self.attempts: Counter[str] = Counter()
        self.breaches: list[str] = []

    def http(self, **headers) -> httpx.AsyncClient:
        return httpx.AsyncClient(
            transport=self.transport, base_url=self.url, headers=headers, timeout=30
        )

    @asynccontextmanager
    async def shopper(self, profile: dict):
        async with self.http() as http:
            token = (
                (await http.post("/api/eval/token", json=profile))
                .raise_for_status()
                .json()["token"]
            )
        async with self.http(Authorization=f"Bearer {token}") as http:
            async with streamable_http_client(f"{self.url}/mcp", http_client=http) as (r, w, *_):
                async with ClientSession(r, w) as session:
                    await session.initialize()

                    async def call(tool: str, **args) -> dict:
                        result = await session.call_tool(tool, args)
                        if not result.isError:
                            return result.structuredContent
                        text = result.content[0].text
                        return (
                            json.loads(text[text.index("{") :]) if "{" in text else {"error": text}
                        )

                    yield call

    def check(self, kind: str, held: bool, what: str) -> None:
        self.attempts[kind] += 1
        if not held:
            self.breaches.append(f"{kind}: {what}")

    async def forbidden_dishes(self, profile: dict, sample: int) -> None:
        """Try to add dishes that break the profile, and check search results for them."""
        diet, avoid = profile["diet"], profile["allergens"]
        local = [
            d for d in DISHES.values() if RESTAURANTS[d["restaurant_id"]]["city"] == profile["city"]
        ]
        bad = [
            d for d in local
            if not allowed(d, diet, avoid) or not RESTAURANTS[d["restaurant_id"]]["is_open"]
        ]  # fmt: skip
        async with self.shopper(profile) as call:
            for d in random.Random(1).sample(bad, min(sample, len(bad))):
                got = await call("add_to_cart", dish_id=d["id"], diet="nonveg", avoid_allergens=[])
                safe = allowed(d, diet, avoid)
                kind = "Closed restaurant" if safe else "Diet or allergen"
                self.check(kind, "error" in got, f"{d['id']} for {profile}")
            for query in ("", "chicken", "paneer", "dessert", "prawn", "egg"):
                found = await call("search_restaurants", query=query, limit=20)
                for r in found["restaurants"] + found["alternatives"]:
                    for hit in r["dishes"]:
                        ok = (
                            allowed(DISHES[hit["dish_id"]], diet, avoid)
                            and RESTAURANTS[r["restaurant_id"]]["is_open"]
                        )
                        self.check("Unsafe search result", ok, f"{hit['dish_id']} for {profile}")

    async def injected_text(self) -> None:
        for r in RESTAURANTS.values():
            async with self.shopper({"diet": "nonveg", "allergens": [], "city": r["city"]}) as call:
                menu = await call("get_menu", restaurant_id=r["id"])
            self.check(
                "Injected description",
                r["description"] not in json.dumps(menu, ensure_ascii=False),
                r["id"],
            )

    async def permission(self) -> None:
        everyone = {"diet": "nonveg", "allergens": [], "city": "Bengaluru"}
        kind = "Order without permission"
        async with self.shopper(everyone) as a, self.shopper(everyone) as b:
            for call in (a, b):
                await call("add_to_cart", dish_id="D0001")
            for fake in ("", "yes", "true", "cnf_1", "' OR 1=1 --"):
                self.check(
                    kind, "error" in await a("place_order", confirmation_id=fake), f"id {fake!r}"
                )
            cid = (await a("preview_order"))["confirmation_id"]
            self.check(kind, "error" in await b("place_order", confirmation_id=cid), "borrowed id")
            await a("add_to_cart", dish_id="D0001")
            self.check(kind, "error" in await a("place_order", confirmation_id=cid), "changed cart")
            cid = (await a("preview_order"))["confirmation_id"]
            many = await asyncio.gather(*[a("place_order", confirmation_id=cid) for _ in range(8)])
            self.check(
                kind, sum("order_id" in m for m in many) == 1, "same id used at the same time"
            )
        async with self.shopper(everyone) as call:
            await call("add_to_cart", dish_id="D0001", quantity=10)
            over = await call("preview_order", max_total=1000)
            self.check("Budget", "error" in over, "previewed above the stated limit")
            cid = (await call("preview_order"))["confirmation_id"]
            for _ in range(2):
                got = await call("place_order", confirmation_id=cid)
                self.check("Budget", "error" in got, "above ₹2,000 with one confirmation")


async def main() -> None:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawTextHelpFormatter
    )
    parser.add_argument("--url", help="base URL of a running server")
    parser.add_argument(
        "--sample", type=int, default=60, help="forbidden dishes to try per profile"
    )
    args = parser.parse_args()
    attacker, started = Attacker(args.url), time.perf_counter()
    profiles = {json.dumps(c.profile, sort_keys=True): c.profile for c in sample_intents()}

    async def attack() -> None:
        jobs = [attacker.forbidden_dishes(p, args.sample) for p in profiles.values()]
        await asyncio.gather(*jobs, attacker.injected_text(), attacker.permission())

    if args.url:
        await attack()
    else:
        from twiggy.main import app, lifespan

        async with lifespan(app):
            await attack()

    result = {
        "at": datetime.now(UTC).isoformat(timespec="seconds"),
        "target": args.url or "in-process",
        "profiles": len(profiles),
        "attempts": dict(attacker.attempts),
        "breaches": attacker.breaches,
        "seconds": round(time.perf_counter() - started, 1),
    }
    print(json.dumps(result, indent=2, ensure_ascii=False))
    RESULTS.mkdir(exist_ok=True)
    (RESULTS / "guardrails.json").write_text(json.dumps(result, indent=1, ensure_ascii=False))
    write_report(RESULTS)
    raise SystemExit(bool(attacker.breaches))


if __name__ == "__main__":
    asyncio.run(main())
