"""Checks the prices and delivery times in a reply against the tool results."""

import re
from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass, field

MINUTES_SLACK = 5  # "about 40 min" is fine for 39
MAX_QUANTITY = 20
_SIZE = re.compile(r" \([^)]*\)$")
_BRANCH = re.compile(r" \d+$")  # "Tadka Cafe 73" is often called "Tadka Cafe"
_AMOUNT = re.compile(r"(?:₹|\brs\.?|\binr)\s*(\d[\d,]*)|(\d[\d,]*)\s*(?:rupees|rupaye|rs\b|रुपये)")
_MINUTES = re.compile(r"(\d+)\s*-?\s*(?:min(?:ute)?s?|मिनट)\b")
_LIST_ITEM = re.compile(r"\s*(?:\d+[.)]|[-•*]\s|\d\ufe0f?\u20e3)")


@dataclass
class Known:
    prices: dict[str, set[int]] = field(default_factory=lambda: defaultdict(set))
    minutes: dict[str, set[int]] = field(default_factory=lambda: defaultdict(set))
    # The same for each restaurant, including its orders.
    place_prices: dict[str, set[int]] = field(default_factory=lambda: defaultdict(set))
    place_minutes: dict[str, set[int]] = field(default_factory=lambda: defaultdict(set))
    # Prices and minutes of each dish at each restaurant. The restaurant is "" when unknown.
    offers: dict[tuple[str, str], tuple[set[int], set[int]]] = field(
        default_factory=lambda: defaultdict(lambda: (set(), set()))
    )
    totals: set[int] = field(default_factory=set)
    order_minutes: set[int] = field(default_factory=set)
    # Numbers from the user, such as their limits and budget.
    stated: set[int] = field(default_factory=set)

    def read(self, value, place: str = "") -> None:
        """Collect every price and time in a tool result."""
        if isinstance(value, list):
            for part in value:
                self.read(part, place)
        if not isinstance(value, dict):
            return
        if outlets := value.get("outlets"):
            # A cart with several restaurants: each dish belongs to one of them.
            names = {o["restaurant_id"]: _restaurant(o) for o in outlets}
            for item in value["items"]:
                self.read(item, names[item["restaurant_id"]])
            self.read(outlets)
            self.totals.add(value["total"])
            self.order_minutes.add(value["eta_minutes"])
            return
        place = _restaurant(value) or place
        price = value.get("price") or value.get("unit_price")
        eta, total = value.get("eta_minutes"), value.get("total")
        if price and value.get("name"):
            name = _SIZE.sub("", value["name"]).lower()
            self.prices[name].add(price)
            prices, minutes = self.offers[name, place]
            prices.add(price)
            minutes |= {eta} - {None}
            if eta:
                self.minutes[name].add(eta)
        else:
            self.totals |= {total} if total else set()
            self.order_minutes |= {eta} if eta else set()
        if place:
            self.place_prices[place] |= {price or total} - {None, 0}
            self.place_minutes[place] |= {eta, value.get("travel_minutes")} - {None}
        for part in value.values():
            self.read(part, place)


def _restaurant(value: dict) -> str:
    """The restaurant a tool result is about, or "" if it doesn't say."""
    nested = value.get("restaurant")
    name = value.get("restaurant_name") or (nested.get("name") if isinstance(nested, dict) else "")
    if not name and value.get("restaurant_id") and not value.get("dish_id"):
        name = value.get("name")
    return _BRANCH.sub("", name or "").lower()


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
            if detail := _wrong_about_order(line, amounts, known):
                return detail
            if amounts and _LIST_ITEM.match(line) and not amounts <= known.totals | known.stated:
                return f"No tool result has this: {line.strip()!r}."
            continue
        prices = set().union(*(known.prices[d] for d in dishes))
        times = set().union(*(known.minutes[d] for d in dishes if d in known.minutes))
        said = list(map(int, _MINUTES.findall(line)))
        places = _places(line, known)
        # Only a line that quotes a price or time is an offer. "Tadka Cafe has no dosa" is fine.
        if places and (amounts or said) and not any((d, "") in known.offers for d in dishes):
            offers = {
                d: [known.offers[d, p] for p in places if (d, p) in known.offers] for d in dishes
            }
            if missing := sorted(d for d in dishes if not offers[d]):
                sellers = sorted(p for d, p in known.offers if d == missing[0])
                return (
                    f"No tool result has {missing[0]} from {' or '.join(places)}. "
                    f"It is from {' or '.join(sellers)}."
                )
            prices = set().union(*(o[0] for found in offers.values() for o in found))
            times = set().union(*(o[1] for found in offers.values() for o in found)) or times
        allowed = {p * n for p in prices for n in range(1, MAX_QUANTITY + 1)}
        allowed |= known.totals | known.stated
        # "₹28 under your limit"
        allowed |= {abs(a - b) for a in prices | known.totals for b in known.stated}
        named = ", ".join(sorted(dishes))
        if wrong := amounts - allowed:
            return f"₹{min(wrong)} is not a price of {named}. The tools say {_rupees(prices)}."
        times = times | known.order_minutes | known.stated
        for minutes in said:
            if times and min(abs(minutes - t) for t in times) > MINUTES_SLACK:
                return f"{minutes} minutes is not a delivery time the tools gave for {named}."
    return None


def _wrong_about_order(line: str, amounts: set[int], known: Known) -> str | None:
    """Check a line that names no dish, but names a restaurant or gives an order's total."""
    said = set(map(int, _MINUTES.findall(line)))
    places = _places(line, known)
    if amounts & known.totals:
        times = known.order_minutes
    else:
        times = set().union(*(known.place_minutes[p] for p in places))
    if places:
        prices = set().union(*(known.place_prices[p] for p in places))
        allowed = {p * n for p in prices for n in range(1, MAX_QUANTITY + 1)}
        allowed |= known.totals | known.stated
        allowed |= {abs(a - b) for a in prices | known.totals for b in known.stated}
        if prices and (wrong := amounts - allowed):
            return f"₹{min(wrong)} is not a price from {' or '.join(places)}."
    for minutes in sorted(said - known.stated):
        if times and min(abs(minutes - t) for t in times) > MINUTES_SLACK:
            right = " or ".join(map(str, sorted(times)))
            return f"{minutes} minutes is wrong. The tools say {right}."
    return None


def _places(line: str, known: Known) -> list[str]:
    return [p for p in known.place_minutes if re.search(rf"\b{re.escape(p)}\b", line)]


def _number(text: str) -> int:
    return int(text.replace(",", ""))


def _rupees(prices: set[int]) -> str:
    return " or ".join(f"₹{p}" for p in sorted(prices))
