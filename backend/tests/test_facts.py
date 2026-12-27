import pytest

from genie.facts import known_facts, wrong_fact

SEARCH = {
    "restaurants": [
        {
            "restaurant_id": "R085",
            "name": "Sweet Corner 85",
            "dishes": [
                {"name": "Mysore Masala Dosa (Regular)", "price": 272, "eta_minutes": 19},
                {"name": "Masala Dosa", "price": 341, "eta_minutes": 32},
            ],
        }
    ]
}
KNOWN = known_facts([SEARCH], ["something under 300", "Usual budget: ₹500"])


@pytest.mark.parametrize(
    "reply",
    [
        "1. Mysore Masala Dosa (Regular), ₹272, about 20 min\n2. Masala Dosa, Rs 341, 32 minutes",
        "Two Masala Dosa come to ₹682.",
        "The Mysore Masala Dosa is ₹272, which is ₹28 under your ₹300 limit.",
        "Shall I look under ₹200 or ₹400?",
        "Which one would you like?",
    ],
)
def test_true_replies_pass(reply):
    assert wrong_fact(reply, KNOWN) is None


@pytest.mark.parametrize(
    ("reply", "detail"),
    [
        ("Mysore Masala Dosa, ₹250", "₹250"),
        ("1. Masala Dosa, ₹272", "₹272"),
        ("Masala Dosa, ₹341, in 10 min", "10 minutes"),
        ("1. Truffle Pizza, ₹450", "truffle pizza"),
    ],
)
def test_made_up_facts_are_caught(reply, detail):
    assert detail in wrong_fact(reply, KNOWN)


ORDER = {
    "confirmation_id": "cnf_1",
    "cart": {
        "restaurant_name": "Tadka Cafe 73",
        "items": [{"name": "Rogan Josh", "unit_price": 272, "quantity": 4, "line_total": 1088}],
        "total": 1088,
        "eta_minutes": 39,
    },
}
MENU = {
    "restaurant": {"restaurant_id": "R073", "name": "Tadka Cafe 73", "travel_minutes": 14},
    "dishes": [{"dish_id": "D1", "name": "Slow Dal", "price": 341, "eta_minutes": 49}],
}
ORDERED = known_facts([SEARCH, MENU, ORDER], ["dinner in 60 minutes"])


@pytest.mark.parametrize(
    "reply",
    [
        "Dinner from Tadka Cafe 73 is ready: ₹1,088, about 40 minutes.",
        "Your order from **Tadka Cafe** will take about 39 minutes.",
        "Tadka Cafe 73 is 14 minutes away.",
        "₹1088 in total, well within your 60 minutes.",
        "You can change the order for the next 10 minutes.",
    ],
)
def test_true_lines_about_an_order_pass(reply):
    assert wrong_fact(reply, ORDERED) is None


@pytest.mark.parametrize(
    ("reply", "detail"),
    [
        ("Dinner from Tadka Cafe 73 is ready: ₹1088, about 49 minutes.", "49 minutes"),
        ("The total is ₹1088, delivery in 20 minutes.", "20 minutes"),
        ("Sweet Corner delivers in 50 minutes.", "50 minutes"),
        ("Dinner from Tadka Cafe comes to ₹950.", "₹950"),
    ],
)
def test_wrong_lines_about_an_order_are_caught(reply, detail):
    assert detail in wrong_fact(reply, ORDERED)


def _found(restaurant_id: str, name: str, *dishes: tuple[str, int, int]) -> dict:
    return {
        "restaurant_id": restaurant_id,
        "name": name,
        "dishes": [{"name": n, "price": p, "eta_minutes": m} for n, p, m in dishes],
    }


LUNCH = {
    "restaurants": [
        _found("R019", "Royal Co 19", ("Veg Hakka Noodles", 286, 42)),
        _found("R043", "Grill Co 43", ("Chole Bhature (Combo)", 286, 32)),
        _found("R025", "Dosa Co 25", ("Chole Bhature", 272, 51)),
    ]
}


@pytest.mark.parametrize(
    ("reply", "detail"),
    [
        ("1. **Chole Bhature (Combo)** – Royal Co, ₹286, 39 min", "It is from dosa co or grill co"),
        ("Chole Bhature from Grill Co 43, ₹272", "₹272"),
        ("Chole Bhature from Dosa Co 25, ₹272, 32 min", "32 minutes"),
        ("Chole Bhature from Grill Co 43, ₹286, 32 min", None),
        ("Royal Co 19 has no Chole Bhature.", None),
        ("Chole Bhature is ₹272 at Dosa Co 25 or ₹286 at Grill Co 43.", None),
    ],
)
def test_a_dish_must_come_from_the_restaurant_named(reply, detail):
    wrong = wrong_fact(reply, known_facts([LUNCH], []))
    assert wrong is None if detail is None else detail in wrong


def test_refusal_alternatives_without_a_restaurant_are_not_guessed_at():
    refusal = {"error": "X", "alternatives": [{"dish_id": "D9", "name": "Idli", "price": 184}]}
    known = known_facts([LUNCH, refusal], [])
    assert wrong_fact("Royal Co 19 also has Idli for ₹184.", known) is None


def test_a_cart_with_several_restaurants():
    def outlet(restaurant_id, name, total, eta):
        names = {"restaurant_id": restaurant_id, "restaurant_name": name}
        return {**names, "total": total, "eta_minutes": eta}

    cart = {
        "restaurant_id": "R1",
        "restaurant_name": "Sweet Corner 85 and Tadka Cafe 73",
        "items": [
            {"dish_id": "D1", "restaurant_id": "R1", "name": "Masala Dosa", "unit_price": 272},
            {"dish_id": "D2", "restaurant_id": "R2", "name": "Dal Makhani", "unit_price": 409},
        ],
        "total": 681,
        "eta_minutes": 31,
        "outlets": [
            outlet("R1", "Sweet Corner 85", 272, 19),
            outlet("R2", "Tadka Cafe 73", 409, 31),
        ],
    }
    known = known_facts([{"cart": cart}], [])
    right = "Masala Dosa from Sweet Corner 85, ₹272, 19 min\nDal Makhani from Tadka Cafe 73, ₹409, 31 min"
    assert wrong_fact(right, known) is None
    assert wrong_fact("₹681 from Sweet Corner 85 and Tadka Cafe 73, about 31 min.", known) is None
    assert "tadka cafe" in wrong_fact("Dal Makhani from Sweet Corner 85, ₹409", known)
