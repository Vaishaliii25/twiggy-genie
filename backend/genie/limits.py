"""Reads hard limits and yes/no out of the user's words, in English and Hinglish.

The gate adds these to tool calls, so they apply even if the model forgets them.
"""

import re
from typing import TypedDict

from twiggy.rules import ALLERGENS, canonical_allergens


class Limits(TypedDict, total=False):
    max_total: int
    max_dish_price: int
    max_eta_minutes: int
    avoid_allergens: list[str]
    diet: str


_NUMBER = r"(?:₹|rs\.?|inr|rupees?)?\s*(\d[\d,]*)(?!\d)"
_TIME = r"\s*(?:-\s*)?(?:min(?:ute)?s?|mins|minat)\b"
_CAP = r"(?:under|below|within|less than|no more than|not more than|up\s?to|max(?:imum)?|at most|budget(?: is| of| hai)?|andar)"
_PER = r"\b(?:each|per|apiece|a piece|a plate|ek ka|har)\b"

_PRICE = [
    re.compile(rf"\b{_CAP}\s*{_NUMBER}(?!{_TIME})(?!\s*(?:hours?|km|people|log)\b)"),
    re.compile(
        rf"{_NUMBER}\s*(?:rs|rupees?|rupaye|₹)?\s*(?:se kam|ke andar|ke under|tak|max|budget|or less)\b"
    ),
]
_ETA = re.compile(
    rf"\b(?:in|within|under|less than|max|by)\s*(\d{{1,3}}){_TIME}|(\d{{1,3}}){_TIME}\s*(?:mein|me|ke andar|se kam|max|or less|tak)\b"
)
_HALF_HOUR = re.compile(r"\b(?:in|within|under)\s+(?:half an hour|half hour)|aadhe ghante")
_HOUR = re.compile(r"\b(?:in|within|under)\s+(?:an|one|1) hour|ek ghante")
_NO_CAP = re.compile(
    r"\b(?:any price|no budget|no limit|price (?:doesn't|does not|doesnt) matter|budget (?:doesn't|does not|doesnt) matter)\b"
)

_FOOD_WORDS = (
    "dairy|milk|lactose|cheese|paneer|butter|ghee|curd|cream|doodh|gluten|wheat|maida|atta|soya|"
    "soy|tofu|peanuts?|groundnuts?|moongfali|mungfali|tree[ _-]?nuts?|cashews?|kaju|almonds?|badam|"
    "walnuts?|pistachios?|pista|nuts?|eggs?|anda|shellfish|prawns?|shrimps?|crabs?|lobster"
)
_LIST = rf"((?:{_FOOD_WORDS})(?:(?:\s*,\s*|\s+)(?:(?:and|or|aur|ya)\s+)?(?:no\s+)?(?:{_FOOD_WORDS}))*)\b"
_AVOID = [
    re.compile(rf"\b(?:no|without|avoid|bina|skip the)\s+(?:any\s+)?{_LIST}"),
    re.compile(
        rf"\b(?:(?:can't|cannot|can not) (?:eat|have|take)|(?:don't|do not) eat)\s+(?:any\s+)?{_LIST}"
    ),
    re.compile(
        rf"\b(?:{_LIST})[\s-]*(?:free|allergy|allergic|allergies|nahi|nahin|mat|se allergy)\b"
    ),
]
_ALLERGIC_TO = re.compile(r"(?<!not )\ballerg(?:ic|y) (?:to|hai)\s+([a-z ,_-]+)")
_STOP = re.compile(
    r"\b(?:so|but|please|under|below|within|for|in|that|which|i|we|my|get|order|want)\b.*"
)

# "two of us are Jain" is about some of the guests, so it isn't a limit on the whole order.
_COUNT = r"\b(?:\d+|one|two|three|four|five|six|some|few|ek|do|teen|chaar)"
_DIET = r"(?:pure |strictly )?(?:jain|veg|vegetarian|eggetarian)"
_SOME_GUESTS = re.compile(
    rf"{_COUNT}\s+(?:of (?:us|them)\s+|people\s+|guests\s+|friends\s+|log\s+)?"
    rf"(?:are|is|hain|hai)\s+{_DIET}\b|{_COUNT}\s+{_DIET}\s+(?:people|guests|friends|log)\b"
)
_NONVEG = re.compile(r"\bnon[\s-]?veg(?:etarian)?\b")
_DIETS = (
    ("jain", re.compile(r"\bjain\b")),
    ("eggetarian", re.compile(r"\beggetarian\b")),
    ("veg", re.compile(r"\bvegetarian\b|\b(?:pure|only|strictly|i am|i'm|im|we are|we're)\s+veg\b|\bveg only\b")),
)  # fmt: skip


def read_limits(text: str, current: Limits | None = None) -> Limits:
    """Add what this message states to the limits already stated in the conversation."""
    limits: Limits = {**(current or {})}
    text = text.lower().replace("’", "'")

    if _NO_CAP.search(text):
        limits.pop("max_total", None)
        limits.pop("max_dish_price", None)
    for pattern in _PRICE:
        if found := pattern.search(text):
            amount = int(found[1].replace(",", ""))
            near = text[max(0, found.start() - 12) : found.end() + 14]
            key, other = "max_total", "max_dish_price"
            if re.search(_PER, near):
                key, other = other, key
            limits[key] = amount
            limits.pop(other, None)
            break

    if found := _ETA.search(text):
        limits["max_eta_minutes"] = int(found[1] or found[2])
    elif _HALF_HOUR.search(text):
        limits["max_eta_minutes"] = 30
    elif _HOUR.search(text):
        limits["max_eta_minutes"] = 60

    avoid = set(limits.get("avoid_allergens", ()))
    for pattern in _AVOID:
        for found in pattern.finditer(text):
            if text[: found.start()].endswith("not "):
                continue
            words = re.split(r"\s*,\s*|\s+(?:and|or|aur|ya|no)\s+|\s+(?!nut)", found[1])
            avoid |= {a for a in canonical_allergens(words) if a in ALLERGENS}
    if found := _ALLERGIC_TO.search(text):
        words = re.split(r",|\band\b|\bor\b", _STOP.sub("", found[1]))
        # Keep unknown allergens. The server matches them on the dish name.
        avoid |= {a for a in canonical_allergens(w for w in words if w.strip()) if len(a) < 30}
    if avoid:
        limits["avoid_allergens"] = sorted(avoid)

    text = _SOME_GUESTS.sub(" ", text)
    if _NONVEG.search(text):
        limits.pop("diet", None)  # back to the profile's diet, which the server still enforces
    else:
        for diet, pattern in _DIETS:
            if pattern.search(text):
                limits["diet"] = diet
                break
    return limits


_YES = set(
    "yes yeah yep yup yess ya ok okay okey sure confirm confirmed proceed done correct "
    "perfect great haan haa han ha ji theek thik hai sahi bilkul pakka".split()
)
_YES_PHRASES = re.compile(
    r"\b(?:go ahead|go for it|do it|place (?:it|the order|my order|order)|order (?:it|kar do|kardo)|"
    r"book it|looks good|sounds good|that's fine|thats fine|it's fine|kar do|kardo|kar dijiye|"
    r"mangwa do|mangwado|laga do|i confirm|i approve|approved)\b"
)
_POLITE = set(
    "please pls plz thanks thank you and it the order bhai yaar now this that genie to".split()
)


_HINDI_YES = set("हाँ हां हा जी ठीक सही बिल्कुल ओके यस पक्का".split())
_HINDI_POLITE = set("है कर दो करो दीजिए दीजिये ऑर्डर भाई प्लीज़ प्लीज कृपया धन्यवाद".split())


def is_yes(text: str) -> bool:
    """True for a plain yes. "yes but make it two" doesn't count."""
    text = text.lower().replace("’", "'")
    if "?" in text:
        return False
    # \w leaves out Hindi vowel signs, so split on spaces and punctuation instead.
    hindi = set(re.split(r"[\s,.!।]+", text)) - {""}
    if hindi & _HINDI_YES and hindi <= _HINDI_YES | _HINDI_POLITE:
        return True
    rest, phrases = _YES_PHRASES.subn(" ", text)
    words = re.findall(r"[^\W_]+(?:'\w+)?", rest)
    said_yes = phrases > 0 or any(w in _YES for w in words) or text.strip() in ("👍", "✅")
    return said_yes and all(w in _YES or w in _POLITE for w in words)
