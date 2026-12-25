"""Checks a reply against what the tools really did in this turn."""

import re
from dataclasses import dataclass

from .limits import is_yes

_ASKS_FOR_YES = re.compile(
    r"\b(?:shall|should) i (?:go ahead and )?(?:place|confirm)\b"
    r"|\b(?:want|like) me to (?:place|confirm|order)\b"
    r"|\bconfirm (?:the|this|your) order\b"
    r"|\breply (?:with )?[\"'“‘*]*yes\b"
    r"|\border (?:kar|place kar|confirm kar) (?:doon|dun|du|dein)\b"
    r"|ऑर्डर की पुष्टि|ऑर्डर (?:प्लेस )?कर (?:दूँ|दूं)"
)
_PLACED = re.compile(
    r"(?:\b(?:is|was|been)|'s) (?:now |successfully )?placed\b"
    r"|\bi(?:'ve| have) (?:placed|ordered)\b"
    r"|\border(?:'s| is| has been) confirmed\b"
    r"|\border (?:place )?(?:ho gaya|kar diya)\b"
    r"|ऑर्डर (?:प्लेस )?(?:हो गया|कर दिया)"
)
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
NOT_CANCELLED = Problem(
    "You said an order was cancelled, but cancel_order did not succeed. Say what really happened.",
    "I couldn't confirm that the order was cancelled. Please check your orders.",
)


def drop_own_answer(reply: str) -> str:
    """Cut a yes the model wrote after its own question: "Shall I place the order? Yes, please."."""
    question, mark, answer = reply.rpartition("?")
    return question + mark if mark and is_yes(answer) else reply


def with_preview_details(reply: str, cart: dict) -> str:
    """Put the order on top of a reply that leaves out the total or the delivery time."""
    numbers = {int(n) for n in re.findall(r"\d+", reply.replace(",", ""))}
    if {cart["total"], cart["eta_minutes"]} <= numbers:
        return reply
    items = ", ".join(f"{i['quantity']} x {i['name']}" for i in cart["items"])
    return (
        f"{items} from {cart['restaurant_name']}: ₹{cart['total']}, "
        f"about {cart['eta_minutes']} min.\n\n{reply}"
    )


def _claims(pattern: re.Pattern, sentences: list[str]) -> bool:
    return any(
        (found := pattern.search(s)) and not _NOT_A_CLAIM.search(s[: found.start()])
        for s in sentences
    )


def find_problem(reply: str, succeeded: set[str], preview_waiting: bool) -> Problem | None:
    """`succeeded` is the tools that worked since the user's last message."""
    text = reply.lower().replace("’", "'")
    sentences = re.split(r"(?<=[.!?।])\s+|\n+", text)
    if _claims(_PLACED, sentences) and not succeeded & {"place_order", "cancel_order", *_LOOKUPS}:
        return NOT_PLACED
    if _claims(_CANCELLED, sentences) and not succeeded & {"cancel_order", *_LOOKUPS}:
        return NOT_CANCELLED
    if _ASKS_FOR_YES.search(text) and not preview_waiting and "place_order" not in succeeded:
        return NO_PREVIEW
    return None
