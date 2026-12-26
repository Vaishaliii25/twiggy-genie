"""Shortens tool results before the model reads them. The full result stays on the message."""

import json

from langchain_core.messages import AnyMessage, ToolMessage

MENUS = {"search_restaurants", "get_menu"}
KEEP_MENUS = 3
DROPPED = "Old result, removed to save space. Search again if you need it."


def _dish(d: dict) -> str:
    line = (
        f"{d['dish_id']} {d['name']} | ₹{d['price']} | {d['eta_minutes']} min | {d['veg_type']}"
        f"{', jain' if d['jain_friendly'] else ''} | spice {d['spice_level']} | rated {d['rating']}"
        f" | contains {', '.join(d['allergens']) or 'no listed allergens'}"
    )
    return line if d.get("can_order", True) else f"{line} | CAN'T ORDER: {d['blocked_reason']}"


def _restaurant(r: dict, dishes: list[dict]) -> list[str]:
    closed = "" if r["is_open"] else ", CLOSED"
    head = f"{r['restaurant_id']} {r['name']} ({r['cuisine']}, rated {r['rating']}{closed})"
    return [head, *(f"  {_dish(d)}" for d in dishes)]


def compact(name: str, body: dict) -> str:
    if name not in MENUS or body.get("error"):
        return json.dumps(body, ensure_ascii=False, separators=(",", ":"))
    if name == "get_menu":
        return "\n".join(_restaurant(body["restaurant"], body["dishes"]))
    lines = [f"{body['match_count']} dishes match. The best ones:"]
    if reason := body["no_match_reason"]:
        lines = [f"NO MATCH: {reason}"]
    for r in body["restaurants"]:
        lines += _restaurant(r, r["dishes"])
    if body["alternatives"]:
        lines.append("ALTERNATIVES, not what was asked for:")
        for r in body["alternatives"]:
            lines += _restaurant(r, r["dishes"])
    return "\n".join(lines + body["notes"])


def drop_old_menus(messages: list[AnyMessage]) -> list[AnyMessage]:
    """Hide all but the latest menus and searches from the model."""
    menus = [i for i, m in enumerate(messages) if isinstance(m, ToolMessage) and m.name in MENUS]
    old = set(menus[:-KEEP_MENUS])
    return [
        m.model_copy(update={"content": DROPPED}) if i in old else m for i, m in enumerate(messages)
    ]
