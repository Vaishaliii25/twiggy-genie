"""Expected errors, returned in the same shape by REST and MCP."""

import json
from typing import Any


class Refusal(Exception):
    def __init__(self, code: str, message: str, status: int = 409, **details: Any):
        super().__init__(message)
        self.code, self.message, self.status, self.details = code, message, status, details

    def body(self) -> dict[str, Any]:
        return {"error": self.code, "message": self.message, **self.details}

    def json(self) -> str:
        return json.dumps(self.body(), ensure_ascii=False)
