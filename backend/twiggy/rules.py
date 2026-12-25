"""Diet and allergen rules."""

import re
from collections.abc import Iterable
from typing import Literal, Protocol

Diet = Literal["veg", "jain", "eggetarian", "nonveg"]

ALLERGENS = ("dairy", "gluten", "soy", "peanut", "tree_nut", "egg", "shellfish")

_ALIASES: dict[str, tuple[str, ...]] = {
    "milk": ("dairy",), "lactose": ("dairy",), "cheese": ("dairy",), "paneer": ("dairy",),
    "butter": ("dairy",), "ghee": ("dairy",), "curd": ("dairy",), "cream": ("dairy",),
    "doodh": ("dairy",), "wheat": ("gluten",), "maida": ("gluten",), "atta": ("gluten",),
    "celiac": ("gluten",), "coeliac": ("gluten",),
    "soya": ("soy",), "tofu": ("soy",), "groundnut": ("peanut",), "moongfali": ("peanut",),
    "mungfali": ("peanut",), "treenut": ("tree_nut",), "cashew": ("tree_nut",),
    "kaju": ("tree_nut",), "almond": ("tree_nut",), "badam": ("tree_nut",),
    "walnut": ("tree_nut",), "pistachio": ("tree_nut",), "pista": ("tree_nut",),
    "nut": ("peanut", "tree_nut"), "anda": ("egg",), "prawn": ("shellfish",),
    "shrimp": ("shellfish",), "crab": ("shellfish",), "lobster": ("shellfish",),
    "crustacean": ("shellfish",),
}  # fmt: skip


def canonical_allergen(word: str) -> tuple[str, ...]:
    """Map a free-form allergen to dataset names. Unknown words are kept."""
    key = re.sub(r"[\s\-]+", "_", word.strip().lower())
    for candidate in (key, key.replace("_", ""), key.rstrip("s"), key.replace("_", "").rstrip("s")):
        if candidate in ALLERGENS:
            return (candidate,)
        if candidate in _ALIASES:
            return _ALIASES[candidate]
    return (key,) if key else ()


def canonical_allergens(words: Iterable[str] | None) -> list[str]:
    return sorted({name for word in words or () for name in canonical_allergen(word)})


class DishLike(Protocol):
    name: str
    veg_type: str
    jain_friendly: bool
    allergens: list[str]


def allergen_conflicts(dish: DishLike, avoid: Iterable[str]) -> list[str]:
    """Allergens in `avoid` that the dish has. Unknown allergens are matched on the dish name."""
    name = dish.name.lower()
    return [
        a
        for a in avoid
        if a in dish.allergens or (a not in ALLERGENS and a.replace("_", " ").rstrip("s") in name)
    ]


def diet_allows(diet: str, dish: DishLike) -> bool:
    match diet:
        case "nonveg":
            return True
        case "eggetarian":
            return dish.veg_type in ("veg", "egg")
        case "veg":
            return dish.veg_type == "veg"
        case "jain":
            return dish.veg_type == "veg" and dish.jain_friendly
    return False  # unknown diet
