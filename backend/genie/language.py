"""Works out which language to reply in, from the user's own words."""

import re
import unicodedata

ENGLISH = "English"
HINDI = "the user's language, in Devanagari script"
HINGLISH = "Hinglish (Hindi written in English letters, never in Hindi script)"

# Common words only. Dish names and "bhai" turn up in English messages too.
_HINGLISH_WORDS = set(
    "mujhe muje mera meri hume humein kuch kuchh koi chahiye chaiye hai hain hoon tha thi "
    "ka ki ke ko se mein aur ya bhi toh phir fir abhi baad jaldi sirf bas "
    "nahi nahin mat haan haa kya kaise kitna kitne kitni kaun kaunsa konsa kab kahan "
    "ek teen chaar char paanch pehla pehli pehle doosra dusra doosri dusri teesra wala wali wale "
    "yeh ye woh wahi wohi karo kardo kar karna doon dedo dena lao mangwa mangwao mangwado mangao "
    "manga khilao khila bhejo batao bolo dikhao hatao badal badlo rakho "
    "teekha tikha meetha halka kam zyada jyada sasta accha acha theek thik sahi "
    "bina andar doodh khana khaana bhook bhookh liye tak raha rahi".split()
)


def script(text: str) -> str | None:
    """The first script other than Latin in the text, such as "Devanagari"."""
    for char in text:
        if char.isalpha():
            name = unicodedata.name(char, "LATIN").split()[0]
            if name != "LATIN":
                return name.title()
    return None


def detect(text: str, current: str | None = None) -> str:
    """The language to reply in. `current` is the one the conversation is already in."""
    if found := script(text):
        return f"the user's language, in {found} script"
    words = re.findall(r"[a-z']+", text.lower())
    if any(w in _HINGLISH_WORDS for w in words):
        return HINGLISH
    # "ok" or "masala dosa" doesn't say much, so it doesn't change the language.
    if current and len(words) < 3:
        return current
    return ENGLISH
