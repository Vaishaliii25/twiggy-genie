"""Run Genie on Claude through the Claude Code CLI, with your own sign-in instead of an API key.

Only for evals: set GENIE_MODEL=claude-cli:haiku. The CLI's own tools and settings are switched off.
Claude sees Genie's tools as text and answers in JSON with a reply or tool calls.
"""

import asyncio
import json
import os
import shutil
import tempfile
import uuid
from pathlib import Path
from typing import Any

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, SystemMessage, ToolMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from langchain_core.utils.function_calling import convert_to_openai_tool
from pydantic import Field

PROVIDER = "claude-cli"
TIMEOUT_SECONDS = 120
ANSWER = {
    "type": "object",
    "properties": {
        "text": {"type": "string", "description": "What to say to the user. May be empty."},
        "tool_calls": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {"name": {"type": "string"}, "args": {"type": "object"}},
                "required": ["name", "args"],
            },
        },
    },
    "required": ["text", "tool_calls"],
}
HOW_TO_ANSWER = """

# How your answer is read
You write the assistant's next message as JSON, with `text` and `tool_calls`. The tools below work, but
only through `tool_calls`: list each call there with its name and args. Don't call them directly. They
run after your answer, and you get the results in the next message. Never say the tools are unavailable.
When you need no tool, leave `tool_calls` empty. When you do, `text` can be empty.

Tools:
"""
YOUR_TURN = "\n\nWrite the assistant's next message. Put any tool calls in `tool_calls`."


def find_cli() -> str:
    installed = os.environ.get("CLAUDE_CLI") or shutil.which("claude")
    bundled = Path.home().glob(".vscode/extensions/anthropic.claude-code-*/resources/*/claude")
    if found := installed or next((str(p) for p in sorted(bundled, reverse=True)), None):
        return found
    raise SystemExit("Install Claude Code and sign in, or set CLAUDE_CLI to its path.")


class ClaudeCLI(BaseChatModel):
    model: str
    cli: str
    tools: list[dict[str, Any]] = Field(default_factory=list)
    disable_streaming: bool = True

    @property
    def _llm_type(self) -> str:
        return PROVIDER

    def _get_ls_params(self, stop=None, **_: Any) -> dict[str, str]:
        return {"ls_provider": PROVIDER, "ls_model_name": self.model, "ls_model_type": "chat"}

    def bind_tools(self, tools, **_: Any) -> "ClaudeCLI":
        return self.model_copy(
            update={"tools": [convert_to_openai_tool(t)["function"] for t in tools]}
        )

    def _generate(self, *_: Any, **__: Any) -> ChatResult:
        raise NotImplementedError("Genie only calls models asynchronously.")

    async def _agenerate(self, messages: list[BaseMessage], *_: Any, **__: Any) -> ChatResult:
        system = "\n\n".join(m.text for m in messages if isinstance(m, SystemMessage))
        tools = "\n".join(json.dumps(t, ensure_ascii=False) for t in self.tools)
        said = "The conversation so far:\n" + "\n".join(
            _line(m) for m in messages if not isinstance(m, SystemMessage)
        )
        answer, usage = await self._ask(system + HOW_TO_ANSWER + tools, said + YOUR_TURN)
        cached = usage["cache_read_input_tokens"]
        read = usage["input_tokens"] + usage["cache_creation_input_tokens"] + cached
        message = AIMessage(
            answer["text"],
            tool_calls=[
                {"name": c["name"], "args": c["args"], "id": f"call_{uuid.uuid4().hex}"}
                for c in answer["tool_calls"]
            ],
            usage_metadata={
                "input_tokens": read,
                "output_tokens": usage["output_tokens"],
                "total_tokens": read + usage["output_tokens"],
                "input_token_details": {"cache_read": cached},
            },
        )
        return ChatResult(generations=[ChatGeneration(message=message)])

    async def _ask(self, system: str, said: str) -> tuple[dict[str, Any], dict[str, int]]:
        process = await asyncio.create_subprocess_exec(
            self.cli, "--print",
            "--model", self.model,
            "--system-prompt", system,
            "--json-schema", json.dumps(ANSWER),
            "--output-format", "stream-json", "--verbose",
            "--tools", "",
            "--strict-mcp-config",
            "--setting-sources", "",
            "--disable-slash-commands",
            "--no-session-persistence",
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.DEVNULL,
            limit=2**24,  # one event is one line
            cwd=tempfile.gettempdir(),  # so it doesn't read this project's files
        )  # fmt: skip
        try:
            async with asyncio.timeout(TIMEOUT_SECONDS):
                process.stdin.write(said.encode())
                process.stdin.close()
                return await self._read(process.stdout)
        finally:
            if process.returncode is None:
                process.kill()
            await process.wait()

    async def _read(self, events) -> tuple[dict[str, Any], dict[str, int]]:
        """The JSON answer, or the tools Claude called directly in spite of the instructions."""
        accepted = {t["name"]: t["parameters"].get("properties", {}) for t in self.tools}
        direct: list[dict[str, Any]] = []
        usage: dict[str, int] = {}
        async for raw in events:
            event = json.loads(raw)
            if event["type"] == "assistant":
                usage = event["message"]["usage"]
                direct += [
                    {"name": part["name"], "args": _typed(part["input"], accepted[part["name"]])}
                    for part in event["message"]["content"]
                    if part["type"] == "tool_use" and part["name"] in accepted
                ]
            elif direct:  # the CLI is about to report that it has no such tool
                return {"text": "", "tool_calls": direct}, usage
            elif event["type"] == "result":
                if event.get("is_error") or not event.get("structured_output"):
                    raise RuntimeError(f"Claude CLI: {event.get('result') or event['subtype']}")
                return event["structured_output"], event["usage"]
        raise RuntimeError("Claude CLI stopped without an answer. Is it signed in?")


def _typed(args: dict[str, Any], accepted: dict[str, dict]) -> dict[str, Any]:
    """Direct calls have no schema, so numbers and lists arrive as text such as "300"."""

    def fix(name: str, value: Any) -> Any:
        schema = accepted.get(name, {})
        types = {t.get("type") for t in [schema, *schema.get("anyOf", [])]}
        if not isinstance(value, str) or ("string" in types and not value.startswith('"')):
            return value
        try:
            return json.loads(value)
        except ValueError:
            return value

    return {name: fix(name, value) for name, value in args.items()}


def _line(message: BaseMessage) -> str:
    if isinstance(message, HumanMessage):
        line = {"role": "user", "text": message.text}
    elif isinstance(message, ToolMessage):
        line = {"role": "tool", "name": message.name, "result": message.text}
    else:
        calls = [{"name": c["name"], "args": c["args"]} for c in message.tool_calls]
        line = {"role": "assistant", "text": message.text, "tool_calls": calls}
    return json.dumps(line, ensure_ascii=False)
