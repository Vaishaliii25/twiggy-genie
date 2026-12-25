import pytest

from genie.language import ENGLISH, HINGLISH, detect

HINDI = "the user's language, in Devanagari script"


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("some chinese food", ENGLISH),
        ("one kadai paneer and two aloo parathas", ENGLISH),
        ("wait, I'm allergic to egg", ENGLISH),
        ("bhai one masala dosa please", ENGLISH),
        ("make it 2 😋", ENGLISH),
        ("kuch meetha khilao bhai", HINGLISH),
        ("bhai ek masala dosa mangwa do", HINGLISH),
        ("theek hai", HINGLISH),
        ("कुछ मीठा खिलाओ", HINDI),
        ("ஒரு மசாலா தோசை", "the user's language, in Tamil script"),
    ],
)
def test_detect(text, expected):
    assert detect(text) == expected


@pytest.mark.parametrize("current", [ENGLISH, HINGLISH, HINDI])
@pytest.mark.parametrize("text", ["yes", "ok", "masala dosa", "2", "👍"])
def test_short_replies_keep_the_language(text, current):
    assert detect(text, current) == current


def test_the_user_can_switch():
    assert detect("kuch teekha chahiye", ENGLISH) == HINGLISH
    assert detect("show me something less spicy", HINGLISH) == ENGLISH
