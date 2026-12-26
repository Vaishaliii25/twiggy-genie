import pytest

from genie.language import ENGLISH, HINGLISH, detect
from genie.replies import (
    NO_PREVIEW,
    NOT_CANCELLED,
    NOT_PLACED,
    NOT_YET,
    drop_own_answer,
    find_problem,
    order_question,
    with_order_question,
    with_preview_details,
    yes_means_order,
)


@pytest.mark.parametrize(
    ("reply", "expected"),
    [
        ("Dabeli (Large), ₹92.\n\nShall I place the order?", NO_PREVIEW),
        ("Please reply “yes” to confirm.", NO_PREVIEW),
        ("क्या आप ऑर्डर की पुष्टि करना चाहते हैं?", NO_PREVIEW),
        ("Your Masala Dosa from Sweet Corner 85 is placed ✅", NOT_PLACED),
        ("I’ve placed your order. Track it if you like.", NOT_PLACED),
        ("Bhai, order ho gaya!", NOT_PLACED),
        ("Your order has been cancelled.", NOT_CANCELLED),
        ("Nothing has been placed yet.", None),
        ("Once it's placed you can track it.", None),
        ("Sorry, it can't be cancelled now.", None),
        ("Do you feel like dosa or biryani?", None),
    ],
)
def test_claims_nothing_backs_up(reply, expected):
    assert find_problem(reply, set(), preview_waiting=False) is expected


@pytest.mark.parametrize(
    ("reply", "succeeded", "waiting"),
    [
        ("Shall I place the order?", {"preview_order"}, True),
        ("Your order is placed.", {"place_order"}, False),
        ("Your order was placed at 8 pm.", {"track_order"}, False),
        ("Your order has been cancelled.", {"cancel_order"}, False),
    ],
)
def test_true_claims_are_left_alone(reply, succeeded, waiting):
    assert find_problem(reply, succeeded, waiting) is None


@pytest.mark.parametrize(
    ("reply", "expected"),
    [
        ("Dosa, ₹544.\n\nShall I place the order?Yes, please.", "Dosa, ₹544.\n\nShall I place the order?"),
        ("Shall I place the order?\n\nYes", "Shall I place the order?"),
        ("Order kar doon? Haan ji, kar do!", "Order kar doon?"),
    ],
)  # fmt: skip
def test_own_answer_is_dropped(reply, expected):
    assert drop_own_answer(reply) == expected


@pytest.mark.parametrize(
    "reply",
    [
        "Shall I place the order?",
        "**Shall I place the order?**",
        'Shall I place the order? Reply "yes" to confirm.',
        "Shall I place the order? Yes or no?",
        "Is it egg-free? Yes, it has no egg.",
        "Yes, that's fine.",
    ],
)
def test_other_replies_are_not_cut(reply):
    assert drop_own_answer(reply) == reply


CART = {
    "restaurant_name": "Sweet Corner 85",
    "items": [{"name": "Masala Dosa", "quantity": 2}],
    "total": 1544,
    "eta_minutes": 19,
}


@pytest.mark.parametrize(
    "reply", ["₹1,544 in ~19 min. Order?", "Total 1544, 19 minutes mein. Kar doon?"]
)
def test_complete_replies_are_left_alone(reply):
    assert with_preview_details(reply, CART) == reply


@pytest.mark.parametrize("reply", ["Order?", "₹1,544. Order?", "Here in 19 min. Order?"])
def test_preview_details_are_added(reply):
    assert with_preview_details(reply, CART) == (
        f"2 x Masala Dosa from Sweet Corner 85: ₹1544, about 19 min.\n\n{reply}"
    )


@pytest.mark.parametrize(
    ("language", "question"),
    [
        (ENGLISH, "Shall I place the order?"),
        (HINGLISH, "Order place kar doon?"),
        (detect("एक डोसा"), "क्या मैं ऑर्डर कर दूँ?"),
        (detect("ஒரு தோசை"), "Shall I place the order?"),
    ],
)
def test_the_order_question_is_written_by_code(language, question):
    reply = "Rasmalai, ₹124.\n\nKya aap is order ko confirm karna chahenge?"
    asked = with_order_question(reply, order_question(language), new_preview=True)
    assert asked == f"Rasmalai, ₹124.\n\n{question}"
    assert yes_means_order(asked)


@pytest.mark.parametrize(
    ("reply", "asks"),
    [
        ("A little spicy.", True),
        ("It's egg-free. Would you like to keep this order?", True),
        ("Kya aap is order ko confirm karna chahenge?", True),
        ("Want a drink with that?", False),
        ("Shall I empty your cart first?", False),
        ("Should I replace your order with a thali?", False),
        ("Which one would you like to order?", False),
    ],
)
def test_other_questions_are_kept_while_a_preview_waits(reply, asks):
    after = with_order_question(reply, order_question(ENGLISH), new_preview=False)
    assert yes_means_order(after) is asks
    assert asks or after == reply


@pytest.mark.parametrize(
    "reply",
    [
        "Great! Aapka order confirm ho gaya hai, 38 min mein deliver hoga.",
        "Your order is confirmed!",
        "No worries, your order is confirmed.",
        "Done, your order is on its way.",
        "आपका ऑर्डर हो गया है।",
    ],
)
def test_no_order_is_claimed_while_a_preview_waits(reply):
    assert find_problem(reply, set(), preview_waiting=True) is NOT_YET


@pytest.mark.parametrize(
    "reply",
    ["Quantity do kar di hai. Order place kar doon?", "Your updated order: 2 x Dosa, ₹544.",
     "Your order isn't placed yet.", "Order update ho gaya hai.",
     "Once you say yes, your order is placed."],
)  # fmt: skip
def test_waiting_replies_are_not_claims(reply):
    assert find_problem(reply, set(), preview_waiting=True) is None
