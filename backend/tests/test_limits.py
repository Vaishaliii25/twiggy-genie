import pytest

from genie.limits import is_yes, read_limits


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        (
            "order something spicy under 300 that arrives in 30 minutes, no peanuts, I am vegetarian",
            {"max_total": 300, "max_eta_minutes": 30, "avoid_allergens": ["peanut"], "diet": "veg"},
        ),
        ("a vegetarian dinner without dairy under 350", {"max_total": 350, "avoid_allergens": ["dairy"], "diet": "veg"}),
        ("chinese food, I am allergic to soy", {"avoid_allergens": ["soy"]}),
        ("jain food, gluten free", {"avoid_allergens": ["gluten"], "diet": "jain"}),
        ("kuch teekha 300 ke andar, 30 min mein", {"max_total": 300, "max_eta_minutes": 30}),
        ("within half an hour, budget is ₹1,500", {"max_eta_minutes": 30, "max_total": 1500}),
        ("10 biryanis under 250 each", {"max_dish_price": 250}),
        ("no eggs or dairy please", {"avoid_allergens": ["dairy", "egg"]}),
        ("I'm allergic to mustard and milk", {"avoid_allergens": ["dairy", "mustard"]}),
        ("no nuts", {"avoid_allergens": ["peanut", "tree_nut"]}),
        ("bina doodh ke", {"avoid_allergens": ["dairy"]}),
        ("I am not allergic to peanuts", {}),
        ("I can't eat eggs", {"avoid_allergens": ["egg"]}),
        ("we don't eat prawns or milk", {"avoid_allergens": ["dairy", "shellfish"]}),
        ("why don't you have eggs", {}),
        ("order 10 paneer biryanis for the office", {}),
        ("swap the paneer for something less spicy", {}),
        ("under 30 minutes", {"max_eta_minutes": 30}),
        ("non-vegetarian thali", {}),
        ("veg biryani", {}),
        ("dinner for 8, two are jain, one has a peanut allergy", {"avoid_allergens": ["peanut"]}),
        ("2 jain guests and 3 others", {}),
        ("we are all jain", {"diet": "jain"}),
    ],
)  # fmt: skip
def test_read_limits(text, expected):
    assert read_limits(text) == expected


def test_limits_carry_over_and_change():
    first = read_limits("no peanuts, under 300")
    assert read_limits("make it two", first) == first
    assert read_limits("ok under 500 is fine", first)["max_total"] == 500
    assert "max_total" not in read_limits("any price", first)
    assert read_limits("nonveg is fine", {"diet": "veg"}) == {}


@pytest.mark.parametrize(
    "text",
    [
        "yes",
        "Yes please!",
        "ok go ahead",
        "haan kar do",
        "place the order",
        "yes, looks good",
        "👍",
        "theek hai",
        "हाँ",
        "जी हाँ, कर दो",
    ],
)
def test_yes(text):
    assert is_yes(text)


@pytest.mark.parametrize(
    "text",
    ["yes but make it two", "no", "not yet", "yes?", "ok what about dessert", "don't place the order",
     "nahi", "haan par kam teekha", "please", "thanks", "wait", "", "नहीं", "हाँ लेकिन दो", "I said yes to my friend"],
)  # fmt: skip
def test_not_a_yes(text):
    assert not is_yes(text)
