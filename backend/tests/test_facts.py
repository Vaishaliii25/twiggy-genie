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
