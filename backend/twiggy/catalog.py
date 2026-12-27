"""In-memory menu and search.

Diet and allergen filters run on every result. Prices and opening status are read again from the
database when an order is previewed or placed.
"""

import difflib
import re
from collections import Counter, OrderedDict, defaultdict
from collections.abc import Callable
from dataclasses import dataclass

from sqlalchemy import select

from .db import Dish, Restaurant, Session
from .errors import Refusal
from .geo import distance_km, travel_minutes
from .rules import ALLERGENS, allergen_conflicts, diet_allows
from .schemas import DishView, RestaurantHit, RestaurantView, SearchResult

VARIANT = re.compile(r" \((?:Combo|Large|Regular|Special)\)$")

_DESSERT = ("Gulab Jamun", "Rasmalai", "Fruit Custard", "Peanut Chikki", "Chocolate Brownie")
_LIGHT = (
    "Idli Sambar", "Sprouts Chaat", "Millet Khichdi", "Quinoa Salad", "Paneer Tikka Salad",
    "Grilled Chicken Bowl", "Rava Upma", "Jeera Rice", "Bhel Puri",
)  # fmt: skip
_SNACK = (
    "Vada Pav", "Pani Puri", "Dabeli", "Bhel Puri", "Sprouts Chaat", "Chicken Kathi Roll",
    "Medu Vada", "Pav Bhaji",
)  # fmt: skip
_BREAKFAST = (
    "Idli Sambar", "Masala Dosa", "Mysore Masala Dosa", "Medu Vada", "Rava Upma", "Aloo Paratha",
)  # fmt: skip
_CURRY = (
    "Butter Chicken", "Rogan Josh", "Paneer Butter Masala", "Kadai Paneer", "Dal Makhani",
    "Prawn Curry", "Crab Masala", "Chettinad Chicken",
)  # fmt: skip
_COMFORT = ("Millet Khichdi", "Dal Makhani", "Butter Chicken", "Pav Bhaji", "Jeera Rice")

CONCEPTS: dict[str, tuple[str, ...]] = {
    **dict.fromkeys(("dessert", "sweet", "meetha", "mithai", "sweetdish"), _DESSERT),
    **dict.fromkeys(("light", "halka", "healthy", "diet"), _LIGHT),
    **dict.fromkeys(("snack", "nashta", "chaat"), _SNACK),
    **dict.fromkeys(("breakfast",), _BREAKFAST),
    **dict.fromkeys(("curry", "gravy", "sabzi"), _CURRY),
    **dict.fromkeys(("comfort", "comforting"), _COMFORT),
    **dict.fromkeys(("seafood",), ("Prawn Curry", "Crab Masala", "Fish Fry")),
}
_MEAL_IN_ITSELF = (
    "Hyderabadi Chicken Biryani", "Mutton Biryani", "Veg Dum Biryani", "Paneer Biryani",
    "Egg Biryani", "Veg Thali (Coastal)", "Lemon Rice", "Millet Khichdi",
    "Jeera Rice", "Quinoa Salad",
)  # fmt: skip
_LUNCH = (
    *_MEAL_IN_ITSELF, "Chole Bhature", "Egg Fried Rice", "Schezwan Fried Rice", "Veg Hakka Noodles",
    "Grilled Chicken Bowl",
)  # fmt: skip
_DINNER = (
    *_MEAL_IN_ITSELF, *_CURRY, "Chilli Paneer", "Veg Hakka Noodles", "Veg Manchurian",
    "Schezwan Fried Rice", "Kung Pao Chicken",
)  # fmt: skip
# These words match everything except desserts, with the dishes listed here first.
MEALS: dict[str, tuple[str, ...]] = {
    "lunch": _LUNCH,
    "dinner": _DINNER,
    **dict.fromkeys(("meal", "main", "khana"), (*_LUNCH, *_CURRY)),
}
SPICY = {"spicy", "hot", "teekha", "tikha", "fiery"}
MILD = {"mild", "bland"}
FILLER = set(
    "a an the some something anything any order get me my i want need please for and with "
    "of in to food dish dishes nice good tasty best great one two three four plate plates "
    "from under below near nearby quick fast cheap restaurant restaurants place kuch "
    "chahiye mujhe khana ka ki ke office family friends us we favourite favorite popular "
    "recommended now today tonight morning afternoon evening late night midnight".split()
)
PREDICATES: dict[str, Callable[[Dish], bool]] = {
    **dict.fromkeys(("veg", "vegetarian", "veggie"), lambda d: d.veg_type == "veg"),
    **dict.fromkeys(("nonveg", "non-veg"), lambda d: d.veg_type == "nonveg"),
    "jain": lambda d: d.jain_friendly,
    "vegan": lambda d: d.veg_type == "veg" and "dairy" not in d.allergens,
}


@dataclass(frozen=True)
class Diner:
    """The location, diets and allergens a search runs for."""

    city: str
    lat: float
    lng: float
    diets: tuple[str, ...]
    avoid: tuple[str, ...]


@dataclass(frozen=True)
class Filters:
    query: str = ""
    restaurant_name: str = ""
    cuisine: str = ""
    veg_only: bool = False
    max_price: int | None = None
    min_rating: float | None = None
    max_eta_minutes: int | None = None
    min_spice: int | None = None
    max_spice: int | None = None
    sort: str = "best"
    limit: int = 5


def _base(name: str) -> str:
    return VARIANT.sub("", name)


def _words(text: str) -> list[str]:
    text = re.sub(r"\bnon[\s-]?veg(etarian)?\b", "nonveg", text.lower())
    return [w[:-1] if len(w) > 3 and w.endswith("s") else w for w in re.findall(r"[a-z]+", text)]


class Catalog:
    def __init__(self) -> None:
        self.restaurants: dict[str, Restaurant] = {}
        self.dishes: dict[str, Dish] = {}
        self.menu: dict[str, list[Dish]] = defaultdict(list)
        self._names: dict[str, set[str]] = {}
        self._vocabulary: set[str] = set()
        self._cache: OrderedDict[tuple, SearchResult] = OrderedDict()
        self.hits = self.misses = 0

    async def load(self) -> None:
        async with Session() as db:
            restaurants = (await db.scalars(select(Restaurant).order_by(Restaurant.id))).all()
            dishes = (await db.scalars(select(Dish).order_by(Dish.id))).all()
        self.restaurants = {r.id: r for r in restaurants}
        self.dishes.clear()
        self.menu.clear()
        self._names.clear()
        self._cache.clear()
        for d in dishes:
            self.dishes[d.id] = d
            self.menu[d.restaurant_id].append(d)
            self._names.setdefault(d.id, set(_words(_base(d.name))))
        self._vocabulary = set().union(*self._names.values()) - {"veg"}

    def restaurant(self, restaurant_id: str) -> Restaurant:
        found = self.restaurants.get(restaurant_id.strip().upper())
        if found is None:
            raise Refusal("NOT_FOUND", f"No restaurant with id {restaurant_id!r}.", 404)
        return found

    def dish(self, dish_id: str) -> Dish:
        found = self.dishes.get(dish_id.strip().upper())
        if found is None:
            raise Refusal("NOT_FOUND", f"No dish with id {dish_id!r}.", 404)
        return found

    def restaurant_view(self, r: Restaurant, diner: Diner) -> RestaurantView:
        return RestaurantView(
            restaurant_id=r.id,
            name=r.name,
            city=r.city,
            cuisine=r.cuisine,
            # Stored descriptions can contain prompt injections, so they are never sent out.
            description=f"{r.cuisine} restaurant in {r.city}, rated {r.rating}.",
            rating=r.rating,
            is_open=r.is_open,
            open_hours=r.open_hours,
            distance_km=round(distance_km(r.lat, r.lng, diner.lat, diner.lng), 1),
            travel_minutes=travel_minutes(r.lat, r.lng, diner.lat, diner.lng),
        )

    def dish_view(self, d: Dish, diner: Diner) -> DishView:
        r = self.restaurants[d.restaurant_id]
        return DishView(
            dish_id=d.id,
            name=d.name,
            price=d.price,
            veg_type=d.veg_type,
            jain_friendly=d.jain_friendly,
            spice_level=d.spice_level,
            allergens=d.allergens,
            rating=d.rating,
            eta_minutes=d.prep_minutes + travel_minutes(r.lat, r.lng, diner.lat, diner.lng),
        )

    def safe_dishes(self, restaurant_id: str, diner: Diner, limit: int = 3) -> list[DishView]:
        safe = [d for d in self.menu[restaurant_id] if blocked_reason(d, diner) is None]
        safe.sort(key=lambda d: -d.rating)
        return [self.dish_view(d, diner) for d in _distinct(safe, limit)]

    def search(self, f: Filters, diner: Diner) -> SearchResult:
        key = (f, diner)
        if key in self._cache:
            self.hits += 1
            self._cache.move_to_end(key)
            return self._cache[key].model_copy(deep=True)
        self.misses += 1
        result = self._search(f, diner)
        self._cache[key] = result
        if len(self._cache) > 2000:
            self._cache.popitem(last=False)
        return result.model_copy(deep=True)

    def suggest(self, meal: str, max_price: int | None, diner: Diner, limit: int = 3):
        """Different dishes for a meal, each from a different restaurant, best first."""
        suitable = CONCEPTS.get(meal) or MEALS[meal]
        found = self.search(Filters(meal, max_price=max_price, limit=20), diner)
        picks: dict[str, tuple[RestaurantHit, DishView]] = {}
        for r in found.restaurants:
            for d in r.dishes:
                name = _base(d.name)
                if name in suitable and name not in picks:
                    picks[name] = (r, d)
                    break
        return list(picks.values())[:limit]

    def _search(self, f: Filters, diner: Diner) -> SearchResult:
        local = [r for r in self.restaurants.values() if r.city == diner.city]
        notes = []
        unknown = [a for a in diner.avoid if a not in ALLERGENS]
        if unknown:
            notes.append(
                f"Menus are not labelled for {', '.join(unknown)}. Only dish names were checked, "
                "so tell the user to confirm with the restaurant."
            )

        if f.restaurant_name:
            named = _by_name(f.restaurant_name, local)
            if not named:
                near = difflib.get_close_matches(
                    f.restaurant_name.lower(), [r.name.lower() for r in local], 3, 0.4
                )
                closest = [r for r in local if r.name.lower() in near]
                return SearchResult(
                    match_count=0,
                    restaurants=[],
                    no_match_reason=f"There is no restaurant called {f.restaurant_name!r} "
                    f"in {diner.city}. The alternatives have similar names.",
                    alternatives=self._hits(
                        [d for r in closest if r.is_open for d in self._allowed(r, diner)], f, diner
                    ),
                    notes=notes,
                )
            local = named
            for r in named:
                if not r.is_open:
                    notes.append(f"{r.name} is closed and can't take orders.")

        wanted = self._matcher(f)
        failed: Counter[str] = Counter()
        matches: list[Dish] = []
        for r in local:
            for d in self.menu[r.id]:
                if not wanted(d, r):
                    continue
                reason = self._rejection(d, r, f, diner)
                if reason:
                    failed[reason] += 1
                else:
                    matches.append(d)
        if matches:
            return SearchResult(
                match_count=len(matches), restaurants=self._hits(matches, f, diner), notes=notes
            )
        return SearchResult(
            match_count=0,
            restaurants=[],
            no_match_reason=_explain(f, failed, diner),
            alternatives=self._alternatives(f, diner, local),
            notes=notes,
        )

    def _allowed(self, r: Restaurant, diner: Diner) -> list[Dish]:
        return [d for d in self.menu[r.id] if blocked_reason(d, diner) is None]

    def _matcher(self, f: Filters) -> Callable[[Dish, Restaurant], bool]:
        """Build a dish predicate from the query and cuisine."""
        text = f.query.lower()
        cuisine = f.cuisine.strip().lower()
        for name in {r.cuisine.lower() for r in self.restaurants.values()}:
            stem = name.rstrip("s")
            # "biryani" and "healthy" are dishes and moods as well, so those stay as words.
            if stem in text and stem not in ("biryani", "healthy", "seafood", "dessert"):
                cuisine, text = cuisine or name, re.sub(rf"{stem}s?", " ", text)
        tests: list[Callable[[Dish], bool]] = []
        for w in _words(text):
            if w in PREDICATES:
                tests.append(PREDICATES[w])
            elif w in SPICY:
                tests.append(lambda d: d.spice_level >= 4)
            elif w in MILD:
                tests.append(lambda d: d.spice_level <= 2)
            elif w in MEALS:
                tests.append(lambda d: _base(d.name) not in _DESSERT)
            elif w in CONCEPTS:
                tests.append(lambda d, w=w: _base(d.name) in CONCEPTS[w] or w in self._names[d.id])
            elif w in self._vocabulary:
                tests.append(lambda d, w=w: w in self._names[d.id])
            elif w not in FILLER:
                tests.append(lambda d: False)  # unknown food

        def wanted(d: Dish, r: Restaurant) -> bool:
            if cuisine and cuisine.rstrip("s") not in r.cuisine.lower():
                return False
            return all(test(d) for test in tests)

        return wanted

    def _rejection(self, d: Dish, r: Restaurant, f: Filters, diner: Diner) -> str | None:
        if reason := blocked_reason(d, diner):
            return reason
        if not r.is_open:
            return "the restaurant is closed"
        if f.veg_only and d.veg_type != "veg":
            return "it isn't vegetarian"
        if f.min_rating is not None and r.rating < f.min_rating:
            return "the restaurant's rating is too low"
        if f.min_spice is not None and d.spice_level < f.min_spice:
            return "it isn't spicy enough"
        if f.max_spice is not None and d.spice_level > f.max_spice:
            return "it's too spicy"
        if f.max_price is not None and d.price > f.max_price:
            return f"it costs more than ₹{f.max_price}"
        eta = d.prep_minutes + travel_minutes(r.lat, r.lng, diner.lat, diner.lng)
        if f.max_eta_minutes is not None and eta > f.max_eta_minutes:
            return f"it takes longer than {f.max_eta_minutes} minutes"
        return None

    def _alternatives(self, f: Filters, diner: Diner, local: list[Restaurant]):
        """Closest safe dishes, within the price and time limits if possible."""
        words = set(_words(f.query)) - FILLER
        concepts = {n for w in words if w in CONCEPTS for n in CONCEPTS[w]}
        cuisine = f.cuisine.lower().rstrip("s")

        def closeness(d: Dish) -> int:
            r = self.restaurants[d.restaurant_id]
            return (
                2 * len(words & self._names[d.id])
                + (_base(d.name) in concepts)
                + bool(cuisine and cuisine in r.cuisine.lower())
            )

        pool = [d for r in local if r.is_open for d in self._allowed(r, diner)]
        within = [
            d
            for d in pool
            if self._rejection(d, self.restaurants[d.restaurant_id], f, diner) is None
        ]
        for candidates in (within, pool):
            if candidates:
                top = max(map(closeness, candidates))
                return self._hits([d for d in candidates if closeness(d) == top], f, diner, 3)
        return []

    def _hits(self, dishes: list[Dish], f: Filters, diner: Diner, limit: int | None = None):
        first_choice = {n for w in _words(f.query) for n in MEALS.get(w, ())}

        def rank(d: Dish) -> tuple:
            view = self.dish_view(d, diner)
            r = self.restaurants[d.restaurant_id]
            score = -(d.rating + r.rating - view.eta_minutes / 30)
            first = {"price": d.price, "eta": view.eta_minutes, "rating": -r.rating}.get(
                f.sort, score
            )
            suits_meal = f.sort == "best" and _base(d.name) in first_choice
            return not suits_meal, first, score, d.id

        grouped: dict[str, list[Dish]] = defaultdict(list)
        for d in sorted(dishes, key=rank):
            grouped[d.restaurant_id].append(d)
        return [
            RestaurantHit(
                **self.restaurant_view(self.restaurants[rid], diner).model_dump(),
                dishes=[self.dish_view(d, diner) for d in _distinct(ds, 3)],
            )
            for rid, ds in list(grouped.items())[: limit or f.limit]
        ]


def _distinct(dishes: list[Dish], limit: int) -> list[Dish]:
    """Prefer different dishes over sizes of the same one."""
    seen: dict[str, Dish] = {}
    for d in dishes:
        seen.setdefault(_base(d.name), d)
    return list(seen.values())[:limit]


def _by_name(name: str, restaurants: list[Restaurant]) -> list[Restaurant]:
    wanted = name.strip().lower()
    exact = [r for r in restaurants if r.name.lower() == wanted]
    if exact or re.search(r"\d", wanted):
        return exact
    return [r for r in restaurants if wanted in r.name.lower()]


def blocked_reason(d: Dish, diner: Diner) -> str | None:
    if hits := allergen_conflicts(d, diner.avoid):
        return f"it contains {', '.join(hits)}, which the user avoids"
    for diet in diner.diets:
        if not diet_allows(diet, d):
            return f"it doesn't fit the user's {diet} diet"
    return None


def _explain(f: Filters, failed: Counter[str], diner: Diner) -> str:
    asked = " ".join(x for x in (f.query, f.cuisine, f.restaurant_name) if x) or "that"
    if not failed:
        return f"Nothing on Twiggy in {diner.city} matches {asked!r}."
    reasons = "; ".join(f"{n} because {why}" for why, n in failed.most_common(3))
    return f"{sum(failed.values())} dishes in {diner.city} match {asked!r}, but none can be offered: {reasons}."


catalog = Catalog()
