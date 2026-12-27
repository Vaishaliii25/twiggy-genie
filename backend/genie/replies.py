"""Checks a reply against what the tools really did in this turn."""

import re
from dataclasses import dataclass

from .language import ENGLISH, HINDI, HINGLISH
from .limits import is_yes

_ASKS_FOR_YES = re.compile(
    r"\b(?:shall|should) i (?:go ahead and )?(?:place|confirm)\b"
    r"|\b(?:want|like) me to (?:place|confirm|order)\b"
    r"|\bconfirm (?:the|this|your) order\b"
    r"|\breply (?:with )?[\"'“‘*]*yes\b"
    r"|\border (?:kar|place kar|confirm kar) (?:doon|dun|du|dein)\b"
    r"|ऑर्डर की पुष्टि|ऑर्डर (?:प्लेस )?कर (?:दूँ|दूं)"
)
# Questions the model asks in its own words about the waiting preview.
_ABOUT_THE_ORDER = re.compile(
    r"\b(?:order|place|confirm|keep|proceed|go ahead)\b|\bare you sure\b"
    r"|\b(?:sounds?|looks?) (?:good|ok|okay|fine|right)\b|\bis (?:that|this) (?:ok|okay|fine)\b"
    r"|\b(?:chalega|pakka|theek hai|thik hai)\b|ऑर्डर"
)
_ABOUT_SOMETHING_ELSE = re.compile(
    r"\b(?:which|what|kaun\w*|konsa|or|ya|change|replace|empty|clear|cancel|add|swap|remove|instead|"
    r"another|else|also|badal\w*|hata\w*|aur)\b|कौन|या|और"
)
# Only these exact questions make a yes place the order.
_ORDER_QUESTIONS = {
    ENGLISH: "Shall I place the order?",
    HINGLISH: "Order place kar doon?",
    HINDI: "क्या मैं ऑर्डर कर दूँ?",
}
_SECOND_QUESTIONS = {
    ENGLISH: "This order comes to ₹{total}, which is above your limit. Shall I still place it?",
    HINGLISH: "Yeh order ₹{total} ka hai, jo aapki limit se upar hai. Phir bhi place kar doon?",
    HINDI: "यह ऑर्डर ₹{total} का है, जो आपकी सीमा से ऊपर है। फिर भी कर दूँ?",
}
_ORDER_ENDINGS = tuple(
    re.split(r"(?<=[.।]) ", q)[-1]
    for q in (*_ORDER_QUESTIONS.values(), *_SECOND_QUESTIONS.values())
)
_PLACED = re.compile(
    r"(?:\b(?:is|was|been)|'s) (?:now |successfully )?placed\b"
    r"|\bi(?:'ve| have) (?:placed|ordered)\b"
    r"|\border(?:'s| is| has been) confirmed\b"
    r"|\border (?:place )?(?:ho gaya|kar diya)\b"
    r"|ऑर्डर (?:प्लेस )?(?:हो गया|कर दिया)"
)
# While a preview waits, anything that sounds like a finished order is wrong.
_SOUNDS_PLACED = re.compile(
    r"\border\b.*\b(?:confirmed|placed|booked|done|on (?:its|the) way|ho ga(?:ya|yi)|kar di(?:ya|a))\b"
    r"|ऑर्डर.*(?:हो गया|हो गई|कर दिया)"
)
_CART_UPDATE = re.compile(r"\b(?:updated?|changed?|cart|badal\w*)\b|अपडेट|बदल")
_CANCELLED = re.compile(
    r"(?:\b(?:is|was|been)|'s) (?:now |successfully )?cancell?ed\b"
    r"|\bi(?:'ve| have) cancell?ed\b"
    r"|\bcancel (?:ho gaya|kar diya)\b"
    r"|(?:रद्द|कैंसल) (?:हो गया|कर दिया)"
)
# "Nothing has been placed" and "once it's placed" aren't claims.
_NOT_A_CLAIM = re.compile(
    r"\b(?:not|nothing|no|never|once|when|after|if|until|before|nahi|nahin)\b|n't\b|नहीं"
)
_CONDITION = re.compile(r"\b(?:once|when|after|if|until|before|nothing)\b")
_LOOKUPS = {"track_order", "get_order_history"}


@dataclass(frozen=True)
class Problem:
    hint: str  # tells the model what to fix
    fallback: str  # shown if it gets it wrong again


NO_PREVIEW = Problem(
    "You asked the user to confirm an order, but no preview is waiting. Call preview_order first, "
    "or ask what they would like without asking them to confirm.",
    "There's no order to confirm yet. Tell me what you'd like and I'll show you a preview first.",
)
NOT_PLACED = Problem(
    "You said an order was placed, but place_order did not succeed. Say what really happened.",
    "I couldn't confirm that an order was placed. Please check your orders.",
)
NOT_YET = Problem(
    "You said the order was placed or confirmed. It is NOT placed: the preview is still waiting.",
    "Nothing has been ordered yet.",
)
NOT_CANCELLED = Problem(
    "You said an order was cancelled, but cancel_order did not succeed. Say what really happened.",
    "I couldn't confirm that the order was cancelled. Please check your orders.",
)


def drop_own_answer(reply: str) -> str:
    """Cut a yes the model wrote after its own question: "Shall I place the order? Yes, please."."""
    question, mark, answer = reply.rpartition("?")
    return question + mark if mark and is_yes(answer) else reply


def order_question(language: str, second_total: int | None = None) -> str:
    """`second_total` is set when a large order needs a second yes."""
    if second_total is None:
        return _ORDER_QUESTIONS.get(language, _ORDER_QUESTIONS[ENGLISH])
    return _SECOND_QUESTIONS.get(language, _SECOND_QUESTIONS[ENGLISH]).format(total=second_total)


def yes_means_order(reply: str) -> bool:
    return reply.rstrip().endswith(_ORDER_ENDINGS)


def with_order_question(reply: str, question: str, new_preview: bool) -> str:
    """End a reply with our own question, in place of the model's wording of it.

    When the preview isn't new, a question about something else is left as it is.
    """
    if not new_preview and "?" in reply:
        last = _sentences(reply[: reply.rindex("?") + 1].lower())[-1]
        if _ABOUT_SOMETHING_ELSE.search(last) or not _ABOUT_THE_ORDER.search(last):
            return reply
    lines = []
    for line in reply.splitlines():
        kept = [s for s in _sentences(line) if "?" not in s and not _ASKS_FOR_YES.search(s.lower())]
        lines.append(" ".join(kept))
    text = re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()
    return f"{text}\n\n{question}" if text else question


def _sentences(text: str) -> list[str]:
    return [s for s in re.split(r"(?<=[.!?।])\s+|\n+", text) if s.strip()]


def order_line(order: dict) -> str:
    items = ", ".join(f"{i['quantity']} x {i['name']}" for i in order["items"])
    return (
        f"{items} from {order['restaurant_name']}: ₹{order['total']}, "
        f"about {order['eta_minutes']} min."
    )


def with_preview_details(reply: str, cart: dict) -> str:
    """Put the order on top of a reply that leaves out the total or the delivery time."""
    numbers = {int(n) for n in re.findall(r"\d+", reply.replace(",", ""))}
    if {cart["total"], cart["eta_minutes"]} <= numbers:
        return reply
    return f"{order_line(cart)}\n\n{reply}"


def _claims(pattern: re.Pattern, sentences: list[str]) -> bool:
    return any(
        (found := pattern.search(s)) and not _NOT_A_CLAIM.search(s[: found.start()])
        for s in sentences
    )


def wrong_fact_problem(detail: str, latest: dict[str, dict], preview_waiting: bool) -> Problem:
    """`latest` is the newest result of each tool that worked in this turn."""
    if order := latest.get("place_order"):
        fallback = f"Your order is placed. {order_line(order)}"
        for other in order.get("also_placed", []):
            fallback += (
                f"\n\nAlso placed: {other['restaurant_name']}, ₹{other['total']}, "
                f"about {other['eta_minutes']} min."
            )
    elif preview_waiting and (preview := latest.get("preview_order")):
        fallback = f"{order_line(preview['cart'])}\n\nShall I place the order?"
    elif found := latest.get("search_restaurants", {}).get("restaurants"):
        offers = [(r["dishes"][0], r["name"]) for r in found[:3]]
        lines = [
            f"{n}. {dish['name']} from {restaurant}: ₹{dish['price']}, "
            f"about {dish['eta_minutes']} min"
            for n, (dish, restaurant) in enumerate(offers, 1)
        ]
        fallback = "\n".join([*lines, "", "Which one would you like?"])
    else:
        fallback = "Sorry, I got a detail wrong there. Could you ask me that again?"
    return Problem(f"{detail} Use only prices and times from the tool results.", fallback)


def claims_order(reply: str) -> bool:
    sentences = _sentences(reply.lower().replace("’", "'"))
    statements = [s for s in sentences if "?" not in s and not _CART_UPDATE.search(s)]
    if _claims(_PLACED, statements):
        return True
    # "No worries, your order is confirmed" is a claim, so only look for a "not" inside the match.
    return any(
        (found := _SOUNDS_PLACED.search(s))
        and not _NOT_A_CLAIM.search(found[0])
        and not _CONDITION.search(s[: found.start()])
        for s in statements
    )


def find_problem(reply: str, succeeded: set[str], preview_waiting: bool) -> Problem | None:
    """`succeeded` is the tools that worked since the user's last message."""
    text = reply.lower().replace("’", "'")
    sentences = _sentences(text)
    if preview_waiting and "place_order" not in succeeded and claims_order(reply):
        return NOT_YET
    if _claims(_PLACED, sentences) and not succeeded & {"place_order", "cancel_order", *_LOOKUPS}:
        return NOT_PLACED
    if _claims(_CANCELLED, sentences) and not succeeded & {"cancel_order", *_LOOKUPS}:
        return NOT_CANCELLED
    if _ASKS_FOR_YES.search(text) and not preview_waiting and "place_order" not in succeeded:
        return NO_PREVIEW
    return None
