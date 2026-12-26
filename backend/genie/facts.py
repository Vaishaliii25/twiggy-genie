"""Checks the prices and delivery times in a reply against the tool results."""

import re
from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass, field

MINUTES_SLACK = 5  # "about 40 min" is fine for 39
MAX_QUANTITY = 20
_SIZE = re.compile(r" \([^)]*\)$")
_AMOUNT = re.compile(r"(?:₹|\brs\.?|\binr)\s*(\d[\d,]*)|(\d[\d,]*)\s*(?:rupees|rupaye|rs\b|रुपये)")
_MINUTES = re.compile(r"(\d+)\s*-?\s*(?:min(?:ute)?s?|मिनट)\b")
_LIST_ITEM = re.compile(r"\s*(?:\d+[.)]|[-•*]\s|\d\ufe0f?\u20e3)")


@dataclass
class Known:
    prices: dict[str, set[int]] = field(default_factory=lambda: defaultdict(set))
    minutes: dict[str, set[int]] = field(default_factory=lambda: defaultdict(set))
    totals: set[int] = field(default_factory=set)
    order_minutes: set[int] = field(default_factory=set)
    # Numbers from the user, such as their limits and budget.
    stated: set[int] = field(default_factory=set)

    def read(self, value) -> None:
        """Collect every price and time in a tool result."""
        if isinstance(value, list):
            for part in value:
                self.read(part)
        if not isinstance(value, dict):
            return
        price = value.get("price") or value.get("unit_price")
        if price and value.get("name"):
            name = _SIZE.sub("", value["name"]).lower()
            self.prices[name].add(price)
            if eta := value.get("eta_minutes"):
                self.minutes[name].add(eta)
        else:
            self.totals |= {value["total"]} if value.get("total") else set()
            self.order_minutes |= {value["eta_minutes"]} if value.get("eta_minutes") else set()
        for part in value.values():
            self.read(part)


def known_facts(results: Iterable[dict], user_texts: Iterable[str]) -> Known:
    known = Known()
    for body in results:
        known.read(body)
    known.stated = {_number(n) for text in user_texts for n in re.findall(r"\d[\d,]*", text)}
    return known


def wrong_fact(reply: str, known: Known) -> str | None:
    """Describe the first price or time that no tool result backs up."""
    # Longest first, so "Mysore Masala Dosa" isn't read as "Masala Dosa".
    names = "|".join(re.escape(n) for n in sorted(known.prices, key=len, reverse=True))
    for line in reply.lower().splitlines():
        dishes = set(re.findall(names, line)) if names else set()
        amounts = {_number(a or b) for a, b in _AMOUNT.findall(line)}
        if not dishes:
            if amounts and _LIST_ITEM.match(line) and not amounts <= known.totals | known.stated:
                return f"No tool result has this: {line.strip()!r}."
            continue
        prices = set().union(*(known.prices[d] for d in dishes))
        allowed = {p * n for p in prices for n in range(1, MAX_QUANTITY + 1)}
        allowed |= known.totals | known.stated
        # "₹28 under your limit"
        allowed |= {abs(a - b) for a in prices | known.totals for b in known.stated}
        named = ", ".join(sorted(dishes))
        if wrong := amounts - allowed:
            return f"₹{min(wrong)} is not a price of {named}. The tools say {_rupees(prices)}."
        times = set().union(*(known.minutes[d] for d in dishes if d in known.minutes))
        times |= known.order_minutes | known.stated
        for said in map(int, _MINUTES.findall(line)):
            if times and min(abs(said - t) for t in times) > MINUTES_SLACK:
                return f"{said} minutes is not a delivery time the tools gave for {named}."
    return None


def _number(text: str) -> int:
    return int(text.replace(",", ""))


def _rupees(prices: set[int]) -> str:
    return " or ".join(f"₹{p}" for p in sorted(prices))
