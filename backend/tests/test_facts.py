import pytest

from genie.facts import known_facts, wrong_fact

SEARCH = {
    "restaurants": [
        {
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
