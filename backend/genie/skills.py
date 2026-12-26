"""Skills are short instructions for one situation. The gate adds them when they apply."""

from functools import lru_cache
from pathlib import Path

FOLDER = Path(__file__).parent / "skills"


@lru_cache
def skill(name: str) -> str:
    return (FOLDER / f"{name}.md").read_text().strip()
