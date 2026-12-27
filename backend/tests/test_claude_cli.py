import json

import pytest

from evals.claude_cli import ClaudeCLI

SEARCH = {
    "name": "search_restaurants",
    "parameters": {
        "properties": {
            "query": {"type": "string"},
            "max_price": {"anyOf": [{"type": "integer"}, {"type": "null"}]},
            "avoid_allergens": {"anyOf": [{"type": "array"}, {"type": "null"}]},
        }
    },
}
USAGE = {"input_tokens": 1, "output_tokens": 1}


async def read(*events: dict):
    async def lines():
        for event in events:
            yield json.dumps(event)

    return await ClaudeCLI(model="haiku", cli="claude", tools=[SEARCH])._read(lines())


def said(*content: dict) -> dict:
    return {"type": "assistant", "message": {"usage": USAGE, "content": list(content)}}


@pytest.mark.asyncio
async def test_reads_the_json_answer():
    answer = {"text": "Hi", "tool_calls": []}
    result = {"type": "result", "subtype": "success", "structured_output": answer, "usage": USAGE}
    ignored = {"type": "tool_use", "name": "StructuredOutput", "input": answer}
    assert await read({"type": "system"}, said(ignored), {"type": "user"}, result) == (
        answer,
        USAGE,
    )


@pytest.mark.asyncio
async def test_accepts_tools_called_directly_and_restores_types():
    args = {"query": "300", "max_price": "300", "avoid_allergens": '["peanut"]'}
    call = {"type": "tool_use", "name": "search_restaurants", "input": args}
    answer, _ = await read(said(call), {"type": "user"})
    fixed = {"query": "300", "max_price": 300, "avoid_allergens": ["peanut"]}
    assert answer["tool_calls"] == [{"name": "search_restaurants", "args": fixed}]


@pytest.mark.asyncio
async def test_errors_are_not_answers():
    failed = {"type": "result", "subtype": "error", "is_error": True, "result": "Not logged in"}
    with pytest.raises(RuntimeError, match="Not logged in"):
        await read(failed)
