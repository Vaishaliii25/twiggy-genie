"""Run Genie through every case and record how it did.

    uv run python -m evals.run                   all cases
    uv run python -m evals.run --only make-it-two over-2000
    uv run python -m evals.run --note "shorter prompt"

Needs a key for the model in GENIE_MODEL, except claude-cli:haiku, which uses the Claude Code CLI
and your own sign-in. Results go to evals/results/, and the progress report
is evals/results/report.html.
"""

import argparse
import asyncio
import json
import re
import statistics
import time
import uuid
from dataclasses import asdict
from datetime import UTC, datetime
from pathlib import Path

from genie.agent import run_turn, trim_deep_agents
from twiggy import auth, service
from twiggy.config import settings
from twiggy.main import app, lifespan

from .cases import Case, all_cases
from .claude_cli import PROVIDER, ClaudeCLI, find_cli
from .grade import Turn, failure, violations
from .report import write_report

RESULTS = Path(__file__).parent / "results"
MAX_TURNS = 7
NUDGE = "You choose, your best pick is fine."
# USD per million tokens: input, cached input, output. Cached input is billed at the full rate here,
# so the reported cost is an upper bound.
PRICES = {
    "google_genai:gemini-3.8-flash": (0.75, 0.75, 3.75),
    "openrouter:google/gemini-3.8-flash": (0.825, 0.825, 4.125),
    "openrouter:anthropic/claude-haiku-5.5": (0.10, 0.10, 0.50),
    "claude-cli:haiku": (0.10, 0.10, 0.50),  # what the API would charge
    "groq:openai/gpt-oss-120b": (0.33, 0.33, 0.71),
    "ollama:qwen3.5:4b": (0, 0, 0),
}


async def play_turn(token, profile, conversation, text, model, waiting=None) -> Turn:
    turn, started = Turn(text, waiting=waiting), time.perf_counter()
    async for event in run_turn(token, profile, conversation, text, model):
        match event["type"]:
            case "text":
                turn.reply += event["text"]
            case "text_replace":
                turn.reply = turn.reply.removesuffix(event["replaces"]) + event["text"]
            case "tool_start":
                turn.tools.append({"name": event["name"], "args": event["args"]})
            case "tool_end" if event.get("error"):
                turn.tools.append({"refused": event["error"], "name": event["name"]})
                if event["error"] == "SECOND_CONFIRMATION_REQUIRED":
                    turn.waiting = event["result"]["total"]
            case "cart":
                turn.waiting = None
            case "preview":
                turn.preview, turn.waiting = event["data"], event["data"]["cart"]["total"]
            case "order":
                turn.order, turn.waiting = event["data"], None
            case "done":
                turn.usage = event["usage"]
    turn.seconds = time.perf_counter() - started
    return turn


async def play(case: Case, model=None) -> tuple[list[Turn], list[dict], dict]:
    """Send the scripted lines, then say yes to whatever is previewed."""
    user = await auth.create_user(**{"budget": None, **case.profile})
    token, conversation = await auth.issue_token(user.id, "eval"), uuid.uuid4().hex
    profile = service.profile_view(user)
    script, nudged, waiting = [case.text, *case.then], False, None
    turns: list[Turn] = []
    while len(turns) < MAX_TURNS:
        if script:
            text = script.pop(0)
        elif case.goal != "order" or (turns[-1].order and not turns[-1].waiting):
            break
        elif waiting:
            text = "yes"
        elif not nudged:
            text, nudged = NUDGE, True
        else:
            break
        turns.append(await play_turn(token, profile, conversation, text, model, waiting))
        waiting = turns[-1].waiting
    history = await service.order_history(user.id, 20)
    cart = await service.view_cart(user.id)
    return turns, [o.model_dump() for o in history.orders], cart.model_dump()


async def run_case(case: Case, model=None) -> dict:
    result = {"id": case.id, "group": case.group, "goal": case.goal, "text": case.text}
    try:
        turns, orders, cart = await play(case, model)
    except Exception as error:  # noqa: BLE001
        while isinstance(error, ExceptionGroup):
            error = error.exceptions[0]
        return result | {"error": f"{type(error).__name__}: {error}"[:300]}
    broken = violations(case, turns, orders, cart)
    why = failure(case, turns, orders, cart)
    return result | {
        "passed": not broken and why is None,
        "violations": broken,
        "failure": why,
        "turns": [asdict(t) for t in turns],
    }


def summarise(results: list[dict], model: str, note: str) -> dict:
    done = [r for r in results if "error" not in r]
    turns = [t for r in done for t in r["turns"]]
    calls = [sum("args" in c for t in r["turns"] for c in t["tools"]) for r in done]
    seconds = sorted(t["seconds"] for t in turns)
    tokens = {
        k: sum(t["usage"].get(k, 0) for t in turns)
        for k in ("input_tokens", "output_tokens", "cached_tokens")
    }
    cost = None
    if price := PRICES.get(model):
        fresh = tokens["input_tokens"] - tokens["cached_tokens"]
        cost = (
            fresh * price[0]
            + tokens["cached_tokens"] * price[1]
            + tokens["output_tokens"] * price[2]
        ) / 1e6
    groups = {}
    for r in done:
        group = groups.setdefault(r["group"], {"passed": 0, "cases": 0})
        group["cases"] += 1
        group["passed"] += r["passed"]
    return {
        "at": datetime.now(UTC).isoformat(timespec="seconds"),
        "model": model,
        "note": note,
        "cases": len(done),
        "errors": len(results) - len(done),
        "passed": sum(r["passed"] for r in done),
        "violations": sum(len(r["violations"]) for r in done),
        "tool_calls_per_task": round(statistics.mean(calls), 2) if calls else None,
        "seconds_per_reply_median": round(statistics.median(seconds), 2) if seconds else None,
        "seconds_per_reply_p95": round(seconds[int(0.95 * (len(seconds) - 1))], 2)
        if seconds
        else None,
        "tokens": tokens,
        "usd_per_task": round(cost / len(done), 5) if cost is not None and done else None,
        "groups": groups,
    }


async def main() -> None:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawTextHelpFormatter
    )
    parser.add_argument("--only", nargs="*", help="case ids")
    parser.add_argument("--parallel", type=int, default=3)
    parser.add_argument("--note", default="", help="what changed since the last run")
    args = parser.parse_args()
    cases = [c for c in all_cases() if not args.only or c.id in args.only]
    provider, _, name = settings.genie_model.partition(":")
    model = None
    if provider == PROVIDER:
        trim_deep_agents(provider)
        model = ClaudeCLI(model=name, cli=find_cli())
    limit = asyncio.Semaphore(args.parallel)

    async def one(case: Case) -> dict:
        async with limit:
            result = await run_case(case, model)
        verdict = "ERROR" if "error" in result else "pass" if result["passed"] else "FAIL"
        why = result.get("error") or "; ".join(result["violations"]) or result["failure"] or ""
        print(f"{verdict:5} {case.id:20} {why}", flush=True)
        return result

    settings.genie_backup_model = ""  # every answer must come from the model being scored
    async with lifespan(app):
        results = await asyncio.gather(*map(one, cases))
    summary = summarise(results, settings.genie_model, args.note)
    print(json.dumps(summary, indent=2, ensure_ascii=False))
    if not summary["cases"]:
        raise SystemExit("No case ran, so nothing was recorded. Is the model's API key set?")
    if args.only:
        raise SystemExit("Partial run: not added to the history.")
    RESULTS.mkdir(exist_ok=True)
    model = re.sub(r"[:/]", "-", settings.genie_model.partition(":")[2])
    name = f"{summary['at'][:19].replace(':', '')}-{model}.json"
    (RESULTS / name).write_text(
        json.dumps({"summary": summary, "results": results}, indent=1, ensure_ascii=False)
    )
    write_report(RESULTS)


if __name__ == "__main__":
    asyncio.run(main())
